import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.deployment_receipt import attach
from atlas.index import Snapshot
from atlas.release_inputs import inventory
from atlas.repository import AtlasError, manifest


class ReleaseInputs(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.git = fixture_git(self.repo)
        self.spec = {"files": ["etc/*", "missing/*"], "runtime_id": "q build 1",
                     "complete": True, "launch_flags": ["-s", "4", "-t", "100"]}
        self.config = {"schema_version": 1, "processes": {"RDB": ["rdb.q"]}, "release_inputs": {"RDB": self.spec}}

    def test_immutable_asset_bytes_modes_and_unverified_inputs(self):
        folder = self.repo / "etc"
        folder.mkdir()
        binary = folder / "adapter.so"
        content = bytes(range(256)) * 4200
        binary.write_bytes(content)
        binary.chmod(0o755)
        (folder / "link").symlink_to("adapter.so")
        (folder / "large").write_text("version https://git-lfs.github.com/spec/v1\noid sha256:test\n")
        self.git("add", ".")
        self.git("commit", "-qm", "inputs")
        snap = Snapshot(self.git("rev-parse", "HEAD"), config=manifest(json.dumps(self.config)))
        binary.write_bytes(b"working tree")
        cache = {}
        first = inventory(self.repo, snap, cache)["RDB"]
        self.assertEqual(first["assets"], {"etc/adapter.so": {"sha256": hashlib.sha256(content).hexdigest(), "mode": "100755"}})
        self.assertEqual({g["path"] for g in first["gaps"]}, {"etc/link", "etc/large", "missing/*"})
        self.assertEqual(first["launch_flags"], self.spec["launch_flags"])
        self.assertEqual(first, inventory(self.repo, snap, cache)["RDB"])

    def test_exact_contract_path_and_unavailable_blob(self):
        self.config["processes"]["Risk"] = ["risk.q"]
        self.spec["files"] = []
        self.spec["contracts"] = {"trade.upd": {"path": "topics[2].json", "consumers": ["Risk"]}}
        path = self.repo / "topics[2].json"
        path.write_text('{"columns":["px"]}')
        self.git("add", ".")
        self.git("commit", "-qm", "contract")
        rev = self.git("rev-parse", "HEAD")
        snapshot = Snapshot(rev, config=manifest(json.dumps(self.config)))
        result = inventory(self.repo, snapshot, {})["RDB"]
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(result["contracts"]["trade.upd"], dict(path=path.name, consumers=["Risk"], sha256=sha))
        oid = self.git("rev-parse", "HEAD:" + path.name)
        (self.repo / ".git/objects" / oid[:2] / oid[2:]).unlink()
        partial = inventory(self.repo, snapshot, {})["RDB"]
        self.assertIsNone(partial["contracts"]["trade.upd"]["sha256"])
        self.assertIn("unavailable locally", partial["gaps"][0]["reason"])

    def test_invalid_and_absent_declarations(self):
        self.assertEqual(inventory(self.repo, Snapshot("not-used"), {}), {})
        for field, value in (("files", ["/secrets.json"]), ("files", ["../x"]), ("runtime_id", None),
                             ("launch_flags", "-s 4"), ("complete", 1), ("release", True)):
            with self.subTest(field=field):
                cfg = dict(self.config, release_inputs={"RDB": dict(self.spec, **{field: value})})
                with self.assertRaises(AtlasError):
                    manifest(json.dumps(cfg))


class DeploymentReceipt(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "receipt.json"
        self.revisions = ("1" * 40, "2" * 40)
        self.shas = ("a" * 64, "b" * 64)
        self.row = dict(process="Book", status="reload-review", reasons=[], advice="Check captures.", base=dict(revision=self.revisions[0], release_sha256=self.shas[0], complete=True),
                        head=dict(revision=self.revisions[1], release_sha256=self.shas[1], complete=True))
        self.report = dict(processes=[self.row])
        self.record = dict(process="Book", instance="book-2", build_revision=self.revisions[0],
                           release_sha256=self.shas[0], reload_history_complete=True, reloads=[])
        self.doc = dict(schema_version=1, kind="atlas-deployment-receipt", captured_at="2026-08-01T02:00:00Z",
                        instances=[self.record])

    def run_attach(self):
        self.path.write_text(json.dumps(self.doc))
        attach(self.report, self.path)

    def test_match_scope_and_provenance(self):
        self.run_attach()
        self.assertEqual(self.row["deployed"][0]["match"], "base")
        self.assertEqual(self.report["deployment_receipt"]["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.row["base"]["complete"] = False
        self.row.pop("deployed")
        self.run_attach()
        self.assertEqual(self.row["deployed"][0]["match"], "unverified")

    def test_reloads_missing_history_and_contradictory_build(self):
        for overrides in (dict(reloads=[dict(path="a.q", sha256=self.shas[1])]),
                          dict(reload_history_complete=False), dict(release_sha256=self.shas[1])):
            self.doc["instances"] = [dict(self.record, **overrides)]
            self.row.pop("deployed", None)
            self.run_attach()
            self.assertEqual(self.row["deployed"][0]["match"], "unverified")

    def test_unexpected_live_digest_overrides_an_unchanged_git_assessment(self):
        self.row.update(status="no-known-change", source_status="no-known-change")
        self.doc["instances"] = [dict(self.record, build_revision="3" * 40, release_sha256="c" * 64)]
        self.run_attach()
        self.assertEqual(self.row["deployed"][0]["match"], "neither")
        self.assertEqual(self.row["status"], "uncertain")
        self.assertEqual(self.row["source_status"], "no-known-change")
        self.assertEqual(self.row["reasons"][-1]["kind"], "instance-evidence")

    def test_malformed_receipt_does_not_partially_attach(self):
        for bad in (self.record, dict(self.record, process="Unknown"), dict(self.record, release_sha256="aaa"),
                    dict(self.record, reloads=[dict(path="/tmp/x", sha256=self.shas[1])])):
            self.doc["instances"] = [self.record, bad]
            with self.assertRaises(AtlasError):
                self.run_attach()
            self.assertNotIn("deployed", self.row)

    def test_instance_gap_preserves_known_restart_review(self):
        self.row.update(status="restart-review", advice="Read the restart runbook.")
        self.record["reload_history_complete"] = False
        self.run_attach()
        self.assertEqual(self.row["status"], "restart-review")
        self.assertTrue(self.row["incomplete_evidence"])
        self.assertEqual(self.row["deployed"][0]["match"], "unverified")
