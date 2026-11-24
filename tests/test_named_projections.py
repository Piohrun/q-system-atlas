"""Named targets are captured at startup. Iterated evaluation is conditional on application."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.history import function_sites
from atlas.render import render_html, render_text
from atlas.review import compare
from atlas.workspace import grammar, snapshots


class NamedProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parser = grammar()
        cls.lib = parser.__enter__()
        cls.addClassCleanup(parser.__exit__, None, None, None)

    def parse(self, code):
        report = analyze_file(code.encode(), self.lib)
        self.assertFalse(report["withheld"], report["diagnostics"])
        return {d["name"]: d for d in report["definitions"]}

    def test_captured_values_precede_rebindings_in_the_native_fixture(self):
        src = Path(__file__).parent / "fixtures" / "named_projection.q"
        defs = self.parse(src.read_text())
        before, after = (defs[".nproj." + name]["projection"] for name in ("older", "newer"))
        self.assertEqual((before["target_line"], after["target_line"]), (3, 5))
        self.assertEqual(before["bound"], {"a": "10"})
        self.assertEqual(before["remaining"], ["b"])
        self.assertNotEqual(before["target_syntax_sha256"], after["target_syntax_sha256"])
        self.assertEqual(defs[".nproj.older"]["facts"], [])
        self.assertEqual(defs[".nproj.older"]["lineage"], [])
        self.assertEqual([(f["kind"], f["target"]) for f in defs[".nproj.send"]["facts"]],
                         [("unresolved-value", "strings")])
        self.assertEqual(defs[".nproj.localword"]["facts"][0]["target"], ".nproj.value")

    def test_unproved_sources_stay_runtime_bindings(self):
        src = """before:pair[1;];
pair:{[a;b] a+b};
full:pair[1;2];
pair:{[a;b] a+b};
changed:pair[change[];];
pair:{[a;b] a+b};
change[];
after:pair[1;];
pair:{[a;b] a+b};
pair:1 2;
index:pair[1;];
"""
        self.assertEqual(set(self.parse(src)), {"pair"})
        defs = self.parse("f:{[a;b;c]a+b+c};s:f[;3;];runner:{[]s[1;2]}")
        self.assertEqual(defs["s"]["projection"]["remaining"], ["a", "c"])
        self.assertEqual(defs["runner"]["facts"][0]["kind"], "call-candidate")

    def test_iterated_builtins_preserve_operand_scope_and_deferred_execution(self):
        code = """f:{[xs]each[value;xs]};
g:{[xs]get'[xs]};
h:{[trees]eval each trees};
i:{[xs]system each xs};
deferred:{[]each[value;]};
handler:{[h;xs]h each xs};
"""
        defs = self.parse(code)
        for name, primitive, arg in (("f", "value", "xs"), ("g", "get", "xs"),
                                     ("h", "eval", "trees"), ("i", "system", "xs")):
            with self.subTest(name=name):
                fact, = defs[name]["facts"]
                self.assertEqual((fact["kind"], fact["target"]), ("unresolved-" + primitive, arg))
                self.assertIn(fact["iterator"], {"each", "'"})
        self.assertFalse(defs["deferred"]["facts"])
        self.assertEqual(defs["handler"]["facts"][0]["kind"], "unresolved-apply-or-index")

    def test_target_change_reaches_review_and_history_without_a_fictitious_body(self):
        code = ".s.f:{[a;b]a+b};\n.s.add:.s.f[1;];\n.s.use:{[x] .s.add[x]};\n"
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=fixture@invalid",
                                "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null", *args],
                               check=True, capture_output=True)
            git("init", "-q", "--template=")
            for label, body in (("base", code), ("new-target", code.replace("a+b", "a-b")),
                                ("relocated", "/ shifted line\n" + code.replace("a+b", "a-b"))):
                (repo / "source.q").write_text(body)
                git("add", "source.q")
                git("commit", "-qm", label)
            base, change, shifted = snapshots(repo, ("HEAD~2", "HEAD~1", "HEAD"))
        r = compare(base, change, {"base": None, "head": None}, ({}, {}))
        item, = [c for c in r["changes"] if c["name"] == ".s.add"]
        self.assertEqual(item["base"]["digest"], item["head"]["digest"])
        self.assertIn("captures a different source implementation", item["basis"])
        self.assertEqual([c["name"] for c in item["callers"]], [".s.use"])
        for doc in (render_text(r), render_html(r)):
            self.assertIn("Captures .s.f from source.q:1:1", doc)
        def captured(snap):
            return function_sites(snap, ".s.add", None)[0]["context"]["captured_projection"]
        self.assertNotEqual(captured(base), captured(change))
        self.assertEqual(captured(change), captured(shifted))
        relocated = compare(change, shifted, {"base": None, "head": None}, ({}, {}))
        self.assertFalse([c for c in relocated["changes"] if c["name"] == ".s.add"])
