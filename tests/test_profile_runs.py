from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atlas.demo import create_demo
from atlas.profile_runs import build_profile_report
from atlas.profile_runs_view import render_html, render_text
from atlas.repository import AtlasError
from atlas.workspace import snapshots

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "profiles"


class ProfileRunsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.work = Path(cls.tmp.name)
        cls.repo = cls.work / "project"
        cls.refs = create_demo(cls.repo, system=True)
        cls.snaps = snapshots(cls.repo, cls.refs)
        cls.workload = EXAMPLE / "workload.json"
        cls.paths = {s: sorted((EXAMPLE / "runs").glob(f"{s}-*.json")) for s in ("base", "head")}

    def compare(self, files=None, **kw):
        inputs = files or self.paths
        # Parsing the identical committed demo trees is shared; the native files and
        # their declared source hashes still go through the real validator each time.
        with patch("atlas.profile_runs.snapshots", return_value=self.snaps):
            return build_profile_report(self.repo, *self.refs, self.workload, inputs["base"], inputs["head"], **kw)

    @contextmanager
    def altered(self, edit, side="head", index=0):
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            files = {s: list(v) for s, v in self.paths.items()}
            doc = json.loads(files[side][index].read_bytes())
            edit(doc)
            p = Path(tmp) / "capture.json"
            p.write_text(json.dumps(doc))
            files[side][index] = p
            yield files

    def test_checked_in_native_runs_and_deterministic_reporting(self):
        report = self.compare()
        site, = report["sites"]
        self.assertEqual((site["function"], site["path"], site["clock"]), (".desk.reprice", "src/pricing.q", "q .z.p wall clock"))
        self.assertEqual(report["workload_sha256"], hashlib.sha256(self.workload.read_bytes()).hexdigest())
        for group in site["sides"].values():
            self.assertEqual(group["summary"]["runs"], 6)
            self.assertFalse(group["missing_runs"])
        self.assertIsNotNone(site["delta"])
        self.assertFalse(site["limitations"])
        self.assertEqual(report, self.compare({s: list(reversed(v)) for s, v in self.paths.items()}))
        self.assertIn("Individual readings", render_html(report))
        self.assertIn("Head minus base median", render_text(report))

    def test_duplicate_run_identity_and_workload_and_revision_binding(self):
        base_id = json.loads(self.paths["base"][0].read_bytes())["run_id"]
        for field, value, message in [("run_id", base_id, "Repeated capture run ID"),
                                      ("workload_sha256", "0"*64, "workload_sha256"),
                                      ("revision", self.refs[0], "revision differs")]:
            with self.subTest(field=field), self.altered(lambda d: d.update({field: value})) as files:
                with self.assertRaisesRegex(AtlasError, message):
                    self.compare(files)
        with self.altered(lambda d: d["sources"][0].update(sha256="0"*64)) as files:
            with self.assertRaisesRegex(AtlasError, "digest disagrees"):
                self.compare(files)

    def test_partial_and_ambiguous_or_unverified_profiles(self):
        for edit, reason in [
                (lambda d: d["profiles"].clear(), "without this site"),
                (lambda d: d["profiles"].append(dict(d["profiles"][0], line=2)), "ambiguous profile sites"),
                (lambda d: d["profiles"][0].update(line=2), "named function entry"),
                (lambda d: d["profiles"][0].update(source="subscriber", line=12), "named function entry"),
                (lambda d: d["processes"][1].update(complete=False), "incomplete event stream"),
                (lambda d: d["profiles"][0].update(count=0, duration_ns=0), "zero invocations"),
                (lambda d: d["profiles"][0].update(count=2), "Invocation counts differ"),
                (lambda d: d["profiles"][0].update(clock="alternative clock"), "without this site"),
                (lambda d: d["processes"][1].update(label="Other role"), "without this site"),
                (lambda d: d.update(runtime="another q build"), "runtime differs"),
                (lambda d: d.update(producer="another collector"), "producer differs"),
                (lambda d: d.update(scenario="another scenario"), "scenario differs")]:
            with self.subTest(reason=reason), self.altered(edit) as files:
                sites = self.compare(files)["sites"]
                self.assertTrue(all(s["delta"] is None for s in sites))
                self.assertIn(reason, str(sites))

    def test_values_outliers_and_unequal_denominators(self):
        with tempfile.TemporaryDirectory(dir=self.work) as tmp:
            files = {s: [] for s in self.paths}
            for s, values in [("base", [10,10,10,10,1000]), ("head", [20,20,20,20,20])]:
                for i, value in enumerate(values):
                    doc = json.loads(self.paths[s][i].read_bytes())
                    p = doc["profiles"][0]
                    p.update(duration_ns=value*2, count=2)
                    path = Path(tmp, f"{s}{i}.json")
                    path.write_text(json.dumps(doc))
                    files[s].append(path)
            site, = self.compare(files)["sites"]
            self.assertEqual(site["delta"], 10)
            self.assertFalse(site["middle_halves_overlap"])
            self.assertEqual(site["sides"]["base"]["summary"]["maximum"], 1000)
            self.assertEqual(len(site["sides"]["base"]["outlier_run_ids"]), 1)
            # Sampling measures per-run share of snapshots with the frame.
            for s in files:
                for p in files[s]:
                    doc = json.loads(p.read_bytes())
                    doc["profiles"][0] = dict(process="rdb-1", source="pricing", line=1, function=".desk.reprice",
                                              method="stack-samples", count=2 if s == "base" else 3,
                                              samples_taken=4, interval_ns=1000000)
                    p.write_text(json.dumps(doc))
            site, = self.compare(files)["sites"]
            self.assertEqual((site["unit"], site["delta"]), ("% of snapshots", 25))
            path = files["head"][0]
            doc = json.loads(path.read_bytes())
            doc["profiles"][0]["samples_taken"] = 5
            path.write_text(json.dumps(doc))
            site, = self.compare(files)["sites"]
            self.assertIn("Snapshot counts differ across runs.", site["limitations"])
            for s in files:
                for p in files[s]:
                    doc = json.loads(p.read_bytes())
                    doc["profiles"][0] = dict(process="rdb-1", source="pricing", line=1, function=".desk.reprice",
                                              method="call-count", count=2 if s == "base" else 0)
                    p.write_text(json.dumps(doc))
            site, = self.compare(files)["sites"]
            self.assertEqual((site["unit"], site["delta"]), ("calls/run", -2))

    def test_missing_evidence_and_small_sample(self):
        short = {s: files[:2] for s, files in self.paths.items()}
        report = self.compare(short)
        self.assertIsNone(report["sites"][0]["delta"])
        self.assertIn("fewer than 5", render_text(report))
        with self.assertRaisesRegex(AtlasError, "distinct paths"):
            self.compare(cache=self.paths["base"][0])
        with self.assertRaisesRegex(AtlasError, "one capture"):
            self.compare(dict(base=[], head=self.paths["head"]))

    def test_untrusted_run_names_stay_literal_html(self):
        with self.altered(lambda d: d.update(run_id="<script>free</script>")) as files:
            html = render_html(self.compare(files))
            self.assertIn("&lt;script&gt;free", html)
            self.assertNotIn("<script>", html)


if __name__ == "__main__":
    unittest.main()
