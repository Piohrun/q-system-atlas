"""Cross-command acceptance checks for a reviewer and a local automation consumer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from html.parser import HTMLParser
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from atlas.comparison import move_candidates, scenario_diff, source_basis, verdict_diff
from atlas.demo import EXAMPLES, create_demo
from atlas.evidence import load_junit
from atlas.import_trace import build_capture
from atlas.profiles import profile_comparison, profile_lines
from atlas.repository import AtlasError
from atlas.runtime import load_trace, validate_trace
from atlas.system_demo import publish_directory
from atlas.workspace import open_cache, snapshot, snapshots

ROOT = EXAMPLES.parent


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.links.append(dict(attrs).get("href", ""))


class Workflows(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.work = Path(cls.temp.name)
        cls.repo = cls.work / "source"
        cls.base, cls.head = create_demo(cls.repo, system=True)

    def test_bundle_is_complete_repeatable_and_source_linked(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "demo"
            cmd = [ROOT / "qatlas", "system-demo", "--out", dest]
            subprocess.run(cmd, check=True, capture_output=True)
            initial = {f.relative_to(dest): f.read_bytes() for f in dest.rglob("*") if f.is_file()}
            subprocess.run(cmd, check=True, capture_output=True)
            self.assertEqual(initial, {f.relative_to(dest): f.read_bytes() for f in dest.rglob("*") if f.is_file()})
            for page in dest.glob("*.html"):
                links = Links()
                links.feed(page.read_text())
                for href in links.links:
                    if href and not href.startswith("#"):
                        self.assertTrue((dest / href.split("#")[0]).is_file(), (page, href))
                if page.name != "index.html":
                    self.assertIn("index.html", links.links)
            for page in dest.glob("*.html"):
                with self.subTest(page=page.name):
                    html = page.read_text()
                    self.assertIn('aria-label="Bundle navigation"', html)
                    self.assertIn('Content-Security-Policy', html)
                    self.assertIn(f'data-page="{page.name}" aria-current="page"', html)
                    self.assertIn('id="atlas-shell-pages"', html)
            read = lambda stem: json.loads((dest / "data" / (stem + ".json")).read_bytes())
            review, trace, clone = read("review"), read("trace"), read("duplicates")
            self.assertEqual(review["changes"][0]["name"], ".desk.reprice")
            field, = review["measurement_changes"]
            self.assertEqual((field["measurement"], field["base"], field["head"]), ("Stored trade.px", [10, 20], [20, 40]))
            self.assertEqual(review["verdict_changes"], [])
            self.assertEqual(len(review["profiles"]["pairs"]), 1)
            self.assertEqual(len(trace["deliveries"]), 1)
            self.assertEqual({d["name"] for d in clone["groups"][0]["members"]}, {".risk.notional", ".desk.notional"})
            self.assertEqual(json.loads((dest / "walkthrough.tour").read_bytes())["ref"], self.head)
            self.assertTrue(any(t["observed_tests"] for t in read("system")["catalog"]))
            self.assertTrue(any(o["function"] == ".risk.exposure" for o in read("lineage")["operations"]))

    def test_extra_replays_and_bounded_history_on_a_review(self):
        extra = EXAMPLES / "instrumentation/recorded/trace.json"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "stack"
            cmd = [ROOT / "qatlas", "bundle", "--repo", self.repo, "--base", self.base, "--head", self.head, "--out", out]
            subprocess.run([*cmd, "--history", ".desk.reprice", "--replay", extra], check=True, capture_output=True)
            run = json.loads((out / "data/replay-1.json").read_text())
            self.assertEqual((len(run["spans"]), len(run["deliveries"])), (3, 1))
            scoped = (out / "replay-1.html").read_text()
            self.assertIn("Harness-declared implementation", scoped)
            self.assertIn("source.html#side=head", scoped)
            self.assertEqual(json.loads((out / "data/history.json").read_text())["head"], self.head)
            for args, failure in ((["--replay", extra, "--replay", extra], "Repeated replay run ID"),
                                  (["--history", ".desk.reprice", "--history-limit", "0"], "must be from"),
                                  (["--history-base", self.base], "Supply --history")):
                r = subprocess.run([*cmd, *args], capture_output=True, text=True)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(failure, r.stderr)
            self.assertEqual(json.loads((out / "data/replay-1.json").read_text()), run)

    def test_bundle_without_authored_tours_or_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, dest = Path(tmp) / "repo", Path(tmp) / "bundle"
            a, b = create_demo(repo)
            subprocess.run([ROOT / "qatlas", "bundle", "--repo", repo, "--base", a, "--head", b, "--out", dest],
                           check=True, capture_output=True)
            project = json.loads((dest / "data/system.json").read_bytes())
            self.assertIsNone(project["runtime"])
            self.assertEqual(project["tours"], [])
            self.assertTrue(all(d["href"] not in ("walkthrough.tour", "trace.html") for d in project["related"]))
            (dest / "index.html").write_text("engineer's edit")
            with self.assertRaisesRegex(AtlasError, "Different files"):
                publish_directory(dest, {"index.html": "new"})
            self.assertEqual((dest / "index.html").read_text(), "engineer's edit")

    def test_cache_across_revisions_and_concurrent_writers(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "cache"
            base, head = snapshots(self.repo, [self.base, self.head], db)
            with patch("atlas.index.analyze_batch", side_effect=AssertionError("warm cache attempted a parse")):
                warm = snapshot(self.repo, "HEAD", db)
            self.assertEqual(warm.definitions, head.definitions)
            self.assertNotEqual(base.definitions, head.definitions)
            with closing(sqlite3.connect(db)) as conn:
                count = conn.execute("SELECT count(*) FROM qatlas_parse").fetchone()[0]
            self.assertEqual(count, len(set(base.blobs.values()) | set(head.blobs.values())))
            def insert(i):
                with open_cache(db) as cache:
                    cache.put("unit-" + str(i), dict(definitions=[], diagnostics=[]))
            with ThreadPoolExecutor(4) as pool:
                list(pool.map(insert, range(12)))
            run = subprocess.run([ROOT / "qatlas", "duplicates", "--repo", self.repo, "--cache", db, "--html", db],
                                 capture_output=True)
            self.assertNotEqual(run.returncode, 0)
            with open_cache(db) as cache:
                self.assertTrue(all(cache.get("unit-" + str(i)) for i in range(12)))
            with patch("atlas.workspace.rule_key", return_value="different-analysis"):
                with open_cache(db) as cache:
                    self.assertIsNone(cache.get("unit-1"))

    def test_junit_has_stable_verdicts_and_no_inferred_coverage(self):
        with tempfile.TemporaryDirectory() as tmp:
            xml = Path(tmp, "results.xml")
            doc = '<testsuites xmlns="urn:junit"><testsuite name="risk"><testsuite name="unit"><testcase name="price" classname="desk">{}</testcase></testsuite></testsuite></testsuites>'
            xml.write_text(doc.format(""))
            base = load_junit(xml, self.base)
            xml.write_text(doc.format('<failure message="changed result"/>'))
            head = load_junit(xml, self.head)
            change, = verdict_diff({"base": base, "head": head})
            self.assertEqual((change["base"], change["head"]), ("pass", "fail"))
            self.assertEqual(head["tests"][0]["functions"], [])
            self.assertIn("User-assigned", head["binding"])

    def test_partial_clone_never_fetches_missing_source_or_unrelated_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            origin, partial = Path(tmp, "origin"), Path(tmp, "partial")
            create_demo(origin)
            subprocess.run(["git", "-C", origin, "config", "uploadpack.allowFilter", "true"], check=True)
            subprocess.run(["git", "clone", "-q", "--filter=blob:none", "--no-checkout", origin.as_uri(), partial],
                           check=True, capture_output=True)
            def missing():
                result = subprocess.check_output(["git", "-C", partial, "rev-list", "--objects", "--missing=print", "HEAD"])
                return {r for r in result.splitlines() if r.startswith(b"?")}
            before = missing()
            self.assertTrue(before)
            with self.assertRaisesRegex(AtlasError, "unavailable locally"):
                snapshot(partial, "HEAD")
            self.assertEqual(before, missing())
            # The user can pre-stage only Atlas inputs, leaving other blobs absent.
            paths = subprocess.check_output(["git", "-C", origin, "ls-tree", "-r", "--name-only", "HEAD"]).splitlines()
            for path in paths:
                if path.endswith(b".q") or path == b".qatlas.json":
                    subprocess.check_output(["git", "-C", partial, "cat-file", "blob", "HEAD:" + path.decode()])
            remaining = missing()
            self.assertTrue(remaining)
            self.assertTrue(snapshot(partial, "HEAD").definitions)
            self.assertEqual(remaining, missing())

    def test_differences_preserve_evidence_boundaries(self):
        before = dict(digest="a", shape_digest="shape", name="f", path="a.q", ambiguous=False)
        after = dict(before, path="b.q", digest="b")
        self.assertEqual(source_basis("modified", before, after, [], []), "Layout or comments changed")
        self.assertIn("context", source_basis("modified", before, dict(after, processes=["RDB"]), [], []))
        changes = [dict(status="removed", base=before, head=None), dict(status="added", base=None, head=after)]
        self.assertEqual(move_candidates(changes)[0]["head_path"], "b.q")
        self.assertFalse(move_candidates(changes + [changes[1]]))
        obs = [dict(path="a.q", name="f", scenario="s", base={"x": None, "y": True}, head={"y": 1})]
        x, y = scenario_diff(obs)
        self.assertFalse(x["head_present"])
        self.assertEqual(y["status"], "different captured values")

    def test_probe_import_and_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            trace = json.loads((EXAMPLES / "replay/trace.json").read_bytes())
            keys = ("schema_version", "revision", "run_id", "scenario", "runtime", "producer", "sources")
            spec = {k: trace[k] for k in keys}
            spec.update(sites={}, streams=[])
            logs = {}
            for p in trace["processes"]:
                pid = p["id"]
                spec["streams"].append(dict(id=pid, label=p["label"], log=pid + ".jsonl"))
                rows = []
                for kind in ("event", "profile"):
                    for row in trace[kind + "s"]:
                        if row["process"] == pid:
                            site = row["source"] + str(row["line"])
                            spec["sites"][site] = {k: row[k] for k in ("source", "line")}
                            rows.append(dict(record=kind, site=site, **{k: v for k,v in row.items() if k not in ("process", "source", "line")}))
                rows.append(dict(record="finish", last_seq=p["last_seq"], dropped=0))
                logs[pid] = root / (pid + ".jsonl")
                logs[pid].write_text("".join(json.dumps(row) + "\n" for row in rows))
            spec_path = root / "probe.json"
            spec_path.write_text(json.dumps(spec))
            imported = build_capture(spec_path, self.repo, self.head)
            original = load_trace(EXAMPLES / "replay/trace.json", self.head, repo=self.repo)
            self.assertEqual(validate_trace(imported, self.head, repo=self.repo), original)
            log = logs["rdb-1"]
            log.write_text("\n".join(log.read_text().splitlines()[:-1]) + "\n")
            partial = validate_trace(build_capture(spec_path, self.repo, self.head), self.head, repo=self.repo)
            self.assertTrue(partial["limitations"])
            log.write_text('{"record":"event","site":"?"}\n')
            with self.assertRaisesRegex(AtlasError, "rdb-1.jsonl:1"):
                build_capture(spec_path, self.repo, self.head)
            original_pair = {"base": original, "head": original}
            self.assertEqual(len(profile_comparison(original_pair)["pairs"]), 1)
            self.assertFalse(profile_comparison(dict(original_pair, base=dict(original, scenario="other")))["pairs"])
            single = profile_comparison(dict(original_pair, base=None))
            self.assertFalse(single["pairs"])
            self.assertIn(f'{original["profiles"][0]["duration_ns"]:,} ns', " ".join(profile_lines(single)))
            self.assertEqual(single["runs"]["head"]["profiles"][0]["path"], "src/pricing.q")
