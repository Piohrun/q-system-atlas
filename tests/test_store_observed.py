import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import EXAMPLES, create_demo
from atlas.store_observed import collect, lookup_observed, persist
from atlas.workspace import snapshot


class StoredObservationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.repo = Path(cls.temp.name) / "repo"
        _, head = create_demo(cls.repo, system=True)
        cls.snap = snapshot(cls.repo, head)

    def connection(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE atlas_snapshots(snapshot_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO atlas_snapshots VALUES ('snapshot')")
        db.commit()
        return db

    def test_repeated_attachment_is_immutable_and_source_bound(self):
        db = self.connection()
        self.assertEqual(lookup_observed(db, "snapshot", ".desk.reprice")["total"], 0)
        for inputs in (dict(state=EXAMPLES / "system/evidence/head/state.json"),
                       dict(report=EXAMPLES / "system/evidence/head/test-results.json",
                            coverage=EXAMPLES / "system/evidence/head/coverage.json"),
                       dict(trace=EXAMPLES / "replay/trace.json")):
            attachment, rows = collect(self.snap, self.repo, **inputs)
            self.assertTrue(persist(db, "snapshot", attachment, rows))
            self.assertFalse(persist(db, "snapshot", attachment, rows))
        evidence = lookup_observed(db, "snapshot", ".desk.reprice")
        categories = {a["category"] for a in evidence["attachments"]}
        self.assertEqual(categories, {"resq", "state", "trace"})
        observed = next(row for row in evidence["rows"] if row["kind"] == "scenario measurement")
        self.assertEqual(observed["site"]["blob"], self.snap.blobs["src/pricing.q"])
        self.assertEqual(observed["details"]["values"]["Stored trade.px"], [20, 40])
        hit = next(r for r in evidence["rows"] if r["kind"] == "attributed test hit")
        self.assertEqual(hit["site"]["sha256"], self.snap.hashes["src/pricing.q"])
        self.assertEqual(len(lookup_observed(db, "snapshot", ".desk.reprice", limit=1)["rows"]), 1)
        scope = lookup_observed(db, "snapshot", "trade", process="rdb-1")
        self.assertTrue(all(row["process"] == "rdb-1" for row in scope["rows"]))
        self.assertTrue(any(row["kind"] == "IPC delivery" for row in scope["rows"]))

    def test_dirty_hit_remains_reported_and_a_failed_insert_rolls_back(self):
        original = EXAMPLES / "system/evidence/head/test-results.json"
        doc = json.loads(original.read_bytes())
        doc["run"].setdefault("vcs", {})["dirty"] = True
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "sensitive.json"
            raw.write_text(json.dumps(doc))
            meta, rows = collect(self.snap, self.repo, report=raw, coverage=original.with_name("coverage.json"))
        self.assertEqual(meta["revision_binding"], "dirty")
        self.assertFalse(any(r["kind"] == "attributed test hit" for r, _ in rows))
        self.assertTrue(any(r["kind"] == "reported test hit" for r, _ in rows))
        db = self.connection()
        with self.assertRaises(sqlite3.IntegrityError):
            persist(db, "missing-snapshot", meta, rows)
        self.assertEqual(lookup_observed(db, "snapshot", ".desk.reprice")["total"], 0)

    def test_cli_repeat_resolves_original_inputs_after_worktree_changes(self):
        import subprocess
        tool = EXAMPLES.parent / "qatlas"
        with TemporaryDirectory() as tmp:
            # A separate directory avoids editing the shared/native control fixture.
            source = Path(tmp) / "app"
            _, revision = create_demo(source, system=True)
            db = Path(tmp) / "evidence.sqlite"
            common = ["--project", "rates", "--store", db]
            subprocess.run([tool, "index", "--repo", source, *common], check=True, capture_output=True)
            cmd = [tool, "attach", "--repo", source, *common, "--state", EXAMPLES / "system/evidence/head/state.json"]
            first, second = [json.loads(subprocess.check_output(cmd)) for _ in range(2)]
            self.assertTrue(first["created"])
            self.assertFalse(second["created"])
            self.assertEqual(first["attachment_id"], second["attachment_id"])
            source.rename(Path(tmp) / "unavailable-worktree")
            result = json.loads(subprocess.check_output([tool, "evidence", ".desk.reprice", "--revision", revision,
                                                         *common, "--format", "json"], cwd=tmp))
            observed, = result["observations"]["rows"]
            self.assertEqual(observed["basis"], "function and source digest match")
            self.assertEqual(observed["site"]["path"], "src/pricing.q")
            empty = json.loads(subprocess.check_output([tool, "evidence", ".desk.reprice", "--revision", revision,
                                                        *common, "--offset", "5000", "--format", "json"], cwd=tmp))
            self.assertEqual(empty["observations"]["total"], 1)

    def test_structured_failure_and_error_details_persisted_and_searchable(self):
        original = EXAMPLES / "system/evidence/head/test-results.json"
        doc = json.loads(original.read_bytes())
        doc["tests"][0]["status"] = "error"
        doc["tests"][0]["failureDetails"] = [{"assertion": "musteq", "ordinal": 1, "summary": "expected 2, got 3"}]
        doc["tests"][0]["errorDetail"] = {
            "signal": "domain",
            "phase": "test",
            "file": "tests/test_pricing.q",
            "suite": "Repricing",
            "test": "preserve the row count",
            "omittedRunnerFrames": 0,
            "omittedMiddleFrames": 0,
            "frames": [{"index": 0, "file": "src/pricing.q", "line": 2, "function": ".desk.helper",
                        "code": "1+`a", "raw": "  [0] src/pricing.q:2:.desk.helper:\n  1+`a"}],
        }
        with TemporaryDirectory() as tmp:
            raw = Path(tmp) / "test-results.json"
            raw.write_text(json.dumps(doc))
            meta, rows = collect(self.snap, self.repo, report=raw)
        db = self.connection()
        self.assertTrue(persist(db, "snapshot", meta, rows))
        by_signal = lookup_observed(db, "snapshot", "domain")
        self.assertEqual(by_signal["total"], 1)
        self.assertEqual(by_signal["rows"][0]["details"]["error_detail"]["signal"], "domain")
        self.assertEqual(by_signal["rows"][0]["details"]["failure_details"][0]["assertion"], "musteq")
        by_frame_fn = lookup_observed(db, "snapshot", ".desk.helper")
        self.assertEqual(by_frame_fn["total"], 1)
