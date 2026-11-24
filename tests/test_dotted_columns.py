from pathlib import Path
import unittest

from atlas.analyze import analyze_file
from atlas.dotted_columns import explain
from atlas.lineage_walk import endpoints
from atlas.query_compare import identity
from atlas.workspace import grammar

SOURCE = Path(__file__).resolve().parents[1] / "examples/acceptance_dotted/queries.q"


class DottedFieldsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = grammar()
        cls.lib = context.__enter__()
        cls.addClassCleanup(context.__exit__, None,None,None)
        cls.source = SOURCE.read_bytes()
        cls.defs = {d["name"]:d for d in cls.parse(cls.source)["definitions"]}

    @classmethod
    def parse(cls, raw):
        data = analyze_file(raw, cls.lib)
        assert not data["withheld"], data["diagnostics"]
        return data

    def test_functional_and_template_selectors_share_original_span_and_conditional_base(self):
        for name, source in [("temporal","ts.minute"),("functional","`ts.minute")]:
            definition = self.defs[".dz."+name]
            op, = definition["lineage"]
            col, = op["columns"]
            ref, = col["qsql_references"]
            self.assertEqual(col["inputs"], [])
            self.assertEqual((ref["base"], ref["suffix"],ref["operand"]),("ts",["minute"],".dz.rows"))
            self.assertTrue(ref["declaration"]["base_present"])
            raw = self.source.split(b"\n")[ref["line"]-1]
            self.assertEqual(raw[ref["column"]-1:ref["end_column"]-1].decode(),source)
            self.assertFalse(any(f["target"]==".dz.rows.ts.minute" for f in definition["facts"]))
            fact, = [f for f in definition["facts"] if f["kind"]=="dotted-column-candidate"]
            self.assertEqual(fact["target"],".dz.rows.ts")
            self.assertIn((("dataset",".dz.rows","ts"),("function-return",".dz."+name,col["output"]),
                           "value via dotted selector, conditional on live input schema"),list(endpoints(op)))

    def test_section_roles_chain_and_literal_negative_controls(self):
        group, = self.defs[".dz.group"]["lineage"]
        self.assertEqual([(c["role"],r["name"]) for c in group["columns"] for r in c.get("qsql_references",())],
                         [("group","ts.date"),("filter","ts.hh")])
        chain = self.defs[".dz.chain"]["lineage"][0]["columns"][0]["qsql_references"][0]
        self.assertEqual(chain["suffix"],["hub","region"])
        self.assertNotIn("remote_table",chain)
        for name in ("constantSymbol","literalFilter"):
            op, = self.defs[".dz."+name]["lineage"]
            self.assertFalse(any(c.get("qsql_references") for c in op["columns"]))

    def test_absolute_names_and_hidden_or_missing_base(self):
        scalar = self.defs[".dz.scalar"]["lineage"][0]["columns"][0]
        self.assertEqual(scalar["inputs"],[".dz.rows.qty"])
        self.assertEqual(scalar["qsql_references"][0]["kind"],"namespace-value")
        call = self.defs[".dz.call"]["lineage"][0]["columns"][0]
        self.assertEqual(call["inputs"],[])
        self.assertEqual(call["qsql_references"][0]["argument_fields"],["qty"])
        self.assertIn("namespace application or index",explain(call["qsql_references"][0]))
        self.assertEqual(call["qsql_references"][0]["function_candidate"]["name"], ".dz.scale")
        other = self.parse(b'.dz.list:1 2 3\nf:{[]select v:.dz.list qty from t}\n')["definitions"][0]
        ref = other["lineage"][0]["columns"][0]["qsql_references"][0]
        self.assertNotIn("function_candidate",ref)
        self.assertEqual(ref["kind"],"namespace-application")
        op, = self.defs[".dz.local"]["lineage"]
        ref = op["columns"][0]["qsql_references"][0]
        self.assertTrue(ref["same_named_local"])
        self.assertFalse(ref["declaration"]["base_present"])
        self.assertFalse(any(a==("dataset",".dz.rows","clock") for a,_,_ in endpoints(op)))
        changed = self.parse(self.source.replace(b'qty:2 4;',b'qty:2 4;clock:2 4;'))
        after = next(d for d in changed["definitions"] if d["name"]==".dz.local")["lineage"][0]
        self.assertNotEqual(identity(dict(op,processes=[])),identity(dict(after,processes=[])))

    def test_reference_identity_ignores_formatting_and_tracks_source_type(self):
        raw = b".dz.t:([]ts:`timestamp$())\n.dz.fn:{[x]x+10}\nf:{[]select day:ts.date, n:.dz.fn qty from .dz.t}\n"
        def signature(data):
            op, = self.parse(data)["definitions"][-1]["lineage"]
            return identity(dict(op,processes=[]))
        self.assertEqual(signature(raw), signature(raw.replace(b"[x]x+",b"[x] x+")))
        self.assertNotEqual(signature(raw), signature(raw.replace(b"x+10",b"x+20")))
        self.assertNotEqual(signature(raw), signature(raw.replace(b"`timestamp",b"`date")))

    def test_relative_source_and_literal_drop_names(self):
        raw = (b'f:{[t]select part:ts.minute from t}\n'
               b'g:{[]?[`t;();0b;(enlist `p)!enlist `ts.minute]}\n'
               b'h:{[]delete ts.minute from .dz.dot}\n'
               b'j:{[]![.dz.dot;();0b;enlist `ts.minute]}\n')
        f,g,h,j = self.parse(raw)["definitions"]
        local = f["lineage"][0]["columns"][0]["qsql_references"][0]
        self.assertEqual(local["operand_kind"],"argument-or-local")
        self.assertNotIn("declaration", local)
        op = g["lineage"][0]
        self.assertEqual(op["columns"][0]["qsql_references"][0]["operand_resolution"],"invocation-namespace")
        self.assertFalse(any(a[0]=="dataset" for a,_,_ in endpoints(op)))
        for d in (h,j):
            col, = d["lineage"][0]["columns"]
            self.assertEqual((col["role"], col["output"], col["inputs"]), ("drop","ts.minute",[".dz.dot.ts.minute"]))
            self.assertNotIn("qsql_references",col)
            self.assertFalse(any(f["kind"]=="dotted-column-candidate" for f in d["facts"]))

    def test_functional_predicate_group_namespace_and_call(self):
        raw = (b't:{[]?[.dz.rows;enlist (>;`ts.hh;11);(enlist `d)!enlist `ts.date;(enlist `q)!enlist (sum;`qty)]}\n'
               b'v:{[]?[.dz.rows;();0b;(enlist `v)!enlist (*;`qty;`.dz.rate)]}\n'
               b'f:{[]?[.dz.rows;();0b;(enlist `v)!enlist (.dz.scale;`qty)]}\n'
               b'n:{[]?[.dz.rows;();0b;(enlist `v)!enlist (`.dz.scale;`qty)]}\n')
        t,v,f,n = self.parse(raw)["definitions"]
        self.assertEqual([(c["role"],r["name"]) for c in t["lineage"][0]["columns"] for r in c.get("qsql_references",[])],
                         [("filter","ts.hh"),("group","ts.date")])
        col, = v["lineage"][0]["columns"]
        self.assertEqual(col["inputs"],[".dz.rows.qty"])
        self.assertEqual((col["qsql_references"][0]["kind"],col["qsql_references"][0]["name"]),("namespace-value",".dz.rate"))
        for d in (f,n):
            col, = d["lineage"][0]["columns"]
            ref, = col["qsql_references"]
            self.assertEqual((ref["kind"],ref["name"],ref["argument_fields"]),("namespace-application",".dz.scale",["qty"]))

    def test_timed_read_has_an_anchor_and_never_a_named_destination(self):
        raw = (b'\\t:0 a:select v:ts.minute from t\n'
               b'\\ts:n a:select v:ts.minute from t\n'
               b'\\t 500\n\\t h:{select v:ts.minute from t}\n'
               b'\\t a:update ts:0Np from `t\n')
        parsed = self.parse(raw)
        timed = [op for s in parsed["top_level"] for op in s.get("timed_lineage",())]
        self.assertEqual(len(timed),1)
        self.assertEqual((timed[0]["line"],timed[0]["phase"],timed[0]["timing"]["repetition_expression"]),
                         (2,"timed-expression","n"))
        self.assertEqual(timed[0]["destination"]["kind"],"timed-expression")
        self.assertFalse(list(endpoints(timed[0])))
