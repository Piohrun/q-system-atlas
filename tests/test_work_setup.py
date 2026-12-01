"""Setting Atlas up on an unfamiliar checkout: preflight, input shortcuts and failures that say what to fix."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from atlas import analyze
from atlas.cli import main
from atlas.demo import create_demo, fixture_git
from atlas.workspace import grammar, snapshots

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = ROOT / "examples/system/evidence"


def run(*argv):
    """Run the CLI in process. Return its status, standard output and one-line error."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        status = main([str(arg) for arg in argv])
    return status, out.getvalue(), err.getvalue().strip()


class ReviewInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root / "checkout"
        cls.base, cls.head = create_demo(cls.repo, system=True)

    def review(self, *argv):
        status, out, err = run("review", "--repo", self.repo, "--format", "json", *argv)
        return status, (json.loads(out) if status == 0 else None), err

    def mutation_report(self, directory, *, sha=None, digest=None):
        source = subprocess.check_output(["git", "-C", self.repo, "show", self.head + ":src/pricing.q"])
        line = 1 + next(i for i, row in enumerate(source.split(b"\n")) if b"update" in row)
        column = 1 + source.split(b"\n")[line - 1].index(b"update")
        document = dict(
            schemaVersion=1, kind="resq-mutation-report", framework="resQ", frameworkVersion="2.4.1",
            vcs=dict(sha=sha or self.head, branch="", dirty=False, status="ok"),
            sources={"src/pricing.q": digest or hashlib.sha256(source).hexdigest()}, filesChanged=[],
            mutants=[dict(id=0, file="src/pricing.q", line=line, column=column, function=".desk.reprice",
                          mutator="statement", description="statement removed", status="survived", killedBy="")])
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "mutation-report.json").write_text(json.dumps(document))
        return directory

    def test_results_directory_supplies_the_artifacts_it_holds(self):
        results = self.root / "head-results"
        shutil.copytree(EVIDENCE / "head", results)
        self.mutation_report(results)
        status, review, err = self.review("--base", self.base, "--head-results", results, "--base-results", EVIDENCE / "base")
        self.assertEqual(status, 0, err)
        explicit = self.review("--base", self.base, "--head-report", results / "test-results.json",
                               "--head-coverage", results / "coverage.json",
                               "--head-mutation", results / "mutation-report.json",
                               "--base-report", EVIDENCE / "base/test-results.json",
                               "--base-coverage", EVIDENCE / "base/coverage.json")[1]
        self.assertEqual(review, explicit)
        self.assertEqual(set(review["artifacts"]["head"]), {"resq_report", "resq_coverage", "resq_mutation"})
        survivor, = review["mutation"]["head"]["rows"]
        self.assertIs(survivor["source_verified"], True)
        self.assertEqual(review["mutation"]["head"]["binding"], "resq-commit")

    def test_results_directory_conflicts_and_absences_name_the_fix(self):
        empty = self.root / "empty"
        empty.mkdir()
        alone = self.root / "coverage-alone"
        alone.mkdir()
        shutil.copyfile(EVIDENCE / "head/coverage.json", alone / "coverage.json")
        for arguments, expected in (
                (["--head-results", empty], "holds none of test-results.json"),
                (["--head-results", self.root / "absent"], "does not exist"),
                (["--head-results", alone], "needs the test-results.json from the same resQ run"),
                (["--head-results", EVIDENCE / "head", "--head-report", EVIDENCE / "head/test-results.json"],
                 "--head-results or its own flag once")):
            status, _, err = self.review("--base", self.base, *arguments)
            self.assertEqual(status, 1)
            self.assertIn(expected, err)

    def test_merge_base_selects_what_the_branch_adds(self):
        git = lambda *args: subprocess.check_output(["git", "-C", self.repo, *args], text=True).strip()  # noqa: E731
        git("branch", "-f", "target", self.base)
        git("branch", "-f", "feature", self.head)
        status, review, err = self.review("--merge-base", "target", "--head", "feature")
        self.assertEqual(status, 0, err)
        self.assertEqual([review["base"], review["head"]], [self.base, self.head])
        self.assertEqual(review, self.review("--base", self.base, "--head", self.head)[1])
        for arguments, expected in ((["--merge-base", "target", "--base", self.base], "--base or the target branch"),
                                    ([], "Supply --base REV, or --merge-base BRANCH"),
                                    (["--merge-base", "no-such-branch"], "Cannot resolve 'no-such-branch'")):
            status, _, err = self.review(*arguments)
            self.assertEqual(status, 1)
            self.assertIn(expected, err)

    def test_unrelated_histories_have_no_merge_base(self):
        other = self.root / "other"
        git = fixture_git(other)
        (other / "a.q").write_text("f:{x}\n")
        git("add", ".")
        git("commit", "-qm", "unrelated")
        subprocess.run(["git", "-C", self.repo, "fetch", "-q", other, "HEAD:refs/heads/unrelated"], check=True)
        status, _, err = self.review("--merge-base", "unrelated")
        self.assertEqual(status, 1)
        self.assertIn("have no common ancestor", err)

    def test_rejected_evidence_names_the_side_file_and_commits(self):
        report = EVIDENCE / "head/test-results.json"
        status, _, err = self.review("--base", self.head, "--head", self.base, "--head-report", report)
        self.assertEqual(status, 1)
        for expected in ("head resQ report", str(report), "differs from the requested Git revision",
                         f"The report records {self.head}", f"this side of the review is {self.base}"):
            self.assertIn(expected, err)
        damaged = self.root / "damaged.json"
        damaged.write_text("<html>Session expired</html>")
        for flag, label in (("--head-report", "head resQ report"), ("--base-state", "base state capture"),
                            ("--head-mutation", "head resQ mutation report"), ("--base-trace", "base runtime trace")):
            status, _, err = self.review("--base", self.base, flag, damaged)
            self.assertEqual(status, 1)
            self.assertIn(label, err)
            self.assertIn(str(damaged), err)
            self.assertIn("is not valid JSON", err)
        status, _, err = self.review("--base", self.base, "--head-report", self.root / "missing.json")
        self.assertEqual(status, 1)
        self.assertIn("head resQ report: no such file", err)
        self.assertIn("missing.json", err)
        binary = self.root / "binary.json"
        binary.write_bytes(b"\xff\xfe{}")
        status, _, err = self.review("--base", self.base, "--head-report", binary)
        self.assertIn("is not UTF-8 text", err)

    def test_mutation_report_for_another_commit_is_the_wrong_artifact(self):
        results = self.mutation_report(self.root / "wrong-commit", sha=self.base)
        status, _, err = self.review("--base", self.base, "--head-mutation", results / "mutation-report.json")
        self.assertEqual(status, 1)
        self.assertIn(f"records commit {self.base}", err)
        self.assertIn(f"This side of the review is {self.head}", err)

    def test_dirty_run_explains_untracked_report_directories(self):
        report = json.loads((EVIDENCE / "head/test-results.json").read_bytes())
        report["run"]["vcs"]["dirty"] = True
        dirty = self.root / "dirty.json"
        dirty.write_text(json.dumps(report))
        status, review, err = self.review("--base", self.base, "--head-report", dirty)
        self.assertEqual(status, 0, err)
        run_record = review["evidence"]["head"]
        self.assertEqual(run_record["revision_binding"], "dirty")
        self.assertTrue(any("untracked files" in item and ".gitignore" in item for item in run_record["limitations"]))

    def test_git_failures_say_which_ref_and_why(self):
        status, _, err = self.review("--base", "no-such-ref")
        self.assertEqual(status, 1)
        self.assertIn("Cannot resolve 'no-such-ref' to a commit", err)
        shallow = self.root / "shallow"
        subprocess.run(["git", "clone", "-q", "--depth", "1", self.repo.as_uri(), shallow], check=True)
        status, _, err = run("review", "--repo", shallow, "--base", "HEAD~1", "--format", "json")
        self.assertEqual(status, 1)
        self.assertIn("shallow clone", err)
        plain = self.root / "plain"
        plain.mkdir()
        with patch.dict(os.environ, {"GIT_CEILING_DIRECTORIES": str(self.root)}):
            status, _, err = run("review", "--repo", plain, "--base", "HEAD~1", "--format", "json")
        self.assertEqual(status, 1)
        self.assertIn("is not inside a Git repository", err)


