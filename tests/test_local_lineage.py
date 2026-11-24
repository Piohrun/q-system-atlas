import unittest
from pathlib import Path

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.lineage import collect_lineage, render_lineage_document
from atlas.workspace import grammar


class LocalLineageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctx = grammar()
        cls.lib = ctx.__enter__()
        cls.addClassCleanup(ctx.__exit__, None, None, None)

    def add(self, snapshot, path, source):
        result = analyze_file(source, self.lib)
        self.assertFalse(result["withheld"], result["diagnostics"])
        for definition in result["definitions"]:
            name = definition["name"]
            snapshot.definitions[path, name] = dict(definition, path=path, processes=["risk"])

    def fixture(self):
        snap = Snapshot("a" * 40, config={"processes": {"risk": ["*.q"]}})
        self.add(snap, "risk.q", Path(__file__).with_name("fixtures").joinpath("local_lineage.q").read_bytes())
        return snap

    def test_cited_three_select_chain_in_both_directions(self):
        snap = self.fixture()
        down = collect_lineage(snap, ".demo.trades.px", "downstream")
        fees = [r for r in down["trace"]["hops"] if r["function"] == ".demo.fees"]
        self.assertEqual([r["output_kind"] for r in fees], ["local-result", "local-result", "function-return"])
        self.assertIn(".demo.fees::batch [risk.q:3:3].gross", [r["output"] for r in fees])
        self.assertEqual(fees[-1]["output"], ".demo.fees.total")
        up = collect_lineage(snap, ".demo.fees.total", "upstream")
        self.assertEqual([r["depth"] for r in up["trace"]["hops"]], [1, 2, 3, 3])
        self.assertEqual({r["input"] for r in up["trace"]["hops"] if r["depth"] == 3},
                         {".demo.trades.px", ".demo.trades.qty"})
        self.assertTrue(all(r["function"] == ".demo.fees" for r in up["trace"]["hops"]))
        self.assertIn("batch.gross (function-local)", render_lineage_document(up))
        self.assertNotIn("source table for these fields is unresolved", render_lineage_document(up))

    def test_same_process_same_function_and_local_name_across_files(self):
        snap = self.fixture()
        self.add(snap, "other.q", b".demo.fees:{[] batch:select gross:px from .other.in;select alternate:gross from batch}")
        out = collect_lineage(snap, ".other.in.px", "downstream")["trace"]["hops"]
        self.assertEqual([(h["path"], h["depth"]) for h in out], [("other.q", 1), ("other.q", 2)])
        self.assertEqual(out[-1]["output"], ".demo.fees.alternate")

    def test_control_flow_reassignment_unknown_columns_and_iteration_bound_the_walk(self):
        snap = self.fixture()
        self.assertEqual(collect_lineage(snap, ".demo.guarded.total", "upstream")["trace"]["hops"], [])
        replaced = collect_lineage(snap, ".demo.replaced.total", "upstream")["trace"]["hops"]
        self.assertEqual([h["input"] for h in replaced if h["depth"] == 2], [".demo.trades.px"])
        self.add(snap, "bounds.q", b"""f:{[]buf:select amount:px from .feed;select v:abs missing from buf}
g:{[]buf:select amount:px from .feed;buf[0;\x60amount]:99;select v:amount from buf}
h:{[]buf:select amount:px from .feed;:0;select v:amount from buf}
k:{[]buf:select amount:value expr from .feed;select v:amount from buf}
m:{[]{[]buf:select amount:px from .feed;select v:amount from buf} each 0 1}""")
        for name in ["f", "g", "h", "k", "m"]:
            self.assertEqual(collect_lineage(snap, name + ".v", "upstream")["trace"]["hops"], [], name)
        unknown = collect_lineage(snap, "f.v")["operations"][0]["unknown"]
        self.assertTrue(any("No explicit local SELECT output" in msg for msg in unknown))
