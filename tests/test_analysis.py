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

    def scoped(self, text):
        definition, = [d for d in self.parse(".x.y:{[a] a}\n" + text)["definitions"] if d["name"] != ".x.y"]
        return [(fact["kind"], fact["target"], fact.get("lambda_scope") or fact.get("enclosing_iterator"))
                for fact in definition["facts"]]

    def test_applied_and_protected_lambdas_contribute_their_calls_and_writes(self):
        """q agrees: value of each lambda lists .x.y among the globals of the body or a nested constant."""
        call = ("call-candidate", ".x.y", "applied")
        for text in ("f:{[a] {.x.y x}[a]}", "f:{[a] {.x.y x} a}", "f:{[a] ({.x.y x}) a}", "f:{[a] {.x.y 1}[]}",
                     "f:{[a] $[a>0; {.x.y x} a; 0]}", "f:{[a] {[b] {.x.y x} b} a}"):
            self.assertEqual(self.scoped(text), [call], text)
        self.assertEqual(self.scoped("f:{[a] {.s.t::x; `trade insert x} a}"),
                         [("replace-binding-by-name", ".s.t", "applied"), ("write-table-by-name", "trade", "applied")])
        self.assertEqual(self.scoped("f:{[a] @[{.x.y x};a;{.x.y 0}]}"),
                         [("call-candidate", ".x.y", "protected"), ("call-candidate", ".x.y", "error-handler")])
        self.assertEqual(self.scoped("f:{[a] .[{.x.y[x;y]};(a;1);{0}]}"), [("application-candidate", ".x.y", "protected")])
        # A named function in that position can also be data to amend.
        self.assertIn(("unresolved-indirect-operation", ".x.y", None), self.scoped("f:{[a] @[.x.y;a;{0}]}"))
        self.assertIn(("unresolved-indirect-operation", "a", None), self.scoped("f:{[a] @[a;0;{.x.y x}]}"))

    def test_a_lambda_that_is_not_applied_here_stays_a_gap_and_lists_what_it_reaches(self):
        gap = ("unresolved-nested-scope", "{.x.y x}", None)
        nested = ("call-candidate", ".x.y", "nested")
        for text in ("f:{[a] h:{.x.y x}; h a}", "f:{[a] .z.ts:{.x.y x}; a}", "f:{[xs] .u.retry[3;{.x.y x}]}",
                     "f:{[a] @[a;0;{.x.y x}]}", "f:{[t] select v:{.x.y x} each px from t}"):
            facts = self.scoped(text)
            self.assertIn(gap, facts, text)
            self.assertIn(nested, facts, text)
        # A projection of a literal lambda does not run its body where it is written.
        projected = self.scoped("f:{[a] r:{[d;p] .x.y p}[a]; r 1}")
        self.assertEqual(projected[:2], [("unresolved-nested-scope", "{[d;p] .x.y p}", None), ("call-candidate", ".x.y", "nested")])
        # q has no closures: an outer local named in a nested lambda is a global there.
        self.assertIn(("application-candidate", "helper", "applied"), self.scoped("f:{[a] helper:{x}; {helper x}[a]}"))
        aggregate = self.scoped("f:{[t;aggs] ?[t;();0b;raze {.x.y x}'[aggs]]}")
        self.assertIn(("call-candidate", ".x.y", "nested"), aggregate)

    def test_an_iterator_completes_a_bracket_projection_of_a_literal_lambda(self):
        for text, operator in (("f:{[cfg;xs] {[cfg;n] .x.y n}[cfg] each xs}", "each"),
                               ("f:{[cfg;xs] {[n;cfg] .x.y n}[;cfg] each xs}", "each"),
                               ("f:{[cfg;xs] {[cfg;n] .x.y n}[cfg]'[xs]}", "'")):
            self.assertEqual(self.scoped(text), [("call-candidate", ".x.y", operator)], text)
        self.assertEqual(self.scoped("f:{[xs] {[a;b] .x.y a}[1;2] each xs}"), [("call-candidate", ".x.y", "applied")])

    def test_compound_assignment_amends_a_global_unless_the_name_is_local(self):
        """q: (value {[x] trade,:x}) 3 is ``trade, and (value {[x] loc:0; loc+:x; loc}) 3 is empty."""
        modify = "modify-binding-by-name"
        self.assertEqual(self.facts("f:{[x] trade,:x}"), {(modify, "trade")})
        self.assertEqual(self.facts("f:{[x] cnt+:1; x}"), {(modify, "cnt")})
        self.assertEqual(self.facts("f:{[x] .s.cnt-:1; x}"), {(modify, ".s.cnt")})
        self.assertEqual(self.facts("f:{[x] trade[`px]*:x}"), {(modify, "trade")})
        self.assertEqual(self.facts("\\d .book\nf:{[x] rows,:x}"), {(modify, ".book.rows")})
        self.assertEqual(self.facts("f:{[x] .s.tab,:.x.y x}"), {(modify, ".s.tab"), ("application-candidate", ".x.y")})
        for text in ("f:{[x] loc:0; loc+:x; loc}", "f:{[x] x+:1; x}", "f:{[t] t,:1; t}", "f:{y,:x; y}"):
            self.assertEqual(self.facts(text), set(), text)
        self.assertEqual(self.facts("f:{[x] loc:0; loc+::x}"), {(modify, "loc")})

    def test_system_d_switches_the_namespace_as_q_binds_and_resolves_names(self):
        def names(text):
            return {d["name"]: {f["target"] for f in d["facts"] if "candidate" in f["kind"]}
                    for d in self.parse(text)["definitions"]}
        separate = 'system "d .order";\ncreate:{[a] a+1};\nhelper:{create x};\nsystem "d .";\nafter:{x};\n'
        self.assertEqual(names(separate), {".order.create": set(), ".order.helper": {".order.create"}, "after": set()})
        self.assertEqual(names(separate.replace('system "d .order"', "\\d .order").replace('system "d ."', "\\d .")
                               .replace(";\n", "\n")), names(separate))
        # One statement: q binds the names in .order and the lambdas still resolve in the root namespace.
        together = 'system "d .order";\n  create:{[a] a+1};\n  helper:{create x};\nsystem "d .";\n'
        self.assertEqual(names(together), {".order.create": set(), ".order.helper": {"create"}})
        self.assertEqual(names('system "d .order"; create:{x}; helper:{create x}; system "d ."\n'), names(together))
        self.assertEqual(set(names('system["d .o"];f:{x};\n')), {".o.f"})
        for text in ('system "d";\nf:{x};\n', 'system "cd /tmp";\nf:{x};\n', 'f:{system "d .o"; x};\n', 'system "l a.q";\nf:{x};\n'):
            self.assertEqual(set(names(text)), {"f"}, text)
        for text in ('system "d ",string ns;\nf:{x};\n', 'system "d .a b";\nf:{x};\n'):
            withheld = analyze_file(text.encode(), self.library)
            self.assertTrue(withheld["withheld"], text)
            self.assertIn("Unsupported namespace command", withheld["diagnostics"][0]["message"])

    def test_chained_names_share_one_lambda(self):
        report = self.parse("\\d .srv\nreset:init:{delete from `.srv.S}\ncaller:{reset[]; init[]}\n")
        rows = {d["name"]: d for d in report["definitions"]}
        self.assertEqual(set(rows), {".srv.reset", ".srv.init", ".srv.caller"})
        self.assertEqual(rows[".srv.reset"]["source"], "reset:init:{delete from `.srv.S}")
        self.assertEqual(rows[".srv.init"]["source"], "init:{delete from `.srv.S}")
        for name in (".srv.reset", ".srv.init"):
            self.assertEqual({(f["kind"], f["target"]) for f in rows[name]["facts"]}, {("write-table-by-name", ".srv.S")})
        self.assertEqual({(f["kind"], f["target"]) for f in rows[".srv.caller"]["facts"]},
                         {("application-candidate", ".srv.reset"), ("application-candidate", ".srv.init")})
        # A chain that ends in data, and a script view, keep their existing reading.
        self.assertEqual(self.parse("a:b:1\nv::w:{x}\n")["definitions"], [])

    def test_a_namespaced_name_directly_after_a_file_operator_keeps_its_dot(self):
        for text in ("f:{[m;p] (hsym `$p) 0:.x.y m; ::}", "f:{[m] `:a.txt 0:.x.y m}", "f:{[m] `:a.bin 1:.x.y m}",
                     'f:{[m] r:("SJ";",") 0:.x.y m; r}'):
            targets = [target for kind, target, _ in self.scoped(text) if kind == "call-candidate"]
            self.assertEqual(targets, [".x.y"], text)
        spaced, joined = (self.parse(".x.y:{[a] a}\nf:{[m] `:a.txt 0:" + gap + ".x.y m}")["definitions"][1]["facts"]
                          for gap in (" ", ""))
        located = lambda facts: [(f["target"], f["line"], f["column"]) for f in facts if f["kind"] == "call-candidate"]  # noqa: E731
        self.assertEqual(located(joined), [(".x.y", 2, located(spaced)[0][2] - 1)])
        batch = analyze_batch([b".x.y:{[a] a}\nf:{[m] `:a.txt 0:.x.y m}\n", b"g:{x}\n"], self.library)[0]
        self.assertIn(".x.y", [fact["target"] for fact in batch["definitions"][1]["facts"]])

    def test_block_comments_nest_as_q_reads_them(self):
        """Native q 4.1 binds a and y for the first script, a and x for the second."""
        def names(text):
            report = analyze_file(text, self.library)
            self.assertFalse(report["withheld"], report["diagnostics"])
            return [d["name"] for d in report["definitions"]], report.get("partial_source")
        nested = b"a:{1}\n/\nblock\n/\ninner\n\\\nx:{1}\n\\\ny:{2}\n"
        self.assertEqual(names(nested), (["a", "y"], None))
        self.assertEqual(names(b"a:{1}\n/\nblock\n\\\nx:{1}\n\\\ny:{2}\n"), (["a", "x"], None))
        self.assertEqual(names(b"a:{1}\n/\n/\n/\n\\\n\\\nhidden:{0}\n\\\nb:{2}\n")[0], ["a", "b"])
        # The terminator that follows a nested block still ends the script before an undecodable footer.
        found, partial = names(nested + b"\\\nfooter \xff bytes\n")
        self.assertEqual(found, ["a", "y"])
        self.assertEqual(partial["terminator_line"], 10)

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
