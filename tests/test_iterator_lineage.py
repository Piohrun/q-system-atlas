"""q iterator scope and projection inputs exercised against the native companion fixture."""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.explore import build_explorer
from atlas.lineage import collect_lineage
from atlas.render import render_html, render_text
from atlas.review import compare, unresolved_sites
from atlas.workspace import grammar, snapshots


FIXTURE = Path(__file__).parent / "fixtures" / "iterator_lineage.q"


class IteratorLineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parser = grammar()
        cls.lib = parser.__enter__()
        cls.addClassCleanup(parser.__exit__, None, None, None)
        cls.code = FIXTURE.read_text()
        cls.defs = cls.parse(cls.code)

    @classmethod
    def parse(cls, src):
        result = analyze_file(src.encode(), cls.lib)
        if result["withheld"]:
            raise AssertionError(result["diagnostics"])
        return {d["name"]: d for d in result["definitions"]}

    def test_queries_in_applied_protected_and_projected_lambdas_belong_to_the_function(self):
        defs = self.parse("""\\d .desk
plain:{[a] update px:2*px from `trade}
guarded:{[a] @[{update px:2*px from `trade};a;{delete from `errs}]}
applied:{[a] r:{update px:2*px from `trade}[a]; r}
juxtaposed:{[a] {select sz from quote} a}
context:{[a;c] {[c;x] select from trade where sym=c}[c] each a}
stored:{[a] h:{select sz from quote}; h a}
partial:{[a] {[x;y] select sz from quote}[a]}
""")
        def rows(name):
            return [(q["operation"], q["inputs"][0]["name"], q["destination"]["kind"], q.get("lambda_scope"),
                     q.get("iterator_path")) for q in defs[".desk." + name]["lineage"]]
        self.assertEqual(rows("plain"), [("update", "trade", "named-table", None, None)])
        self.assertEqual(rows("guarded"), [("update", "trade", "named-table", "protected", None),
                                           ("delete", "errs", "named-table", "error-handler", None)])
        handler = defs[".desk.guarded"]["lineage"][1]
        self.assertTrue(any("error handler" in note for note in handler["unknown"]), handler)
        self.assertEqual(rows("applied"), [("update", "trade", "named-table", "applied", None)])
        # The lambda's result is the value of the expression that applies it.
        self.assertEqual(rows("juxtaposed"), [("select", ".desk.quote", "return", "applied", None)])
        self.assertEqual(rows("context"), [("select", ".desk.trade", "iterator-result", None, ["each"])])
        # A stored lambda and a projection supply no evidence that their queries ran here.
        self.assertEqual(rows("stored"), [])
        self.assertEqual(rows("partial"), [])
        writes = {name: {(f["kind"], f["target"], f.get("lambda_scope")) for f in defs[".desk." + name]["facts"]
                         if f["kind"] == "write-table-by-name"} for name in ("plain", "guarded", "applied")}
        self.assertEqual(writes["plain"], {("write-table-by-name", "trade", None)})
        self.assertEqual(writes["guarded"], {("write-table-by-name", "trade", "protected"),
                                             ("write-table-by-name", "errs", "error-handler")})
        self.assertEqual(writes["applied"], {("write-table-by-name", "trade", "applied")})

    def test_applied_literals_have_scoped_lineage_and_operator_provenance(self):
        shapes = {"fixed": ["each"], "glyph": ["'"], "bracket": ["each"], "nested": ["each", "each"], "fold": ["over"]}
        for name, operators in shapes.items():
            with self.subTest(name=name):
                name = ".book." + name
                q, = self.defs[name]["lineage"]
                self.assertEqual(q["iterator_path"], operators)
                self.assertEqual(q["enclosing_iterator"], operators[-1])
                self.assertEqual(q["inputs"], [{"kind": "binding", "name": ".book.tab"}])
                self.assertEqual(q["destination"], {"kind": "iterator-result", "name": name})
                snippet = self.code.splitlines()[q["line"]-1][q["column"]-1:q["end_column"]-1]
                self.assertTrue(snippet.startswith("select "))
                self.assertTrue(q["columns"][0]["inputs"])
        q, = self.defs[".book.scoped"]["lineage"]
        self.assertEqual(q["inputs"], [{"kind": "argument-or-local", "name": "inner"}])
        rows = self.parse('\\d .book\nf:{[tbl] {[v]select px from tbl} each tbl}')
        self.assertEqual(rows[".book.f"]["lineage"][0]["inputs"], [{"kind": "binding", "name": ".book.tbl"}])

    def test_projection_holes_underapplication_and_deferred_lambdas_have_no_body_query(self):
        for shape in ("partial", "holes", "deferred", "bare"):
            self.assertFalse(self.defs[".book." + shape]["lineage"], shape)
        rows = self.parse('f:{[xs] {select a from y} each xs}\ng:{[xs] {select y from .book.tab} each xs}\n'
                          'h:{[] {[a;b] select px from .book.tab}\'[;select b from .feed.other]}')
        self.assertFalse(rows["f"]["lineage"])
        self.assertEqual(rows["g"]["lineage"][0]["columns"][0]["inputs"], [".book.tab.y"])
        q, = rows["h"]["lineage"]
        self.assertEqual(q["inputs"][0]["name"], ".feed.other")
        self.assertNotIn("enclosing_iterator", q)

    def test_source_spans_for_projection_startup_and_its_body(self):
        d = self.defs[".book.proj"]
        input_arg, = d["construction_inputs"]
        self.assertEqual((input_arg["parameter"], input_arg["phase"]), ("f", "projection-construction"))
        fact, = input_arg["facts"]
        source = self.code.splitlines()[fact["line"]-1]
        self.assertEqual(source[fact["column"]-1:fact["end_column"]-1], ".cfg.init")
        self.assertEqual(source[input_arg["column"]-1:input_arg["end_column"]-1], ".cfg.init[]")
        self.assertEqual((fact["kind"], fact["target"]), ("call-candidate", ".cfg.init"))
        self.assertNotIn(".cfg.init", [f["target"] for f in d["facts"]])
        self.assertIn("f", [f["target"] for f in d["facts"] if f["kind"].startswith("unresolved-")])

    def test_public_outputs_separate_initializer_dependency_and_runtime_callers(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git", "-C", repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                                "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                               capture_output=True, check=True)
            git("init", "-q", "--template=")
            for name, src in (("base", ".cfg.init:{[] {x*2}}"), ("head", self.code + "\n.book.unknown:{[f;x]f[x]}[.missing[]]")):
                (repo / "book.q").write_text(src)
                git("add", "book.q")
                git("commit", "-qm", name)
            a, b = snapshots(repo, ("HEAD~", "HEAD"))
        review = compare(a, b, {"base": None, "head": None}, ({}, {}))
        for doc in (render_text(review), render_html(review)):
            self.assertIn("Startup input f", doc)
            self.assertIn("candidate source book.q:", doc)
        by_name = {f["name"]: f for f in build_explorer(b)["functions"]}
        proj, init = by_name[".book.proj"], by_name[".cfg.init"]
        fact, = proj["construction_inputs"][0]["facts"]
        self.assertEqual(fact["function_ids"], [init["id"]])
        self.assertEqual(init["used_at_construction"], [{"id": proj["id"], "line": fact["line"], "column": fact["column"]}])
        self.assertFalse(init["callers"])
        self.assertFalse(proj["calls"])
        gap, = [s for s in unresolved_sites(b, "head") if s["target"] == ".missing"]
        self.assertEqual(gap["phase"], "projection-construction")
        ops = collect_lineage(b, ".book.snapshot")["operations"]
        startup, = [q for q in ops if q.get("phase") == "projection-construction"]
        self.assertEqual((startup["construction_of"], startup["function"]), (".book.snapshot", "<top level>"))
        self.assertEqual([q["function"] for q in ops if "phase" not in q], [".book.snapshot"])
