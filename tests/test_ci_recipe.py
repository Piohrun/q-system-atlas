"""Run the Jenkins agent's actual shell stages on the two-revision system fixture."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree as ET

from atlas.demo import create_demo

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/jenkins/review.sh"
EVIDENCE = ROOT / "examples/system/evidence"


@unittest.skipUnless(all(shutil.which(t) for t in ("tree-sitter", "git", "bash", "cc")), "needs Atlas parser tools")
class PipelineRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name, "existing checkout")
        cls.base, cls.head = create_demo(cls.repo, system=True)

    def stage(self, name, **settings):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ATLAS_")}
        env.update(ATLAS_HOME=str(ROOT), ATLAS_BASE=self.base, WORKSPACE=str(self.repo), BUILD_NUMBER="7")
        env.update({key: str(value) for key, value in settings.items()})
        return subprocess.run([SCRIPT, name], env=env, cwd=self.repo, capture_output=True, text=True)

    def collect(self, **settings):
        proc = self.stage("collect", **settings)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        directory = self.repo / proc.stdout.strip()
        self.assertIn("<html", (directory / "review.html").read_text())
        self.assertIn("review.html", (directory / "index.html").read_text())
        self.assertTrue((directory / "source.html").is_file())
        self.assertTrue((directory / "data/system.json").is_file())
        self.assertTrue((directory / "walkthrough.tour").is_file())
        self.assertGreater((directory / "review.txt").stat().st_size, 0)
        review = json.loads((directory / "data/review.json").read_bytes())
        self.assertEqual([review["base"], review["head"]], [self.base, self.head])
        return directory, review

    def test_two_real_resq_runs_and_observations(self):
        directory, review = self.collect(
            ATLAS_BASE_RESULTS=EVIDENCE / "base", ATLAS_HEAD_RESULTS=EVIDENCE / "head",
            ATLAS_BASE_STATE=EVIDENCE / "base/state.json", ATLAS_HEAD_STATE=EVIDENCE / "head/state.json",
            ATLAS_BASE_TRACE=ROOT / "examples/replay/base-trace.json", ATLAS_HEAD_TRACE=ROOT / "examples/replay/trace.json")
        self.assertEqual(review["evidence"]["head"]["tests"][0]["functions"], [".desk.reprice"])
        self.assertTrue(review["measurement_changes"])
        self.assertEqual(review["profiles"]["pairs"][0]["function"], ".desk.reprice")
        self.assertEqual(self.stage("check-head", ATLAS_REVIEW_DIR=directory.name).returncode, 0)

    def test_mutation_report_is_archived_with_survivors_linked_to_the_commit(self):
        source = subprocess.check_output(["git", "-C", self.repo, "show", self.head + ":src/pricing.q"])
        row = 1 + next(i for i, text in enumerate(source.split(b"\n")) if b"update" in text)
        report = dict(schemaVersion=1, kind="resq-mutation-report", framework="resQ",
                      vcs=dict(sha=self.head, branch="", dirty=False, status="ok"),
                      sources={"src/pricing.q": hashlib.sha256(source).hexdigest()}, filesChanged=[],
                      mutants=[dict(id=4, file="src/pricing.q", function=".desk.reprice", line=row,
                                    column=1 + source.split(b"\n")[row - 1].index(b"update"), mutator="statement",
                                    description="statement removed", status="survived", killedBy="")])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "mutation-report.json")
            path.write_text(json.dumps(report))
            directory, review = self.collect(ATLAS_HEAD_RESULTS=EVIDENCE / "head", ATLAS_HEAD_MUTATION=path)
            survivor, = review["mutation"]["head"]["rows"]
            self.assertIs(survivor["source_verified"], True)
            self.assertIn("mutant 4", (directory / "review.html").read_text())
            report["vcs"]["sha"] = self.base
            path.write_text(json.dumps(report))
            wrong = self.stage("collect", ATLAS_HEAD_MUTATION=path)
            self.assertEqual(wrong.returncode, 1)
            self.assertIn(f"records commit {self.base}", wrong.stderr)

    def separate_runs(self, directory):
        manifest_path = directory / "evidence.json"
        head = EVIDENCE / "head"
        shutil.copy(head / "test-results.json", directory / "correctness.json")
        shutil.copy(head / "coverage.json", directory / "coverage.json")
        report = json.loads((head / "test-results.json").read_bytes())
        report["run"]["id"] = "benchmark-run"
        report["tests"][0]["status"] = "fail"
        report["benchmarkAnalysis"] = dict(
            kind="resq-benchmark-analysis", schemaVersion=1, enabled=True,
            baselinePath="benchmarks.json", baselineStatus="loaded",
            method=dict(name="rank-sum", multipleComparison="Holm"),
            gate=dict(enabled=True, passed=False, deferred=False, reasons=["synthetic regression"]),
            comparisons=[])
        manifest_path.write_text(json.dumps(dict(schema_version=1, head=dict(
            report="correctness.json", coverage="coverage.json", benchmark_report="benchmarks.json"))))
        (directory / "benchmarks.json").write_text(json.dumps(report))
        return manifest_path, report

    def test_separate_benchmark_manifest_preserves_correctness_gate(self):
        with tempfile.TemporaryDirectory(dir=self.repo, prefix="separate runs ") as tmp:
            manifest, _ = self.separate_runs(Path(tmp))
            bundle, review = self.collect(ATLAS_EVIDENCE_MANIFEST=manifest.relative_to(self.repo),
                                          ATLAS_BASE_RESULTS=EVIDENCE / "base")
            run = review["evidence"]["head"]
            benchmark = review["benchmark_evidence"]["head"]
            self.assertEqual(run["tests"][0]["status"], "pass")
            self.assertEqual(run["tests"][0]["functions"], [".desk.reprice"])
            self.assertEqual((benchmark["run_id"], benchmark["revision"]), ("benchmark-run", self.head))
            self.assertEqual(benchmark["revision_binding"], "resq-commit")
            self.assertFalse(benchmark["benchmark_analysis"]["gate"]["passed"])
            for path, receipt in (
                (manifest, review["evidence_manifest"]),
                (Path(tmp) / "benchmarks.json", review["artifacts"]["head"]["resq_benchmark_report"]),
            ):
                self.assertEqual(receipt["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            self.assertIn("Head separate benchmark run", (bundle / "review.html").read_text())
            self.assertIn("benchmark-run · no comparisons · gate failed", (bundle / "review.txt").read_text())
            self.assertEqual(self.stage("check-head", ATLAS_REVIEW_DIR=bundle.name).returncode, 0)

    def test_separate_evidence_rejects_conflicting_or_unbound_runs(self):
        before = set(self.repo.glob("atlas-review-*"))
        with tempfile.TemporaryDirectory() as tmp:
            manifest, report = self.separate_runs(Path(tmp))
            benchmarks = Path(tmp) / "benchmarks.json"
            for run_id, vcs, error in (
                ("benchmark-run", dict(sha=self.base), "differs from the requested Git revision"),
                ("benchmark-run", {}, "must report the matching Git commit"),
                ("benchmark-run", dict(sha=self.head, dirty=True), "without a dirty-tree flag"),
                ("system-demo-head", dict(sha=self.head), "must have distinct run IDs"),
            ):
                with self.subTest(run_id=run_id, vcs=vcs):
                    report["run"].update(id=run_id, vcs=vcs)
                    benchmarks.write_text(json.dumps(report))
                    result = self.stage("collect", ATLAS_EVIDENCE_MANIFEST=manifest)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stderr)
            report["run"].update(id="benchmark-run", vcs=dict(sha=self.head))
            benchmarks.write_text(json.dumps(report))
            primary = Path(tmp) / "correctness.json"
            correctness = json.loads(primary.read_bytes())
            correctness["run"]["vcs"]["dirty"] = True
            primary.write_text(json.dumps(correctness))
            dirty = self.stage("collect", ATLAS_EVIDENCE_MANIFEST=manifest)
            self.assertNotEqual(dirty.returncode, 0)
            self.assertIn("The head coverage run must report the matching Git commit", dirty.stderr)
            overlap = self.stage("collect", ATLAS_EVIDENCE_MANIFEST=manifest, ATLAS_HEAD_RESULTS=EVIDENCE / "head")
            self.assertNotEqual(overlap.returncode, 0)
            self.assertIn("Set head.report in the evidence manifest or by flag once", overlap.stderr)
        self.assertEqual(set(self.repo.glob("atlas-review-*")), before)

    def test_junit_failure_remains_available_for_archiving(self):
        source = self.repo / "head results.xml"
        suite = ET.Element("testsuite", name="Assessment", tests="1", failures="1")
        case = ET.SubElement(suite, "testcase", classname="Exposure", name="limit")
        ET.SubElement(case, "failure", message="Exceeded")
        ET.ElementTree(suite).write(source, encoding="utf-8", xml_declaration=True)
        directory, review = self.collect(ATLAS_HEAD_JUNIT=source.name)
        self.assertEqual((directory / "junit.xml").read_bytes(), source.read_bytes())
        self.assertEqual(review["evidence"]["head"]["tests"][0]["status"], "fail")
        gate = self.stage("check-head", ATLAS_REVIEW_DIR=directory.name)
        self.assertEqual(gate.returncode, 1)
        self.assertIn("Assessment / Exposure / limit", gate.stdout)
        self.assertTrue((directory / "review.html").is_file())

    def test_source_only_and_runner_status(self):
        directory, review = self.collect()
        self.assertIsNone(review["evidence"]["head"])
        self.assertEqual(self.stage("check-head", ATLAS_REVIEW_DIR=directory.name).returncode, 0)
        failed = self.stage("check-head", ATLAS_REVIEW_DIR=directory.name, ATLAS_HEAD_EXIT=17)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("17", failed.stdout)
        retry, repeated = self.collect()
        self.assertNotEqual(directory, retry)
        self.assertEqual(review, repeated)

    def test_invalid_ref_or_mismatched_evidence_produces_no_bundle(self):
        before = set(self.repo.glob("atlas-review-*"))
        bad = self.stage("collect", ATLAS_BASE='no-such;touch marker')
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse((self.repo / "marker").exists())
        mismatch = self.stage("collect", ATLAS_HEAD_RESULTS=EVIDENCE / "base")
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn("differs from the requested Git revision", mismatch.stderr)
        self.assertEqual(set(self.repo.glob("atlas-review-*")), before)


if __name__ == "__main__":
    unittest.main()
