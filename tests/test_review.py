"""End-to-end regressions for immutable revision reads and provenance boundaries."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from atlas.cli import grammar
from atlas.demo import EXAMPLES, create_demo
from atlas.index import index
from atlas.repository import AtlasError, blob_reader, resolve
from atlas.review import compare, observations, table_sites

ROOT = Path(__file__).resolve().parents[1]


class RevisionReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = grammar()
        cls.lib = cls.build.__enter__()
        cls.addClassCleanup(cls.build.__exit__, None, None, None)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = Path(self.tmp.name) / "fixture"
        self.base, self.head = create_demo(self.repo)

    def snapshot_pair(self, a, b):
        with blob_reader(self.repo) as read:
            cache = {}
            return [index(self.repo, resolve(self.repo, r), self.lib, read, cache) for r in (a, b)]

    def commit(self, subject):
        for args in (["add", "."], ["commit", "-qm", subject]):
            subprocess.run(["git", "-C", self.repo, "-c", "user.name=Fixture", "-c",
                            "user.email=atlas@example.invalid", "-c", "commit.gpgsign=false", *args], check=True)
        return resolve(self.repo, "HEAD")

    def review(self, a, b):
        return compare(*self.snapshot_pair(a, b), {"base": None, "head": None}, ({}, {}))

    def test_index_reads_git_blobs_and_preserves_working_file(self):
        file = self.repo / "src/pricing.q"
        file.write_text("not the committed data\n")
        doc = self.review(self.base, self.head)
        self.assertEqual(file.read_text(), "not the committed data\n")
        change, = doc["changes"]
        self.assertEqual(change["name"], ".desk.reprice")
        self.assertIn("write-column-by-name", [f["kind"] for f in change["added"]])
        self.assertEqual(change["capabilities"], ["Intraday repricing"])
        self.assertTrue(any(r["name"] == ".risk.dispatch" and r["kind"] == "unresolved-apply-or-index"
                            for r in doc["unresolved_sites"]))
        self.assertEqual(change["callers"][0]["name"], ".desk.close")
        self.assertIn("risk/report.q", [r["path"] for r in doc["source_sites"]])
        self.assertNotIn(str(self.repo), json.dumps(doc))

    def test_explicit_repo_wins_over_git_hook_environment(self):
        with patch.dict(os.environ, {"GIT_DIR": str(self.repo / "nonexistent-other-checkout")}):
            self.assertEqual(resolve(self.repo, "HEAD"), self.head)

    def test_recovered_source_is_uncertain_and_does_not_remove_known_write(self):
        (self.repo / "src/pricing.q").write_text(".desk.reprice:{[x]\n")
        broken = self.commit("introduce parse recovery")
        doc = self.review(self.head, broken)
        change, = doc["changes"]
        self.assertEqual((change["status"], change["added"], change["removed"]), ("uncertain", [], []))
        self.assertTrue(any(d["path"] == "src/pricing.q" and d["side"] == "head" for d in doc["diagnostics"]))

    def test_top_level_edit_only_has_explicit_review_gap(self):
        (self.repo / "config.q").write_text("cutoff:42;\n")
        doc = self.review(self.head, self.commit("add configuration"))
        self.assertEqual(doc["changes"], [])
        self.assertEqual(doc["changed_files"], [{"path": "config.q", "status": "added"}])
        self.assertTrue(any("Top-level q code changed" in n["message"] for n in doc["diagnostics"]))

    def test_deletion_keeps_base_evidence_and_caller_side(self):
        (self.repo / "src/pricing.q").unlink()
        doc = self.review(self.head, self.commit("delete writer"))
        change, = doc["changes"]
        self.assertEqual(change["status"], "removed")
        self.assertEqual(change["callers"][0]["side"], "base")
        caller, = [r for r in doc["resolution_changes"] if r["caller"] == ".desk.close"]
        self.assertEqual(caller["base"]["candidates"], ["src/pricing.q"])
        self.assertEqual(caller["head"]["candidates"], [])
        self.assertTrue(any(f["target"] == "trade.px" for f in change["removed"]))

    def test_read_from_a_table_binding_is_discoverable(self):
        base, _ = self.snapshot_pair(self.base, self.head)
        self.assertTrue(any(s["kind"] == "read-table-binding" for s in table_sites(base, "base")["trade"]))

    def test_duplicate_definition_does_not_create_a_removed_effect(self):
        path = self.repo / "src/pricing.q"
        path.write_bytes(path.read_bytes() * 2)
        doc = self.review(self.head, self.commit("redefine name"))
        self.assertEqual(doc["changes"][0]["status"], "uncertain")

    def test_reject_state_for_wrong_blob(self):
        base, head = self.snapshot_pair(self.base, self.head)
        file = EXAMPLES / "evidence" / "head" / "state.json"
        with self.assertRaisesRegex(AtlasError, "digest differs"):
            observations(file, base)
        self.assertTrue(observations(file, head))

    def test_standalone_demo_repeats_and_conflicting_outputs_rejected(self):
        cmd = [str(ROOT / "qatlas"), "demo", "--format", "json"]
        first = subprocess.check_output(cmd, cwd=self.tmp.name)
        self.assertEqual(first, subprocess.check_output(cmd, cwd=self.tmp.name))
        doc = json.loads(first)
        self.assertEqual(doc["observations"][0]["head"]["Stored trade.px"], [20, 40])
        dest = Path(self.tmp.name) / "existing.txt"
        dest.write_text("keep")
        run = subprocess.run(cmd + ["--html", str(dest), "--json", str(dest)], capture_output=True)
        self.assertNotEqual(run.returncode, 0)
        self.assertEqual(dest.read_text(), "keep")
