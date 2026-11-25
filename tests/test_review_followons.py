import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas import contract_pins, guide_evidence, resq_quality, test_suggestions
from atlas.demo import fixture_git
from atlas.index import Snapshot
from atlas.repository import AtlasError
from atlas.workspace import snapshot
from tools.collect_deployment_receipt import collect


HEAD = "1" * 40
PRIOR = "2" * 40
OLD = "a" * 64
NEW = "b" * 64


class Followons(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def json(self, name, data):
        file = self.root / name
        file.write_text(json.dumps(data))
        return file

    def test_native_mutant_coordinates_require_matching_source_receipt(self):
        repo = self.root / "repo"
        git = fixture_git(repo)
        source = b".desk.tier:{[x] $[x>=5;2;1]}\n"
        (repo / "tier.q").write_bytes(source)
        git("add", ".")
        git("commit", "-qm", "tier")
        snap = snapshot(repo, "HEAD")
        changes = [dict(path="tier.q", name=".desk.tier", head=True)]
        row = dict(id=0, file="tier.q", function=".desk.tier", mutation="comparison", line=1, column=20,
                   mutator="comparison", description="threshold change", status="survived")
        result = dict(kind="resq-mutation-report", schemaVersion=1, mutants=[row], filesChanged=[])
        report = self.json("mutation.json", result)
        model = resq_quality.mutations(report, None, snap, changes, "head")
        self.assertNotIn("source_verified", model["rows"][0])
        receipt = dict(kind="atlas-resq-mutation-receipt", schema_version=1, clean_checkout=True,
                       revision=snap.revision, sources={"tier.q": hashlib.sha256(source).hexdigest()},
                       report_sha256=hashlib.sha256(report.read_bytes()).hexdigest())
        attached = resq_quality.mutations(report, self.json("receipt.json", receipt), snap, changes, "head")
        self.assertEqual(attached["rows"][0]["change_index"], 0)
        self.assertIs(attached["rows"][0]["source_verified"], True)
        receipt["sources"]["tier.q"] = OLD
        with self.assertRaisesRegex(AtlasError, "does not match"):
            resq_quality.mutations(report, self.json("receipt.json", receipt), snap, changes, "head")
        receipt["sources"]["tier.q"] = hashlib.sha256(source).hexdigest()
        result["filesChanged"] = [{"path":"tier.q", "change":"restored"}]
        report = self.json("mutation.json", result)
        receipt["report_sha256"] = hashlib.sha256(report.read_bytes()).hexdigest()
        attached = resq_quality.mutations(report, self.json("receipt.json", receipt), snap, changes, "head")
        self.assertNotIn("source_verified", attached["rows"][0])

    def test_reported_performance_gate_and_baseline_visible(self):
        comp = dict(benchmarkId="b", testId="t", suite="Market", description="Tier", unit="nanoseconds",
                    classification="inconclusive", reason="environment-mismatch", file="tests/bench.q",
                    comparable=False, workloadMatch=True, environmentMatch=False, environmentAccepted=False,
                    baselineRuns=12, currentRuns=12, relativeChangePercent=17.0, adjustedPValue=None)
        analysis = dict(enabled=True, kind="resq-benchmark-analysis", schemaVersion=1,
                        method=dict(name="Mann-Whitney U", multipleComparison="Holm-Bonferroni"),
                        baselinePath="prior.json", baselineStatus="ok",
                        gate=dict(enabled=True, passed=True, deferred=True, reasons=[]), comparisons=[comp])
        model = resq_quality.benchmark_analysis(analysis)
        html = resq_quality.render_quality({"evidence":{"head":{"benchmark_analysis":model, "binding":"Recorded commit matches"}}})
        for phrase in ("prior.json", "deferred", "inconclusive", "environment-mismatch", "adjusted p unavailable"):
            self.assertIn(phrase, html)

    def test_guide_fingerprint_changes_and_preserves_partial_unknown(self):
        review = dict(head=HEAD, release_impact={"algorithm":"release-v1", "processes":[
            dict(process="RDB", head=dict(topology_sha256=OLD, semantic_sha256=NEW, complete=False))]},
            map_delta={"algorithm":"map-v1", "scopes":[dict(name="RDB", scope_kind="process", head=dict(present=True, gap_count=1))]})
        note = dict(id="architecture", path="docs/map.md", process="RDB", reviewed_revision=PRIOR, sha256=OLD)
        path = self.json("guides.json", dict(kind="atlas-guide-evidence", schema_version=1, guides=[
            dict(note, layer="topology", algorithm="map-v1"),
            dict(note, id="runbook", layer="syntax", algorithm="release-v1"),
            dict(note, id="legacy", layer="syntax", algorithm="old-format")]))
        rows = {r["id"]:r["status"] for r in guide_evidence.check(path, review)["guides"]}
        self.assertEqual(rows, {"architecture":"unverified", "runbook":"needs-review", "legacy":"unverified"})

    def test_external_contract_candidate_can_change_with_same_local_pin(self):
        pin = dict(project="Feed", process="Publisher", contract="trade", sha256=OLD)
        config = dict(release_inputs={"Risk":{"external_contracts":{"input":pin}}})
        snap = Snapshot(HEAD, config=config)
        upstream = self.json("feed.json", dict(head=PRIOR, release_impact=dict(head=PRIOR,
                             wire_artifacts=dict(head=[dict(process="Publisher", contract="trade", sha256=NEW)]))))
        model = dict(processes=[dict(process="Risk", status="no-known-change", reasons=[])])
        contract_pins.attach(model, snap, [("Feed", upstream)])
        self.assertEqual(model["processes"][0]["status"], "contract-review")
        check, = model["upstream_contracts"]["checks"]
        self.assertEqual((check["upstream_revision"], check["upstream_sha256"]), (PRIOR, NEW))
        contract_pins.attach(model, snap, [])
        self.assertEqual(model["processes"][0]["status"], "contract-review")
        self.assertTrue(model["processes"][0]["incomplete_evidence"])

    def test_suggests_only_revision_attributed_paths_in_candidate(self):
        a = Snapshot(PRIOR, blobs={"test.q":"old","deleted.q":"yes"})
        b = Snapshot(HEAD, blobs={"test.q":"new","dirty.q":"yes"})
        review = dict(changes=[], test_plan=dict(runs={
            "base":dict(revision_binding="resq-commit", tests=[dict(id="one",file="test.q"),dict(id="two",file="deleted.q")]),
            "head":dict(revision_binding="dirty",tests=[dict(id="three",file="dirty.q")])},
            bindings=[dict(name=".desk.f",base=dict(direct=["one","two"]),head=dict(direct=["three"]))]))
        result = test_suggestions.build(review,a,b)
        row, = result["test_files"]
        self.assertEqual((row["path"], row["source_changed"]), ("test.q",True))
        self.assertIn("full-suite", result["full_suite"])

    def test_supervisor_reports_gap_including_missing_tail(self):
        book = dict(process="Book", instance="book-01")
        launch = dict(book, sequence=1, kind="launch", build_revision=HEAD, release_sha256=OLD)
        reload = dict(book, sequence=3, kind="reload", path="app.q", sha256=NEW)
        doc = dict(schema_version=1, kind="atlas-supervisor-export", captured_at="2026-01-01T00:00:00Z",
                   events=[launch,reload], active=[dict(book, sequence=3)])
        instance, = collect(json.dumps(doc).encode())["instances"]
        self.assertFalse(instance["reload_history_complete"])
        self.assertEqual(instance["reloads"], [{"path":"app.q","sha256":NEW}])
        doc["events"].pop()
        instance, = collect(json.dumps(doc).encode())["instances"]
        self.assertFalse(instance["reload_history_complete"])
        doc["active"][0]["sequence"] = 1
        instance, = collect(json.dumps(doc).encode())["instances"]
        self.assertTrue(instance["reload_history_complete"])
