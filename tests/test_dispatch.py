from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from atlas.dispatch import correlate
from atlas.gaps import inventory
from atlas.import_trace import build_capture
from atlas.repository import AtlasError
from atlas.runtime import load_trace, validate_trace
from atlas.workspace import snapshot
from examples.dispatch import replay

EXAMPLE = replay.HERE / "recorded"
TRACE = EXAMPLE / "trace.json"
TOOL = replay.ROOT / "qatlas"


class DispatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "app"
        cls.rev = replay.project(cls.repo)
        cls.snap = snapshot(cls.repo, cls.rev)
        cls.raw = json.loads(TRACE.read_text())
        cls.conditions = inventory(cls.snap)["sites"]

    def view(self, raw):
        return validate_trace(raw, self.rev, repo=self.repo)

    def test_real_run_maps_two_functions_and_an_index_to_one_site(self):
        self.assertEqual(build_capture(EXAMPLE / "manifest.json", self.repo, self.rev), self.raw)
        doc = load_trace(TRACE, self.rev, repo=self.repo)
        out = correlate(doc, self.snap)
        self.assertTrue(all(s["function"] is None and s["topic"] == "apply" for s in doc["spans"]))
        rows = out["observations"]
        self.assertEqual([r["selection"] for r in rows], ["function", "function", "index", None, None])
        self.assertEqual([r["implementation"]["name"] for r in rows[:2]], [".dyn.add", ".dyn.scale"])
        self.assertIsNone(rows[2]["implementation"])
        self.assertIn("error exit", rows[3]["status"])
        self.assertIn("projection", rows[4]["status"])
        self.assertEqual(rows[4]["result_q_type"], 104)
        self.assertEqual({r["gap"]["id"] for r in rows}, {self.conditions[0]["id"]})
        self.assertTrue(all(r["artifact"]["sha256"] == sha256(TRACE.read_bytes()).hexdigest() for r in rows))
        self.assertTrue(all(r["probe"]["scope"] == "harness" and not r["probe"]["source_match"] for r in rows))
        self.assertTrue(all(r["caller"]["column"] == 36 for r in rows))
        self.assertEqual({e["topic"] for e in self.raw["events"]}, {"apply"})
        business = json.loads((EXAMPLE / "business.json").read_text())
        self.assertEqual(business["instrumented"], business["control"])
        self.assertEqual(business["control"]["business"], replay.EXPECTED)
        self.assertEqual(business["control"]["combine_calls"], 0)

    def test_implementation_requires_explicit_binding_and_exact_anchors(self):
        for field, value, status in [("implementation", {"source":"app","line":2}, "explicit implementation name"),
                                      ("implementation", {"source":"app","line":2,"column":1,"name":".dyn.scale"}, "misses the named"),
                                      ("implementation", {"source":"app","line":2,"column":2,"name":".dyn.add"}, "misses the named"),
                                      ("dispatch_site", dict(self.raw["events"][0]["dispatch_site"], column=35), "no matching source gap"),
                                      ("dispatch_site", dict(self.raw["events"][0]["dispatch_site"], subject="other"), "no matching source gap"),
                                      ("dispatch_site", dict(self.raw["events"][0]["dispatch_site"], q_type=104), "no supported implementation"),
                                      ("dispatch_site", dict(self.raw["events"][0]["dispatch_site"], q_type=99), "conflicts")]:
            with self.subTest(status=status):
                raw = deepcopy(self.raw)
                raw["events"][0][field] = value
                row = correlate(self.view(raw), self.snap)["observations"][0]
                self.assertIsNone(row["selection"])
                self.assertIn(status, row["status"])
        raw = deepcopy(self.raw)
        del raw["events"][0]["dispatch_site"]
        raw["events"][0]["topic"] = raw["events"][1]["topic"] = ".dyn.add"
        self.assertEqual(len(correlate(self.view(raw), self.snap)["observations"]), 4)

    def test_untyped_return_cannot_claim_a_lambda_body(self):
        raw = deepcopy(self.raw)
        del raw["events"][1]["dispatch_result_type"]
        row = correlate(self.view(raw), self.snap)["observations"][0]
        self.assertIsNone(row["selection"])
        self.assertIn("result type unreported", row["status"])
        raw["events"][0]["dispatch_result_type"] = -7
        with self.assertRaisesRegex(AtlasError, "span return"):
            self.view(raw)

    def test_repeated_reassigned_and_partial_are_withheld(self):
        doc = self.view(self.raw)
        site, = self.conditions
        observed = correlate(doc, self.snap, [site, dict(site, id="another-candidate")])["observations"][0]
        self.assertEqual(observed["status"], "ambiguous matching source gaps")
        self.assertEqual(len(observed["gap_candidates"]), 2)
        for flag in ("reassigned_in_file", "conditionally_reassigned"):
            snap = deepcopy(self.snap)
            snap.definitions[replay.SOURCE, ".dyn.add"][flag] = True
            row = correlate(doc, snap)["observations"][0]
            self.assertIsNone(row["selection"])
            self.assertIn("alternative assignment", row["status"])
        snap = deepcopy(self.snap)
        snap.duplicates.add((replay.SOURCE, ".dyn.add"))
        self.assertIn("repeated definitions", correlate(doc, snap)["observations"][0]["status"])
        raw = deepcopy(self.raw)
        raw["events"].pop(1)
        raw["processes"][0].update(complete=False, dropped=1)
        rows = correlate(self.view(raw), self.snap)["observations"]
        self.assertTrue(all(r["selection"] is None and "incomplete" in r["status"] for r in rows))
        self.assertIsNone(rows[0]["end_seq"])

    def test_malformed_metadata_rejected_at_import(self):
        for change in ("wrong-phase", "harness", "rule", "zero", "bool", "extra"):
            raw = deepcopy(self.raw)
            site = raw["events"][0]["dispatch_site"]
            if change == "wrong-phase":
                raw["events"][1]["dispatch_site"] = site
            elif change == "harness":
                site["source"] = "harness"
            elif change == "rule":
                site["rule"] = "unresolved-update-target"
            elif change == "zero":
                site["column"] = 0
            elif change == "bool":
                site["q_type"] = True
            else:
                site["business_payload"] = {"private": 9}
            with self.subTest(change=change), self.assertRaises(AtlasError):
                self.view(raw)

    def test_bundle_links_and_portable_offline_evidence_keep_runs_distinct(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            rev = replay.project(repo)
            trace = root / "first.json"
            shutil.copyfile(TRACE, trace)
            other = root / "second.json"
            second = deepcopy(self.raw)
            second["run_id"] = "second-run"
            second.update(events=[], processes=[dict(second["processes"][0], last_seq=0)])
            other.write_text(json.dumps(second))
            def run(*args, env=None):
                return subprocess.check_output([sys.executable, TOOL, *args], cwd=root, env=env, text=True)
            gap = self.conditions[0]["id"]
            head = json.loads(run("gaps", "--repo", repo, "--site-id", gap, "--replay", trace,
                                  "--replay", other, "--format", "json"))["head"]
            a, b = head["replays"]
            self.assertEqual(a["sites_without_marker"], [])
            self.assertEqual(b["sites_without_marker"], [gap])
            self.assertEqual(b["observations"], [])
            self.assertEqual(b["artifact"]["sha256"], sha256(other.read_bytes()).hexdigest())
            distinct = json.loads(run("gaps", "--repo", repo, "--replay", trace, "--replay",
                                      EXAMPLE / "index-only/trace.json", "--format", "json"))["head"]["replays"]
            replayed = {r["run_id"]: [o["selection"] for o in r["observations"]] for r in distinct}
            self.assertEqual(replayed, {"native-dispatch-example": ["function", "function", "index", None, None],
                                        "native-index-only": ["index"]})
            bundle = root / "bundle"
            run("bundle", "--repo", repo, "--base", "HEAD~1", "--head-trace", trace, "--out", bundle)
            html = (bundle / "trace.html").read_text()
            self.assertIn('id="dispatch"', html)
            self.assertIn('href="#at-event-0"', html)
            self.assertIn('>src/app.q:1:36</a>', html)
            self.assertIn('>src/app.q:2:1</a>', html)
            self.assertIn("recorded indexing", html)
            drilldown = (bundle / "dispatch.html").read_text()
            self.assertIn("trace.html#dispatch-2", drilldown)
            self.assertIn('id="dispatch-2"', html)
            self.assertIn('>src/app.q:1:36</a>', drilldown)
            common = ["--project", "dispatch", "--store", root / "index.sqlite"]
            run("index", "--repo", repo, *common)
            receipt = json.loads(run("attach", "--repo", repo, *common, "--trace", trace))
            second_capture = root / "index.json"
            shutil.copyfile(EXAMPLE / "index-only/trace.json", second_capture)
            receipt_two = json.loads(run("attach", "--repo", repo, *common, "--trace", second_capture))
            shutil.rmtree(repo)
            trace.unlink()
            second_capture.unlink()
            env = dict(os.environ, PATH="")
            result = json.loads(run("evidence", gap, *common, "--revision", rev, "--format", "json", env=env))
            obs = result["observations"]
            self.assertEqual(obs["total"], 6)
            self.assertEqual({a["receipts"]["trace"]["sha256"] for a in obs["attachments"]},
                             {receipt["receipts"]["trace"]["sha256"], receipt_two["receipts"]["trace"]["sha256"]})
            self.assertEqual([r["details"]["selection"] for r in obs["rows"]
                              if r["details"]["run_id"] == "native-dispatch-example"], ["function", "function", "index", None, None])
            self.assertIn("reported indexing", run("evidence", gap, *common, "--revision", rev, env=env))
