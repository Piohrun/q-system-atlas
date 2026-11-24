"""Distinguish conditional source bodies, confirmed startup bindings and qSQL operator candidates."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.evidence import hit_match
from atlas.explore import build_explorer
from atlas.history import function_sites
from atlas.render import render_html, render_text
from atlas.review import compare
from atlas.workspace import grammar, snapshots


class GuardedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tools = grammar()
        cls.lib = tools.__enter__()
        cls.addClassCleanup(tools.__exit__, None, None, None)

    def test_guarded_bodies_keep_outer_and_inner_source_spans(self):
        path = Path(__file__).parent / "fixtures" / "qsql_scope.q"
        report = analyze_file(path.read_bytes(), self.lib)
        names = {d["name"] for d in report["definitions"]}
        rows = {r["name"]: r for stmt in report["top_level"] for r in stmt.get("guarded", [])}
        self.assertNotIn(".qscope.enabled", names)
        self.assertNotIn(".qscope.deactivated", names)
        src = path.read_bytes().splitlines()
        enable = rows[".qscope.enabled"]
        self.assertEqual(len(enable["guards"]), 2)
        for guard in enable["guards"]:
            self.assertEqual(src[guard["line"]-1][guard["column"]-1:guard["end_column"]-1], b"1b")
        self.assertEqual(rows[".qscope.deactivated"]["guards"][0]["expression"], "0b")
        fact, = enable["facts"]
        self.assertEqual((fact["kind"], fact["target"]), ("unresolved-value", "v"))

    def test_template_candidates_respect_local_shadowing_and_projection_holes(self):
        source = """\\d .desk
calc:{[v;d]v*d};
ok:{[tab] select from (select v from tab) where calc[v;2]>1};
local:{[calc;tab] select from tab where calc[v;2]>1};
partial:{[tab] select p:calc[v;] from tab};
qualified:{[tab] select r:.desk.calc[v;2] from tab};
data:{[tab] select r:missing[v] from tab};
"""
        result = analyze_file(source.encode(), self.lib)
        self.assertFalse(result["withheld"])
        by_name = {d["name"]: d for d in result["definitions"]}
        def matched(name, target):
            return [f for f in by_name[".desk."+name]["facts"] if f["target"] == target and
                    f["kind"] in {"application-candidate", "unresolved-apply-or-index",
                                  "projection-candidate", "unresolved-qsql-operator"}]
        self.assertEqual(matched("ok", ".desk.calc")[0]["resolution"], "qsql-column-or-binding")
        self.assertEqual(matched("local", "calc")[0]["kind"], "unresolved-apply-or-index")
        self.assertFalse(matched("local", ".desk.calc"))
        self.assertEqual(matched("partial", ".desk.calc")[0]["kind"], "projection-candidate")
        self.assertNotIn("resolution", matched("qualified", ".desk.calc")[0])
        self.assertEqual(matched("data", "missing")[0]["kind"], "unresolved-qsql-operator")

    def test_changed_guard_reaches_revision_review_and_false_test_attribution_is_refused(self):
        base = "worker:{[x]x+1};\nonly:{[s]2*s};\n"
        head = "worker:{[x]x+1};\nif[enabled;worker:{[x]x-2};only:{[s]value each s}];\n"
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=fixture@invalid",
                                "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgSign=false", *args], check=True, capture_output=True)
            git("init", "-q", "--template=")
            for title, code in (("base", base), ("head", head), ("reguarded", head.replace("enabled", "ready"))):
                (repo / "engine.q").write_text(code)
                git("add", "engine.q")
                git("commit", "-qm", title)
            a, b, c = snapshots(repo, ("HEAD~2", "HEAD~1", "HEAD"))
        self.assertNotIn(("engine.q", "only"), b.definitions)
        self.assertFalse(hit_match("resq-commit", b.definitions["engine.q", "worker"], ["engine.q"]))
        public = build_explorer(b)
        only, = [r for r in public["guarded_bindings"] if r["name"] == "only"]
        self.assertEqual(only["facts"][0]["kind"], "unresolved-value")
        r = compare(a, b, {"base": None, "head": None}, ({}, {}))
        change, = [d for d in r["changes"] if d["name"] == "only"]
        self.assertEqual(change["status"], "uncertain")
        self.assertTrue(any(f["name"] == "only" and f.get("guards") for f in r["unresolved_sites"]))
        for rendered in (render_text(r), render_html(r)):
            self.assertIn("Conditional startup assignments", rendered)
            self.assertIn("may be assigned when enabled", rendered)
        reguarded = compare(b, c, {"base": None, "head": None}, ({}, {}))
        self.assertEqual({d["name"] for d in reguarded["guarded_changes"]}, {"only","worker"})
        old, = function_sites(b, "only", None)
        new, = function_sites(c, "only", None)
        self.assertNotEqual(old["context"], new["context"])
        self.assertEqual(new["guards"][0]["expression"], "ready")
