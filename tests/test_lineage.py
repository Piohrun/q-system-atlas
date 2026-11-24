import unittest
from pathlib import Path

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.lineage import collect_lineage, render_lineage_document
from atlas.workspace import grammar


class LineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiled = grammar()
        cls.lib = compiled.__enter__()
        cls.addClassCleanup(compiled.__exit__, None, None, None)

    def parse(self, q):
        out = analyze_file(q.encode(), self.lib)
        self.assertFalse(out["withheld"], out["diagnostics"])
        return out

    def query(self, body):
        op, = self.parse("f:{[] " + body + "}")["definitions"][0]["lineage"]
        return op

    def test_projection_dependencies_have_separate_roles_and_source_spans(self):
        q = 'f:{[] select gross:px*qty,flag:1 by desk:sym from .feed.trades where size>10,active}'
        op, = self.parse(q)["definitions"][0]["lineage"]
        self.assertEqual(op["destination"], {"kind": "return", "name": "f"})
        self.assertEqual(op["effect"], "read")
        self.assertEqual([(c["role"], c["output"], c["inputs"]) for c in op["columns"]], [
            ("value", "gross", [".feed.trades.px", ".feed.trades.qty"]),
            ("value", "flag", []), ("group", "desk", [".feed.trades.sym"]),
            ("filter", None, [".feed.trades.size"]), ("filter", None, [".feed.trades.active"])])
        for c in op["columns"]:
            self.assertEqual(c["line"], c["end_line"])
            self.assertEqual(q[c["column"] - 1:c["end_column"] - 1], c["expression"])

    def test_functional_dict_exec_filter_and_mutation(self):
        q = self.query('?[`trade;enlist (in;`sym;enlist `A`B);0b;`gross`mark!((*;`px;`qty);`px)]')
        self.assertEqual([(c["role"], c["output"], c["inputs"]) for c in q["columns"]], [
            ("filter", None, ["trade.sym"]), ("value", "gross", ["trade.px", "trade.qty"]),
            ("value", "mark", ["trade.px"])])
        self.assertEqual(q["inputs"][0]["resolution"], "invocation-namespace")
        self.assertTrue(all("invocation namespace" in limit for limit in q["unknown"]))
        group = self.query('?[`trade;();`sector;`px]')
        self.assertEqual([(c["role"], c["inputs"]) for c in group["columns"]], [("group", ["trade.sector"]), ("value", ["trade.px"])])
        self.assertEqual(self.query('![`trade;();0b;enlist `px]')["columns"][0]["role"], "drop")
        self.assertEqual(self.query('![`trade;();0b;(enlist `gross)!enlist (*;`px;`qty)]')["effect"], "named-write")
        self.assertEqual(self.query('?[`trade;();0b;();10;(idesc;`x)]')["operation"], "functional ?")
        self.assertEqual(self.parse('f:{[] ![`trade;();0b;();1]}')["definitions"][0]["lineage"], [])

    def test_scopes_and_effects(self):
        self.assertEqual(self.query('update out:px from `trade')["destination"],
                         {"kind": "named-table", "name": "trade", "resolution": "invocation-namespace"})
        self.assertEqual(self.query('update out:px from ([]px:1 2)')["effect"], "table-value")
        supplied, = self.parse('f:{[t] update out:px from t}')["definitions"][0]["lineage"]
        self.assertEqual((supplied["effect"], supplied["columns"][0]["inputs"]), ("binding-dependent", []))
        self.assertTrue(supplied["unknown"])
        self.assertEqual(self.query('.book.exposure:select gross:px*qty from trade')["destination"]["kind"], "named-binding")
        self.assertEqual(self.query('buf:select px from trade;count buf')["destination"]["kind"], "local-binding")
        self.assertEqual(self.query(':select px from trade')["destination"]["kind"], "return")
        self.assertEqual(self.query('select px from trade;1')["destination"]["kind"], "intermediate")
        self.assertEqual(self.query('select from trade')["columns"], [])
        self.assertTrue(self.query('select from trade')["unknown"])
        self.assertTrue(self.query('select val:value cmd from trade')["unknown"])
        self.assertTrue(self.query('?[`trade;();0b;spec]')["unknown"])
        self.assertEqual(self.query('`trade insert packet')["effect"], "named-write")
        self.assertEqual(self.query('`trade upsert packet')["inputs"][1], {"kind": "binding", "name": "packet", "role": "records"})

    def test_join_keys_without_fabricated_value_fields(self):
        row = self.query('aj[`sym`time;trade;quote]')
        self.assertEqual(row["inputs"], [{"kind": "binding", "name": "trade"}, {"kind": "binding", "name": "quote"}])
        self.assertEqual([(col["role"], col["inputs"]) for col in row["columns"]],
                         [("join-key", ["trade.sym", "quote.sym"]), ("join-key", ["trade.time", "quote.time"])])
        self.assertTrue(row["unknown"])
        self.assertEqual(self.query('trade lj quote')["columns"], [])
        self.assertEqual(self.query('aj[`sym`time;`trade;quote]')["effect"], "version-dependent-write")

    def test_top_level_and_column_lookup(self):
        q = '\\d .desk\nsummary:select gross:px*qty from trade\nf:{[] select px from trade}\n'
        parsed = self.parse(q)
        snap = Snapshot("a" * 40, config={"processes": {"rdb": ["*.q"]}})
        snap.top_level["desk.q"] = parsed["top_level"]
        d, = parsed["definitions"]
        snap.definitions["desk.q", d["name"]] = dict(d, path="desk.q", processes=["rdb"])
        report = collect_lineage(snap, ".desk.trade.px")
        self.assertEqual(len(report["operations"]), 2)
        stmt, func = report["operations"]
        self.assertEqual(stmt["destination"], {"kind": "named-binding", "name": ".desk.summary"})
        self.assertEqual(stmt["processes"], ["rdb"])
        self.assertEqual(func["function"], ".desk.f")
        self.assertEqual(len(collect_lineage(snap, ".desk.summary.gross")["operations"]), 1)
        self.assertIn("&lt;top level&gt;", render_lineage_document(report))
        self.assertEqual(collect_lineage(snap, "unknown")["operations"], [])

    def test_native_fixture_is_indexable(self):
        path = Path(__file__).with_name("fixtures") / "lineage.q"
        ds = {d["name"]: d for d in self.parse(path.read_text())["definitions"]}
        self.assertEqual(ds[".desk.mark"]["lineage"][0]["effect"], "named-write")
        self.assertEqual(ds[".desk.tree"]["lineage"][0]["columns"][-1]["inputs"], ["trade.px", "trade.qty"])

    def test_multihop_trace_respects_process_and_writer_boundaries(self):
        snap = Snapshot("a" * 40, config={"processes": {"rdb": ["rdb/*.q"], "hdb": ["hdb/*.q"]}})
        def add(path, q):
            snap.top_level[path] = self.parse(q)["top_level"]
        add("rdb/build.q", ".mid:select gross:px*qty from .trade")
        add("rdb/publish.q", ".report:select total:sum gross from .mid")
        add("hdb/archive.q", ".archive:select total:sum gross from .mid")
        add("other.q", ".other:select total:sum gross from .mid")
        down = collect_lineage(snap, ".trade.px", "downstream")["trace"]["hops"]
        self.assertEqual([(h["depth"], h["output"]) for h in down], [(1, ".mid.gross"), (2, ".report.total")])
        up = collect_lineage(snap, ".report.total", "upstream")["trace"]["hops"]
        self.assertEqual([(h["depth"], h["input"]) for h in up], [(1, ".mid.gross"), (2, ".trade.px"), (2, ".trade.qty")])
        self.assertEqual(len(collect_lineage(snap, ".trade", "downstream")["trace"]["hops"]), 2)
        add("rdb/adjust.q", ".mid:select gross:1 from .book")
        bounded = collect_lineage(snap, ".trade.px", "downstream")["trace"]["hops"]
        self.assertEqual(len(bounded), 1)
        self.assertTrue(bounded[0]["multiple_producers"])

    def test_unqualified_names_stop_walk_and_absolute_names_continue(self):
        snap = Snapshot("a" * 40, config={"processes": {}})
        parsed = self.parse("update gross:px*qty from `trade\n.report:select total:gross from trade")
        snap.top_level["book.q"] = parsed["top_level"]
        lead, = collect_lineage(snap, "trade.px")["operations"]
        self.assertIn("invocation namespace", " ".join(lead["unknown"]))
        self.assertEqual(collect_lineage(snap, "trade.px", "downstream")["trace"]["hops"], [])
        qualified = self.parse("update gross:px*qty from `.desk.trade\n.report:select total:gross from .desk.trade")
        snap.top_level["book.q"] = qualified["top_level"]
        trace = collect_lineage(snap, ".desk.trade.px", "downstream")["trace"]
        self.assertEqual([h["output"] for h in trace["hops"]], [".desk.trade.gross", ".report.total"])