class SubdirectoryRunTests(unittest.TestCase):
    """A q project kept in a subdirectory: resQ writes paths relative to the directory it ran in."""

    def test_directory_is_found_from_the_reported_paths(self):
        from atlas.evidence import working_directory
        tracked = {"kdb/src/pricing.q", "kdb/src/close.q", "kdb/tests/test_pricing.q", "tools/build.q"}
        reported = {"src/pricing.q", "tests/test_pricing.q"}
        prefix, note = working_directory(reported, tracked)
        self.assertEqual(prefix, "kdb")
        self.assertIn("relative to kdb/", note)
        self.assertEqual(working_directory({"kdb/src/pricing.q", "kdb/tests/test_pricing.q"}, tracked), ("", None))
        self.assertEqual(working_directory(set(), tracked), ("", None))
        self.assertEqual(working_directory({"README.md"}, tracked), ("", None))
        # A generated, ignored q file leaves the directory identifiable. One coincidental name does not.
        self.assertEqual(working_directory(reported | {"gen/schema.q"}, tracked)[0], "kdb")
        prefix, note = working_directory({"src/pricing.q", "a.q", "b.q", "c.q"}, tracked)
        self.assertIsNone(prefix)
        self.assertIn("None of the 4 q files this run reports is tracked", note)
        self.assertEqual(working_directory({"kdb/src/pricing.q", "a.q", "b.q"}, tracked), ("", None))
        nested = {"services/kdb/src/pricing.q", "services/kdb/tests/test_pricing.q"}
        self.assertEqual(working_directory(reported, nested)[0], "services/kdb")

    def test_two_matching_projects_need_the_recorded_working_directory(self):
        from atlas.evidence import working_directory
        tracked = {"desk/src/pricing.q", "desk/tests/test_pricing.q", "risk/src/pricing.q", "risk/tests/test_pricing.q"}
        reported = {"src/pricing.q", "tests/test_pricing.q"}
        prefix, note = working_directory(reported, tracked)
        self.assertIsNone(prefix)
        self.assertIn("several directories of the repository (desk, risk)", note)
        self.assertEqual(working_directory(reported, tracked, "/ci/workspace/app/risk")[0], "risk")
        # resQ can start below its project directory, which a resq.json further up names.
        self.assertEqual(working_directory(reported, tracked, "/ci/workspace/app/risk/tests")[0], "risk")
        self.assertIsNone(working_directory(reported, tracked, "/ci/workspace/elsewhere")[0])
        self.assertIsNone(working_directory(reported, tracked, "relative/risk")[0])

    def test_a_recorded_path_base_needs_no_inference(self):
        from atlas.evidence import working_directory
        tracked = {"desk/src/pricing.q", "desk/tests/test_pricing.q", "risk/src/pricing.q", "risk/tests/test_pricing.q"}
        reported = {"src/pricing.q", "tests/test_pricing.q"}
        # Two subprojects share the layout. The report says which one it ran in.
        self.assertEqual(working_directory(reported, tracked, declared="risk"), ("risk", None))
        self.assertEqual(working_directory({"risk/src/pricing.q"}, tracked, declared=""), ("", None))
        self.assertEqual(working_directory(set(), tracked, declared="risk"), ("risk", None))
        prefix, note = working_directory(reported, tracked, declared="elsewhere")
        self.assertIsNone(prefix)
        self.assertIn("under the directory it records, for example elsewhere/src/pricing.q", note)
        prefix, note = working_directory(reported, tracked, declared="")
        self.assertIsNone(prefix)
        for invalid in ("/abs", "../up", "a/../b", 3, "risk\x00"):
            with self.assertRaisesRegex(ValueError, "pathBase"):
                working_directory(reported, tracked, declared=invalid)

    def project(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        source = root / "source"
        base, head = create_demo(source, system=True)
        repo = root / "monorepo"
        git = fixture_git(repo)
        (repo / "web").mkdir()
        (repo / "web/app.js").write_text("export {};\n")
        commits = []
        for revision in (base, head):
            shutil.rmtree(repo / "kdb", ignore_errors=True)
            subprocess.run(["git", "-C", source, "checkout", "-q", "--detach", revision], check=True)
            shutil.copytree(source, repo / "kdb", ignore=shutil.ignore_patterns(".git"))
            git("add", "-A")
            git("commit", "-qm", "kdb project")
            commits.append(git("rev-parse", "HEAD"))
        return root, repo, commits

    def test_hits_declarations_and_survivors_bind_under_the_project_directory(self):
        root, repo, (base, head) = self.project()
        report = json.loads((EVIDENCE / "head/test-results.json").read_bytes())
        report["run"]["vcs"]["sha"] = head
        (root / "run").mkdir()
        (root / "run/test-results.json").write_text(json.dumps(report))
        shutil.copyfile(EVIDENCE / "head/coverage.json", root / "run/coverage.json")
        source = (repo / "kdb/src/pricing.q").read_bytes()
        row = 1 + next(i for i, text in enumerate(source.split(b"\n")) if b"update" in text)
        mutation = dict(schemaVersion=1, kind="resq-mutation-report", framework="resQ",
                        vcs=dict(sha=head, branch="", dirty=False, status="ok"),
                        sources={"src/pricing.q": hashlib.sha256(source).hexdigest()}, filesChanged=[],
                        testFiles=[dict(file="tests/test_pricing.q", usable=True, reason="")],
                        mutants=[dict(id=0, file="src/pricing.q", function=".desk.reprice", line=row,
                                      column=1 + source.split(b"\n")[row - 1].index(b"update"), mutator="statement",
                                      description="statement removed", status="survived", killedBy="")])
        (root / "run/mutation-report.json").write_text(json.dumps(mutation))
        status, out, err = run("review", "--repo", repo, "--base", base, "--head", head, "--head-results", root / "run",
                               "--format", "json")
        self.assertEqual(status, 0, err)
        review = json.loads(out)
        evidence = review["evidence"]["head"]
        self.assertEqual(evidence["working_directory"], "kdb")
        self.assertTrue(any("relative to kdb/" in item for item in evidence["limitations"]))
        test, = evidence["tests"]
        self.assertEqual(test["file"], "kdb/tests/test_pricing.q")
        self.assertEqual(test["locations"], {".desk.reprice": ["kdb/src/pricing.q"]})
        binding, = [row for row in review["test_plan"]["bindings"] if row["name"] == ".desk.reprice"]
        self.assertEqual(binding["head"]["state"], "reported-hit")
        planned, = review["test_plan"]["runs"]["head"]["tests"]
        # The parent test ID was computed from the path resQ reported, relative to kdb/.
        self.assertEqual(planned["case_source"]["state"], "candidate", planned["case_source"])
        self.assertEqual(review["test_suggestions"]["test_files"][0]["path"], "kdb/tests/test_pricing.q")
        mutants = review["mutation"]["head"]
        self.assertEqual(mutants["working_directory"], "kdb")
        survivor, = mutants["rows"]
        self.assertEqual(survivor["path"], "kdb/src/pricing.q")
        self.assertIs(survivor["source_verified"], True)
        self.assertNotIn("source_mismatches", mutants)
        status, out, _ = run("doctor", "--repo", repo, "--ref", head, "--results", root / "run")
        self.assertEqual(status, 0)
        self.assertIn("relative to kdb/", out)
        # A report that records where its paths start is matched there without a note.
        report["run"]["vcs"].update(status="ok", pathBase="kdb")
        (root / "run/test-results.json").write_text(json.dumps(report))
        mutation["vcs"]["pathBase"] = "kdb"
        (root / "run/mutation-report.json").write_text(json.dumps(mutation))
        status, out, err = run("review", "--repo", repo, "--base", base, "--head", head, "--head-results", root / "run",
                               "--format", "json")
        self.assertEqual(status, 0, err)
        stated = json.loads(out)
        self.assertEqual(stated["evidence"]["head"]["working_directory"], "kdb")
        self.assertFalse(any("relative to kdb/" in item for item in stated["evidence"]["head"]["limitations"]))
        self.assertEqual(stated["evidence"]["head"]["tests"], review["evidence"]["head"]["tests"])
        self.assertEqual(stated["mutation"]["head"]["working_directory"], "kdb")
        self.assertNotIn("path_note", stated["mutation"]["head"])
        self.assertIs(stated["mutation"]["head"]["rows"][0]["source_verified"], True)
        # A base the tracked files do not bear out is reported, and nothing is matched under it.
        report["run"]["vcs"]["pathBase"] = "services"
        (root / "run/test-results.json").write_text(json.dumps(report))
        (root / "run/mutation-report.json").unlink()
        status, out, err = run("review", "--repo", repo, "--base", base, "--head", head, "--head-results", root / "run",
                               "--format", "json")
        self.assertEqual(status, 0, err)
        wrong = json.loads(out)["evidence"]["head"]
        self.assertNotIn("working_directory", wrong)
        self.assertTrue(any("under the directory it records" in item for item in wrong["limitations"]))

    def test_a_report_from_another_tree_says_that_nothing_matched(self):
        root, repo, (base, head) = self.project()
        report = json.loads((EVIDENCE / "head/test-results.json").read_bytes())
        report["run"]["vcs"]["sha"] = head
        report["tests"][0]["file"] = "specs/pricing_spec.q"
        coverage = json.loads((EVIDENCE / "head/coverage.json").read_bytes())
        text = json.dumps(coverage).replace('"src/', '"lib/')
        (root / "r.json").write_text(json.dumps(report))
        (root / "c.json").write_text(text)
        status, out, err = run("review", "--repo", repo, "--base", base, "--head", head, "--head-report", root / "r.json",
                               "--head-coverage", root / "c.json", "--format", "json")
        self.assertEqual(status, 0, err)
        evidence = json.loads(out)["evidence"]["head"]
        self.assertNotIn("working_directory", evidence)
        self.assertTrue(any("is tracked at the reviewed commit" in item for item in evidence["limitations"]))


class DoctorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.repo = cls.root / "checkout"
        cls.base, cls.head = create_demo(cls.repo, system=True)

    def test_toolchain_checkout_and_results_are_reported(self):
        status, out, err = run("doctor", "--repo", self.repo, "--results", EVIDENCE / "head")
        self.assertEqual(status, 0, err)
        rows = {tuple(line.split(None, 1)) for line in out.splitlines()}
        self.assertTrue(all(state in {"ok", "note"} for state, _ in rows), out)
        for expected in ("q parser", "tree-sitter", f"HEAD is {self.head}", ".qatlas.json", "valid at this revision",
                         "found test-results.json, coverage.json", "Commit recorded by resQ matches"):
            self.assertIn(expected, out)

    def test_an_edited_manifest_is_checked_before_it_is_committed(self):
        path = self.repo / ".qatlas.json"
        committed = path.read_bytes()
        self.addCleanup(path.write_bytes, committed)
        document = json.loads(committed)
        document["processes"]["Operations"] = ["ops/*.q"]
        path.write_text(json.dumps(document))
        status, out, err = run("doctor", "--repo", self.repo)
        self.assertEqual(status, 0, err)
        self.assertIn("the working copy differs from this revision and is valid", out)
        document["capabilites"] = document.pop("capabilities")
        path.write_text(json.dumps(document))
        status, out, _ = run("doctor", "--repo", self.repo)
        self.assertEqual(status, 1)
        self.assertIn("FAIL  .qatlas.json", out)
        self.assertIn("working copy: Unknown section in .qatlas.json: 'capabilites'", out)
        self.assertIn("The sections are processes, capabilities", out)
        self.assertIn("valid at this revision", out)

    def test_a_rejected_manifest_names_its_entry_and_revision(self):
        from atlas.repository import AtlasError, manifest
        for document, expected in (
                (dict(schema_version=1, processes={"RDB": "rdb/*.q"}), "Check 'RDB'. A valid entry looks like {\"RDB\": [\"src/*.q\"]}"),
                (dict(schema_version=1, capabilities={"Pricing": []}), "Check 'Pricing'"),
                (dict(schema_version=1, processes=[]), "processes must be an object"),
                (dict(schema_version=1, tour={}), "Unknown section in .qatlas.json: 'tour'")):
            with self.assertRaisesRegex(AtlasError, re.escape(expected)):
                manifest(json.dumps(document).encode())
        broken = self.root / "broken-manifest"
        git = fixture_git(broken)
        (broken / "a.q").write_text("f:{x}\n")
        (broken / ".qatlas.json").write_text('{"schema_version": 1, "processes": {"RDB": "a.q"}}')
        git("add", ".")
        git("commit", "-qm", "rejected manifest")
        revision = git("rev-parse", "HEAD")
        status, _, err = run("explore", "--repo", broken)
        self.assertEqual(status, 1)
        self.assertIn("Check 'RDB'", err)
        self.assertIn(f"(at revision {revision[:12]})", err)

    def test_results_from_another_commit_fail_the_check(self):
        status, out, err = run("doctor", "--repo", self.repo, "--ref", self.base, "--results", EVIDENCE / "head")
        self.assertEqual(status, 1)
        self.assertIn("1 check(s) failed", err)
        self.assertIn("FAIL  resQ results", out)
        self.assertIn("differs from the requested Git revision", out)
        status, _, err = run("doctor", "--results", EVIDENCE / "head")
        self.assertEqual(status, 1)
        self.assertIn("--results needs --repo", err)

    def test_doctor_reports_mutation_score_and_rejects_mismatched_ci_sha(self):
        results = self.root / "mut-results"
        results.mkdir()
        doc = {
            "kind": "resq-mutation-report", "schemaVersion": 1, "framework": "resQ",
            "runId": "run_abc123",
            "vcs": {"sha": self.head, "branch": "main", "dirty": False, "status": "ok"},
            "ci": {"provider": "github-actions", "commitSha": self.head},
            "summary": {"score": 80.0},
            "sources": {}, "filesChanged": [], "mutants": [],
        }
        (results / "mutation-report.json").write_text(json.dumps(doc))
        status, out, err = run("doctor", "--repo", self.repo, "--results", results)
        self.assertEqual(status, 0, err)
        self.assertIn("records this commit with a clean tree · score 80.0% · run run_abc123", out)
        doc["ci"]["commitSha"] = self.base
        (results / "mutation-report.json").write_text(json.dumps(doc))
        status, out, _ = run("doctor", "--repo", self.repo, "--results", results)
        self.assertEqual(status, 1)
        self.assertIn("FAIL  resQ mutation", out)
        self.assertIn("ci.commitSha records commit " + self.base, out)

    def test_unsupported_parser_cli_is_identified_with_its_own_message(self):
        tools = self.root / "old-tools"
        tools.mkdir()
        (tools / "tree-sitter").write_text(
            '#!/bin/sh\nif [ "$1" = "--version" ]; then echo "tree-sitter 0.20.8"; exit 0; fi\n'
            'echo "error: unexpected argument --lib-path" >&2\nexit 2\n')
        (tools / "tree-sitter").chmod(0o755)
        environment = {"PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"}
        with patch.dict(os.environ, environment):
            os.environ.pop("QATLAS_PARSER_DIR", None)
            status, out, _ = run("doctor")
            review_status, _, review_err = run("review", "--repo", self.repo, "--base", self.base, "--format", "json")
        self.assertEqual(status, 1)
        self.assertIn("note  tree-sitter", out)
        self.assertIn("tested with 0.26.11", out)
        self.assertIn("FAIL  q parser", out)
        self.assertIn("unexpected argument --lib-path", out)
        self.assertEqual(review_status, 1)
        self.assertIn("The tree-sitter CLI reported: error: unexpected argument --lib-path", review_err)
        self.assertIn("qatlas doctor", review_err)

    def test_missing_compiler_points_to_a_prepared_parser(self):
        tools = self.root / "analyst-tools"
        tools.mkdir()
        for name in ("git", "tree-sitter"):
            (tools / name).symlink_to(shutil.which(name))
        with patch.dict(os.environ, {"PATH": str(tools)}):
            os.environ.pop("QATLAS_PARSER_DIR", None)
            status, out, _ = run("doctor")
        self.assertEqual(status, 1)
        self.assertIn("no C compiler (cc) and QATLAS_PARSER_DIR is unset", out)
        self.assertIn("prepare-parser", out)


class AnalyzerFaultTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / "repo"
        git = fixture_git(self.repo)
        (self.repo / "good.q").write_text(".app.good:{[x] x+1};\n")
        (self.repo / "odd.q").write_text(".app.odd:{[x] x-1};\n/ UNMODELLED\n")
        (self.repo / "also.q").write_text(".app.also:{[x] .app.good x};\n")
        git("add", ".")
        git("commit", "-qm", "three files")

    def test_one_unmodelled_file_is_withheld_and_the_rest_indexed(self):
        from atlas import dependencies
        original = dependencies.scan_loads

        def scan(source, root):
            if b"UNMODELLED" in source.data:
                raise KeyError("an extractor defect")
            return original(source, root)

        with patch.object(dependencies, "scan_loads", scan):
            snap, = snapshots(self.repo, ["HEAD"])
        self.assertEqual(snap.unavailable, {"odd.q"})
        self.assertEqual({name for _, name in snap.definitions}, {".app.good", ".app.also"})
        note, = [row for row in snap.diagnostics if row["path"] == "odd.q"]
        self.assertIn("Atlas could not analyze this file (KeyError)", note["message"])
        self.assertIn("file definitions withheld", note["message"])
        # A caller's own extractor keeps its exceptions: the resQ declaration scan reports its limits itself.
        def failing(_, root):
            raise KeyError("caller defect")
        with grammar() as library, self.assertRaises(KeyError):
            analyze.analyze_file(b"f:{x}\n", library, extractor=failing)

    def test_a_parser_that_does_not_finish_withholds_the_file_and_stays_out_of_the_cache(self):
        real = subprocess.run
        slow = {"active": True}

        def parse(*args, **kwargs):
            command = args[0] if args else kwargs["args"]
            if slow["active"] and list(command[:2]) == ["tree-sitter", "parse"]:
                self.assertEqual(kwargs.get("timeout"), 2.5)
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return real(*args, **kwargs)

        cache = self.root / "cache.sqlite"
        with patch.dict(os.environ, {"QATLAS_PARSE_TIMEOUT": "2.5"}), patch.object(subprocess, "run", parse):
            snap, = snapshots(self.repo, ["HEAD"], cache)
            self.assertEqual(snap.unavailable, {"good.q", "odd.q", "also.q"})
            self.assertTrue(all("did not finish this file within 2.5 seconds" in row["message"] for row in snap.diagnostics))
            with contextlib.closing(sqlite3.connect(cache)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM qatlas_parse").fetchone()[0], 0)
            slow["active"] = False
            again, = snapshots(self.repo, ["HEAD"], cache)
        self.assertEqual(again.unavailable, set())
        self.assertEqual(len(again.definitions), 3)

    def test_parse_timeout_setting_is_validated(self):
        for value in ("0", "-1", "soon", "nan", "inf"):
            with patch.dict(os.environ, {"QATLAS_PARSE_TIMEOUT": value}), self.assertRaisesRegex(ValueError, "QATLAS_PARSE_TIMEOUT"):
                analyze.parse_timeout()
        with patch.dict(os.environ, {"QATLAS_PARSE_TIMEOUT": " "}):
            self.assertEqual(analyze.parse_timeout(), 300.0)


if __name__ == "__main__":
    unittest.main()
