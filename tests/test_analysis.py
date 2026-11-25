import hashlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from atlas.analyze import analyze_batch, analyze_file


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        src = Path(__file__).resolve().parents[1] / "vendor" / "q-grammar" / "src"
        cls.library = Path(cls.temp.name, "q.so")
        subprocess.run([os.getenv("CC", "cc"), "-shared", "-fPIC", "-O2", "-I", str(src),
                        str(src / "parser.c"), str(src / "scanner.c"), "-o", str(cls.library)], check=True)

    def parse(self, text):
        result = analyze_file(text.encode(), self.library)
        self.assertFalse(result["withheld"], result["diagnostics"])
        return result

    def facts(self, text):
        definition, = self.parse(text)["definitions"]
        return {(fact["kind"], fact["target"]) for fact in definition["facts"]}

    def test_batch_preserves_recovery_and_executable_prefix(self):
        clean = [b"/ comm\nf:{x+1}\n", b"\\d .ns\nf:{exec px from t}\n"]
        for sources in (clean, [clean[0], b"bad:{[x]\n", clean[1]],
                        [clean[0], b"f:{x}\n\\\\\nignored\n", clean[1]]):
            self.assertEqual(analyze_batch(sources, self.library), [analyze_file(s, self.library) for s in sources])

    def test_compact_file_preserves_only_each_definition_and_its_byte_columns(self):
        functions = [f".desk.f{i}:{{[x] x+{i}}}" for i in range(120)]
        text = 'label:"€";' + ";".join(functions)
        rows = self.parse(text)["definitions"]
        self.assertEqual([d["source"] for d in rows], functions)
        for d in rows:
            fragment = text.encode()[d["column"] - 1:d["end_column"] - 1]
            self.assertEqual(fragment.decode(), d["source"])
        self.assertLess(sum(len(d["source"]) for d in rows), len(text))

    def test_symbol_and_binding_update(self):
        quoted = self.facts(".bank.reprice:{[] update px:px*2 from `trade}")
        self.assertIn(("write-table-by-name", "trade"), quoted)
        self.assertIn(("write-column-by-name", "trade.px"), quoted)
        variable = self.facts(".bank.reprice:{[] update px:px*2 from trade}")
        self.assertEqual(variable, {("unresolved-update-target", "trade")})

    def test_read_alias_filter_group(self):
        facts = self.facts(".bank.read:{[] select amt:qty*price by desk:sym from .feed.trades where size>1}")
        for kind, suffix in [("read-column-name", "qty"), ("read-column-name", "price"),
                             ("filter-column-name", "size"), ("group-column-name", "sym")]:
            self.assertIn((kind, ".feed.trades." + suffix), facts)
        self.assertNotIn(("group-column-name", ".feed.trades.desk"), facts)

    def test_functional_projection_and_writes(self):
        self.assertIn(("column-map-candidate", "trade.px -> result.mark"),
                      self.facts("f:{[] ?[`trade;();0b;(enlist `mark)!enlist `px]}"))
        self.assertIn(("write-column-by-name", "trade.mark"),
                      self.facts("f:{[] ![`trade;();0b;(enlist `mark)!enlist `px]}"))
        self.assertIn(("unresolved-functional-columns", "spec"),
                      self.facts("f:{[t;spec] ?[t;();0b;spec]}"))
        self.assertNotIn(("write-table-by-name", "trade"),
                         self.facts("f:{[] ![`trade;();0b;]}"))

    def test_scopes_projection_and_reference(self):
        result = self.parse("\\d .desk\nf:{[a;b] a+b}\ns:{[f] f[2]}\np:{[] f[2;]}\nc:{[] f[2;3]}\nr:{[] f}\nx:{[] .risk.mark[1]}\n")
        facts = {d["name"]: [(f["kind"], f["target"]) for f in d["facts"]] for d in result["definitions"]}
        self.assertEqual(facts[".desk.s"], [("unresolved-apply-or-index", "f")])
        self.assertEqual(facts[".desk.p"], [("projection-candidate", ".desk.f")])
        self.assertEqual(facts[".desk.c"], [("call-candidate", ".desk.f")])
        self.assertEqual(facts[".desk.r"], [("function-reference", ".desk.f")])
        self.assertEqual(facts[".desk.x"], [("application-candidate", ".risk.mark")])
        self.assertEqual(self.facts("f:{[] .outside.callback}"), {("binding-reference", ".outside.callback")})
        self.assertEqual(result["top_level"], [{"line": 1, "text": "\\d .desk"}])

    def test_rebound_global_does_not_become_direct_call(self):
        report = self.parse("f:{[p] p+1}\nf:10 20\ng:{[] f[1]}\n")
        g, = [d for d in report["definitions"] if d["name"] == "g"]
        self.assertEqual([f["kind"] for f in g["facts"]], ["application-candidate"])

    def test_dynamic_and_global_writes(self):
        facts = self.facts("test:{[v;k] .book.t:v;cache::get k;eval v}")
        self.assertIn(("replace-binding-by-name", ".book.t"), facts)
        self.assertIn(("replace-binding-by-name", "cache"), facts)
        self.assertIn(("unresolved-get", "k"), facts)
        self.assertIn(("unresolved-eval", "v"), facts)
        self.assertIn(("unresolved-system", "cmd"), self.facts("f:{[cmd] system cmd}"))
        self.assertIn(("unresolved-indirect-operation", "src"), self.facts("f:{[src;c] @[src;c;neg]}"))
        self.assertIn(("possible-async-ipc", "upd"), self.facts("f:{[h;v] neg[h] (`upd;`trade;v)}"))
        self.assertIn(("unresolved-value", "cmd"), self.facts("f:{[cmd] select val:value cmd from trade}"))
        self.assertEqual(self.facts("f:{[v] `trade insert v}"), {("write-table-by-name", "trade")})
        self.assertEqual(self.facts("f:{[v] `trade set v}"), {("replace-binding-by-name", "trade")})

    def test_digest_locations_and_top_level(self):
        text = '/ α\r\n\\d .book\r\nt:([]px:1 2)\r\nf:{[] "é";.calc.g[1]}\r\n'
        out = self.parse(text)
        self.assertEqual([s["text"] for s in out["top_level"]], ["\\d .book", "t:([]px:1 2)"])
        d, = out["definitions"]
        self.assertEqual((d["name"], d["line"], d["end_line"]), (".book.f", 4, 4))
        self.assertEqual(d["digest"], hashlib.sha256('{[] "é";.calc.g[1]}'.encode()).hexdigest())
        self.assertEqual(d["facts"][0]["column"], len('f:{[] "é";'.encode()) + 1)

    def test_whole_file_abstention(self):
        result = analyze_file(b"a:{1}\nb:{x+\n", self.library)
        self.assertTrue(result["withheld"])
        self.assertEqual(result["definitions"], [])
        self.assertEqual(result["diagnostics"][0]["line"], 2)
        self.assertTrue(analyze_file(b"/\xff", self.library)["withheld"])
        self.assertEqual(self.parse("")["top_level"], [])

    def test_global_modification_and_trapped_value(self):
        self.assertEqual(self.facts("f:{[v] .items,::v}"), {("modify-binding-by-name", ".items")})
        self.assertEqual(self.facts("f:{[k;v] countByKey[k]+::v}"), {("modify-binding-by-name", "countByKey")})
        self.assertIn(("unresolved-indirect-operation", ".:"), self.facts('f:{[k] @[.:;k;0]}'))
        self.assertTrue(analyze_file(b"f:{[v] .items,::v", self.library)["withheld"])

    def test_structural_fingerprints_and_clone_eligibility(self):
        def hash_of(code):
            return self.parse("f:" + code)["definitions"][0]
        straightforward = hash_of("{[px;qty] px*qty+1}")
        layout = hash_of("{[px;qty]\n / comment\n px * qty+1}")
        renamed = hash_of("{[a;b] a*b+1}")
        for key in ("shape_digest", "clone_digest", "shape_size"):
            self.assertEqual(straightforward[key], layout[key], key)
        self.assertGreater(straightforward["shape_size"], 7)
        self.assertNotEqual(straightforward["shape_digest"], renamed["shape_digest"])
        self.assertEqual(straightforward["clone_digest"], renamed["clone_digest"])
        for expr in ("{[a;b] a*b+2}", "{[a;b] b*a+1}"):
            self.assertNotEqual(renamed["clone_digest"], hash_of(expr)["clone_digest"])
        for expr in ("{[a] value a}", "{[a] a*global}", "{x+1}", "{[a] a[0]}"):
            self.assertIsNone(hash_of(expr)["clone_digest"])
        for a, b in [('{"a b"}', '{"a  b"}'), ('{`one}', '{`two}'), ('{[]1 2}', '{[]12}'), ('{[]1;}', '{[]1}')]:
            self.assertNotEqual(hash_of(a)["shape_digest"], hash_of(b)["shape_digest"])
