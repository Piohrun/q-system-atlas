import json
from pathlib import Path
import tempfile
import unittest

from atlas.evidence import load_evidence


HERE = Path(__file__).resolve().parents[1] / "examples/evidence"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.report = json.loads((HERE / "head/test-results.json").read_text())
        self.coverage = json.loads((HERE / "head/coverage.json").read_text())
        self.sha = self.report["run"]["vcs"]["sha"]
        self.context = self.coverage["contextMeasurement"]["contexts"][0]
        self.test = self.report["tests"][0]
        self.id = self.test["testId"]

    def read(self, with_coverage=True, tracked=None):
        root = Path(self.tmp.name)
        (root / "r.json").write_text(json.dumps(self.report))
        (root / "c.json").write_text(json.dumps(self.coverage))
        return load_evidence(root / "r.json", root / "c.json" if with_coverage else None, self.sha, tracked=tracked)

    def test_committed_captures(self):
        for side in ("base", "head"):
            with self.subTest(side=side):
                report = HERE / side / "test-results.json"
                sha = json.loads(report.read_text())["run"]["vcs"]["sha"]
                evidence = load_evidence(report, report.with_name("coverage.json"), sha)
                row, = evidence["tests"]
                self.assertEqual(row["id"], self.id)
                self.assertEqual(row["functions"], [".desk.reprice"])
                self.assertEqual(row["locations"], {".desk.reprice": ["src/pricing.q"]})
                self.assertEqual(row["status"], "pass")
                self.assertEqual(evidence["binding"], "Commit recorded by resQ matches")
                self.assertEqual(side == "head", any("Suite modified globals" in d for d in evidence["diagnostics"]))

    def reloaded_source(self, **site_fields):
        """Shape of a resQ run in which a second test file loaded the source again."""
        site = dict(siteId="statement_1", function=".desk.reprice", line=2, column=2, eligible=True, instrumented=True,
                    hits=1, lambdaDepth=0, anonymous=False, **site_fields)
        self.coverage["files"] = [dict(path="src/pricing.q", statementSites=[site], branches=[])]
        self.context["metrics"] = [dict(contextId=self.context["contextId"], kind="statement", file="src/pricing.q",
                                        function="", siteId="statement_1", edgeIndex=-1, edgeLabel="", hits=1)]
        return self.read()

    def test_statement_hits_keep_the_function_when_its_entry_metric_is_absent(self):
        evidence = self.reloaded_source()
        row, = evidence["tests"]
        self.assertEqual(row["locations"], {".desk.reprice": ["src/pricing.q"]})
        self.assertEqual(row["functions"], [".desk.reprice"])
        note, = [item for item in evidence["limitations"] if "no function-entry metric" in item]
        self.assertIn("1 function(s)", note)
        site, = evidence["coverage_sites"]
        self.assertEqual(site["outcomes"][0]["test_ids"], [self.id])

    def test_function_entry_metrics_need_no_statement_basis(self):
        entry = dict(next(m for m in self.context["metrics"] if m["kind"] == "function"))
        evidence = self.reloaded_source()
        self.context["metrics"].append(entry)
        both = self.read()
        self.assertEqual(both["tests"][0]["locations"], evidence["tests"][0]["locations"])
        self.assertFalse(any("no function-entry metric" in item for item in both["limitations"]))
        nested = self.reloaded_source(lambdaId="lambda_1")
        self.assertEqual(nested["tests"][0]["functions"], [".desk.reprice"])
        self.coverage["files"][0]["statementSites"][0]["lambdaDepth"] = 1
        self.context["metrics"] = self.context["metrics"][:1]
        inner = self.read()
        self.assertEqual(inner["tests"][0]["functions"], [])
        # An explicit zero-hit entry metric contradicts the inference and wins.
        self.coverage["files"][0]["statementSites"][0]["lambdaDepth"] = 0
        self.context["metrics"].append(dict(entry, hits=0))
        self.assertEqual(self.read()["tests"][0]["functions"], [])

    def test_contexts_without_any_hit_are_reported(self):
        self.context["metrics"] = []
        evidence = self.read()
        self.assertEqual(evidence["tests"][0]["functions"], [])
        self.assertTrue(any("No test context recorded a coverage hit" in item for item in evidence["limitations"]))
        self.assertFalse(any("No test context recorded" in item for item in self.reloaded_source()["limitations"]))

    def test_branch_metric_requires_agreement_between_index_and_label(self):
        metric = dict(self.context["metrics"][0], kind="branch", edgeIndex=0, edgeLabel="false", hits=1)
        self.context["metrics"] = [metric]
        with self.assertRaisesRegex(ValueError, "branch label"):
            self.read()

    def test_wrong_run_or_sha(self):
        self.coverage["runId"] = "other"
        with self.assertRaisesRegex(ValueError, "run IDs"):
            self.read()
        self.coverage["runId"] = self.report["run"]["id"]
        self.report["run"]["vcs"]["sha"] = "f" * 40
        with self.assertRaisesRegex(ValueError, "run.vcs.sha"):
            self.read()

    def test_conflicting_ci_and_manifest_revision(self):
        self.report["run"]["ci"]["commitSha"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "ci.commitSha"):
            self.read()
        self.report["run"].pop("ci")
        self.report["manifest"] = {"revision": {"sha": "1" * 40}}
        with self.assertRaisesRegex(ValueError, "manifest.revision.sha"):
            self.read()

    def test_no_sha_and_no_coverage(self):
        self.report["run"].pop("vcs")
        result = self.read(with_coverage=False)
        self.assertIn("User-assigned", result["binding"])
        self.assertEqual(result["tests"][0]["functions"], [])
        self.assertTrue(any("No coverage" in v for v in result["limitations"]))

    def test_dirty_run_and_incomplete_profile_remain_visible(self):
        self.report["run"]["vcs"]["dirty"] = True
        self.report["completeness"] = {"evidenceComplete": False}
        self.report["run"]["completion"] = {"complete": False}
        result = self.read()
        self.assertIn("dirty", result["binding"])
        limitations = " ".join(result["limitations"])
        for term in ("dirty", "incomplete test run", "omitted some evidence"):
            self.assertIn(term, limitations)

    def test_a_dirty_tree_without_changed_or_untracked_q_source_keeps_its_commit(self):
        """A resQ release after 2.4.1 says what kind of difference git reported."""
        def binding(**vcs):
            self.report["run"]["vcs"] = dict(sha=self.sha, branch="main", status="ok", **vcs)
            result = self.read()
            return result["revision_binding"], " ".join(result["limitations"])
        # A report directory an earlier job step left in the checkout.
        kind, notes = binding(dirty=True, trackedDirty=False, untrackedSources=0)
        self.assertEqual(kind, "resq-commit")
        self.assertIn("untracked files in the checkout, none of them q source", notes)
        self.assertNotIn("dirty working tree", notes)
        self.assertEqual(self.read()["tests"][0]["functions"], [".desk.reprice"])
        kind, notes = binding(dirty=True, trackedDirty=True, untrackedSources=0)
        self.assertEqual(kind, "dirty")
        self.assertIn("A tracked file differed from the commit", notes)
        kind, notes = binding(dirty=True, trackedDirty=False, untrackedSources=2)
        self.assertEqual(kind, "dirty")
        self.assertIn("2 q file(s) in the checkout were untracked", notes)
        # Without the count git could not list the untracked files; an older resQ records neither field.
        for vcs in (dict(trackedDirty=False), {}):
            kind, notes = binding(dirty=True, **vcs)
            self.assertEqual(kind, "dirty", vcs)
            self.assertIn(".gitignore", notes)
        self.assertEqual(binding(dirty=False, trackedDirty=False, untrackedSources=0)[0], "resq-commit")
        for vcs in (dict(trackedDirty="no", untrackedSources=0), dict(trackedDirty=False, untrackedSources=-1),
                    dict(trackedDirty=False, untrackedSources=True), dict(trackedDirty=0, untrackedSources=0)):
            self.report["run"]["vcs"] = dict(sha=self.sha, branch="main", status="ok", dirty=True, **vcs)
            with self.assertRaisesRegex(ValueError, "run.vcs"):
                self.read()
        # The manifest carries the dirty flag too; the run's detail explains both.
        self.report["run"]["vcs"] = dict(sha=self.sha, branch="main", status="ok", dirty=True,
                                         trackedDirty=False, untrackedSources=0)
        self.report["manifest"] = {"revision": dict(sha=self.sha, branch="main", dirty=True, status="ok")}
        self.assertEqual(self.read()["revision_binding"], "resq-commit")

    def test_aggregates_never_create_per_test_hits(self):
        del self.coverage["contextMeasurement"]
        result = self.read()
        self.assertEqual(result["tests"][0]["functions"], [])
        self.assertTrue(any("No per-test" in v for v in result["limitations"]))

    def test_case_coverage_uses_execution_id_and_retains_files(self):
        second = dict(self.test, caseId="case_other")
        self.report["tests"].append(second)
        self.test["caseId"] = "case_first"
        self.context["contextId"] = "case_first"
        for metric in self.context["metrics"]:
            metric["contextId"] = "case_first"
        metric = next(m for m in self.context["metrics"] if m["kind"] == "function")
        self.context["metrics"].append(dict(metric, file="src/replica.q"))
        rows = {test["id"]: test for test in self.read()["tests"]}
        self.assertEqual(rows["case_first"]["locations"][".desk.reprice"], ["src/pricing.q", "src/replica.q"])
        self.assertEqual(rows["case_other"]["functions"], [])

    def test_ambiguous_case_attempt_is_withheld(self):
        self.context["kind"] = "attempt"
        self.context["contextId"] = "attempt_shared_parent"
        self.report["tests"] = [dict(self.test, caseId="case_a"), dict(self.test, caseId="case_b")]
        result = self.read()
        self.assertTrue(all(not t["functions"] for t in result["tests"]))
        self.assertTrue(any("shared a parent" in v for v in result["limitations"]))

    def test_lost_or_unattributed_metrics(self):
        measurement = self.coverage["contextMeasurement"]
        measurement["summary"].update(truncated=True, unattributedHits=10, overflowActivations=2)
        measurement["contexts"] = [{"contextId": "overflow", "kind": "overflow", "metrics": self.context["metrics"]}]
        result = self.read()
        self.assertEqual(result["tests"][0]["functions"], [])
        observed = " ".join(result["limitations"])
        for word in ("truncated", "outside", "no attributable"):
            self.assertIn(word, observed)

    def test_malformed_context_link_and_revision_type(self):
        self.context["metrics"][0]["contextId"] = "other"
        with self.assertRaisesRegex(ValueError, "different context"):
            self.read()
        self.report["run"]["vcs"]["sha"] = None
        with self.assertRaisesRegex(ValueError, "sha must be text"):
            self.read(with_coverage=False)

    def test_no_absolute_paths_and_no_zero_hits(self):
        metric = next(m for m in self.context["metrics"] if m["kind"] == "function")
        self.context["metrics"].append(dict(metric, file="/dependent/secret.q"))
        metric["hits"] = 0
        result = self.read()
        self.assertEqual(result["tests"][0]["functions"], [])
        self.assertNotIn("secret.q", json.dumps(result))

    def test_reject_unknown_versions_and_duplicate_tests(self):
        self.report["tests"].append(self.test)
        with self.assertRaisesRegex(ValueError, "duplicate execution"):
            self.read()
        self.report["tests"].pop()
        self.coverage["schemaVersion"] = 3
        with self.assertRaisesRegex(ValueError, "schemaVersion 2"):
            self.read()

    def test_structured_failure_error_and_skip_details(self):
        # Empty resQ full/results defaults are omitted so passing tests stay compact.
        self.test.update(failureDetails=[], errorDetail={}, skipReason="")
        clean = self.read(with_coverage=False)["tests"][0]
        for key in ("failure_details", "error_detail", "skip_reason"):
            self.assertNotIn(key, clean)

        failed = dict(self.test, testId="test_fail", status="fail", failureDetails=[{
            "assertion": "musteq",
            "ordinal": 2,
            "summary": "expected 10, got 20",
            "expected": "10",
            "actual": "20",
            "expectedType": "-7h",
            "actualType": "-7h",
            "diff": "- 10\n+ 20",
        }], errorDetail={}, skipReason="")
        errored = dict(self.test, testId="test_err", status="error", failureDetails=[], skipReason="", errorDetail={
            "signal": "type",
            "phase": "test",
            "file": "tests/test_pricing.q",
            "suite": "Repricing",
            "test": "preserve the row count",
            "omittedRunnerFrames": 2,
            "omittedMiddleFrames": 0,
            "frames": [
                {"index": 0, "file": "src/pricing.q", "line": 4, "function": ".desk.reprice",
                 "code": '.tst.covS[`s;`"/secret/host/src/pricing.q";4];1+`a',
                 "raw": "  [0] /secret/host/src/pricing.q:4:.desk.reprice:\n  1+`a"},
                {"index": 1, "file": "/dependent/secret.q", "line": 0, "function": ".ext.helper",
                 "code": "x+y", "raw": "  [1] /dependent/secret.q:0:.ext.helper:\n  x+y"},
                {"index": None, "file": "../outside.q", "line": None, "function": "",
                 "code": "inline", "raw": "  ../outside.q"},
            ],
        })
        self.report["run"]["cwd"] = "/secret/host"
        skipped = dict(self.test, testId="test_skip", status="skip",
                       failureDetails=[], errorDetail={}, skipReason="requires licensed feed")
        self.report["tests"] = [failed, errored, skipped]
        result = self.read(with_coverage=False)
        serialized = json.dumps(result)
        for leak in ("/secret/host", "/dependent/secret.q", "secret.q", "outside.q"):
            self.assertNotIn(leak, serialized)
        rows = {row["id"]: row for row in result["tests"]}
        self.assertEqual(rows["test_fail"]["failure_details"][0], {
            "assertion": "musteq",
            "ordinal": 2,
            "summary": "expected 10, got 20",
            "expected": "10",
            "actual": "20",
            "expected_type": "-7h",
            "actual_type": "-7h",
            "diff": "- 10\n+ 20",
        })
        err = rows["test_err"]["error_detail"]
        self.assertEqual(err["signal"], "type")
        self.assertEqual(err["phase"], "test")
        self.assertEqual(err["file"], "tests/test_pricing.q")
        self.assertEqual(err["omitted_runner_frames"], 2)
        self.assertEqual(err["frames"][0], {"index": 0, "file": "src/pricing.q", "line": 4,
                                            "function": ".desk.reprice",
                                            "code": '.tst.covS[`s;`"src/pricing.q";4];1+`a'})
        self.assertNotIn("file", err["frames"][1])
        self.assertNotIn("line", err["frames"][1])
        self.assertEqual(err["frames"][1]["function"], ".ext.helper")
        self.assertNotIn("file", err["frames"][2])
        self.assertEqual(rows["test_skip"]["skip_reason"], "requires licensed feed")

        # Subdirectory rebasing rewrites error_detail file and frame paths too.
        rebased = self.read(with_coverage=False, tracked={"qapp/tests/test_pricing.q", "qapp/src/pricing.q"})
        rebased_err = {row["id"]: row for row in rebased["tests"]}["test_err"]["error_detail"]
        self.assertEqual(rebased_err["file"], "qapp/tests/test_pricing.q")
        self.assertEqual(rebased_err["frames"][0]["file"], "qapp/src/pricing.q")

    def test_reject_malformed_failure_error_and_skip_details(self):
        bad_payloads = [
            ({"failureDetails": "not-a-list"}, "failureDetails"),
            ({"failureDetails": [{"assertion": "", "ordinal": 1, "summary": "x"}]}, "assertion"),
            ({"failureDetails": [{"assertion": "musteq", "ordinal": 0, "summary": "x"}]}, "ordinal"),
            ({"failureDetails": [{"assertion": "musteq", "ordinal": True, "summary": "x"}]}, "ordinal"),
            ({"failureDetails": [{"assertion": "musteq", "ordinal": 1, "summary": "x", "diff": 12}]}, "diff"),
            ({"errorDetail": "boom"}, "errorDetail"),
            ({"errorDetail": {"signal": "type", "phase": "test", "file": "", "suite": "s", "test": "t",
                              "frames": [], "omittedRunnerFrames": -1, "omittedMiddleFrames": 0}},
             "omittedRunnerFrames"),
            ({"errorDetail": {"signal": "type", "phase": "test", "file": "", "suite": "s", "test": "t",
                              "frames": [], "omittedRunnerFrames": True, "omittedMiddleFrames": 0}},
             "omittedRunnerFrames"),
            ({"errorDetail": {"signal": "type", "phase": "test", "file": "", "suite": "s", "test": "t",
                              "frames": [{"index": 0, "file": "", "line": True, "function": "", "code": "", "raw": ""}],
                              "omittedRunnerFrames": 0, "omittedMiddleFrames": 0}},
             "frames.line"),
            ({"skipReason": 42}, "skipReason"),
        ]
        for patch, pattern in bad_payloads:
            with self.subTest(patch=patch):
                saved = dict(self.test)
                self.test.update(patch)
                try:
                    with self.assertRaisesRegex(ValueError, pattern):
                        self.read(with_coverage=False)
                finally:
                    self.test.clear()
                    self.test.update(saved)

    def test_bounds_failure_details_and_error_frames(self):
        self.test["failureDetails"] = [
            {"assertion": "musteq", "ordinal": i + 1, "summary": f"fail {i}"}
            for i in range(40)
        ]
        self.test["errorDetail"] = {
            "signal": "stack",
            "phase": "test",
            "file": "tests/test_pricing.q",
            "suite": "Repricing",
            "test": "deep",
            "omittedRunnerFrames": 0,
            "omittedMiddleFrames": 0,
            "frames": [
                {"index": i, "file": "src/pricing.q", "line": i + 1, "function": f".f{i}", "code": "x", "raw": "x"}
                for i in range(50)
            ],
        }
        result = self.read(with_coverage=False)
        row = result["tests"][0]
        self.assertEqual(len(row["failure_details"]), 32)
        self.assertTrue(any("first 32" in item for item in result["limitations"]))
        self.assertEqual(len(row["error_detail"]["frames"]), 40)
        self.assertEqual(row["error_detail"]["frames_omitted"], 10)


if __name__ == "__main__":
    unittest.main()
