"""Unresolved static applications depend on the entire Git tree and its process map."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from unittest import TestCase
from unittest.mock import patch

from atlas.explore import build_explorer
from atlas.review import callers_by_definition, unresolved_sites, compare
from atlas.workspace import snapshots


def git(path, *args):
    return subprocess.check_output(["git", "-C", str(path), "-c", "user.name=Atlas",
                                    "-c", "user.email=atlas@example.invalid", *args]).decode().strip()


def unresolved(snap):
    return {f["name"]: (f["kind"], f["target"]) for f in unresolved_sites(snap, "head")}


class ResolutionTests(TestCase):
    def test_source_file_reused_when_only_definitions_or_process_manifest_change(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            repo, cache = tmp / "repo", tmp / "snapshot.db"
            repo.mkdir()
            git(repo, "init", "-q")
            (repo / "gateway.q").write_text(
                ".desk.calculate:{[] .rates.external[2]}\n"
                ".desk.roundtrip:{[x] .j.j[x]}\n"
                ".desk.oddName:{[x] .joke.j[x]}\n"
            )
            manifest = repo / ".qatlas.json"

            def commit(processes):
                manifest.write_text(json.dumps({"schema_version": 1, "processes": processes}))
                git(repo, "add", ".")
                git(repo, "commit", "-qm", "scope")
                return git(repo, "rev-parse", "HEAD")

            gateway = {"Gateway": ["gateway.q"]}
            missing_rev = commit(gateway)
            (repo / "rates.q").write_text(".rates.external:{[x] x*2}\n")
            disjoint_rev = commit({**gateway, "RDB": ["rates.q"]})
            eligible_rev = commit({"Gateway": ["*.q"], "RDB": ["rates.q"]})
            unlabelled_rev = commit(gateway)

            refs = [missing_rev, disjoint_rev, eligible_rev, unlabelled_rev]
            missing, disjoint, eligible, unlabelled = snapshots(repo, refs, cache)
            expected = [unresolved(s) for s in (missing, disjoint, eligible, unlabelled)]
            self.assertEqual(expected[0][".desk.calculate"], ("unresolved-application", ".rates.external"))
            self.assertEqual(expected[1][".desk.calculate"], ("unresolved-application-other-process", ".rates.external"))
            for result in expected[2:]:
                self.assertNotIn(".desk.calculate", result)
            for result in expected:
                self.assertEqual(result[".desk.roundtrip"], ("unresolved-system-namespace-application", ".j.j"))
                self.assertEqual(result[".desk.oddName"], ("unresolved-application", ".joke.j"))

            gap, = [s for s in unresolved_sites(disjoint, "head") if s["name"] == ".desk.calculate"]
            self.assertEqual((gap["path"], gap["line"], gap["column"]), ("gateway.q", 1, 21))
            self.assertEqual(gap["other_definitions"], [{"path": "rates.q", "processes": ["RDB"]}])
            ui_function, = [f for f in build_explorer(disjoint)["functions"] if f["name"] == ".desk.calculate"]
            gap_label, = [f["label"] for f in ui_function["facts"] if f["kind"] == gap["kind"]]
            self.assertIn("rates.q (RDB)", gap_label)
            self.assertFalse(callers_by_definition(disjoint, "head").get(("rates.q", ".rates.external")))
            for snap in eligible, unlabelled:
                callers = callers_by_definition(snap, "head")[("rates.q", ".rates.external")]
                self.assertEqual([s["name"] for s in callers], [".desk.calculate"])

            review = compare(eligible, missing, {"base": None, "head": None}, ({}, {}))
            self.assertIn(".rates.external", [f["target"] for f in review["unresolved_sites"]])
            self.assertNotIn(".desk.calculate", [d["name"] for d in review["changes"]])
            project = build_explorer(missing)
            caller, = [d for d in project["functions"] if d["name"] == ".desk.calculate"]
            self.assertIn("unresolved-application", [f["kind"] for f in caller["facts"]])

            # A shared parsed object is reused across these revisions, and again
            # from SQLite in the opposite order. Each pass must resolve afresh.
            with patch("atlas.index.analyze_batch", side_effect=AssertionError("unexpected cold parse")):
                warm = snapshots(repo, reversed(refs), cache)
            self.assertEqual([unresolved(s) for s in warm], list(reversed(expected)))
            with closing(sqlite3.connect(cache)) as conn:
                rows = conn.execute("SELECT result FROM qatlas_parse")
                self.assertTrue(all("unresolved-application" not in row[0] for row in rows))
