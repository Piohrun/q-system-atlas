import unittest
from pathlib import Path

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.lineage import collect_lineage, render_lineage_document
from atlas.workspace import grammar


class QueryOutputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiled = grammar()
        cls.lib = compiled.__enter__()
        cls.addClassCleanup(compiled.__exit__, None, None, None)

    def read(self, source):
        result = analyze_file(source.encode(), self.lib)
        self.assertFalse(result["withheld"], result["diagnostics"])
        snap = Snapshot("0"*40, config={"processes": {}})
        for d in result["definitions"]:
            snap.definitions["q.q", d["name"]] = dict(d, path="q.q", processes=[])
        return snap

    def test_flat_fields_and_query_fact_names_agree(self):
        snap = self.read('f:{[]update p:qty,p:px,5 xbar stamp.minute from `.feed}\ng:{[] select n:count i from .feed}')
        f, g = snap.definitions.values()
        self.assertEqual([c["output"] for c in f["lineage"][0]["columns"]], ["p", "p1", "minute"])
        self.assertEqual({r["target"] for r in f["facts"] if r["kind"] == "write-column-by-name"},
                         {".feed.p", ".feed.p1", ".feed.minute"})
        self.assertNotIn(".feed.i", {r["target"] for r in g["facts"]})
        self.assertTrue(any("Unresolved" in note for note in f["lineage"][0]["unknown"]))

    def test_bare_exec_reaches_result_without_inventing_a_field(self):
        snap = self.read('f:{[] exec px from .feed}\ng:{[] .flat:exec p:px from .feed}\nh:{[] .group:exec p:px by desk from .feed}')
        trace = collect_lineage(snap, ".feed.px", "downstream")["trace"]["hops"]
        self.assertEqual([r["output"] for r in trace], ["f", ".flat.p", ".group"])
        self.assertEqual(collect_lineage(snap, "f.px")["operations"], [])
        self.assertEqual(collect_lineage(snap, ".group.p")["operations"], [])
        self.assertIn("exec result", render_lineage_document(collect_lineage(snap, "f")))

    def test_repeated_result_names_and_invalid_group_clash_bound_field_edges(self):
        snap = self.read('f:{[] select px,px1,px from .feed}\ng:{[] select p:qty by p:px from .feed}')
        first, second = snap.definitions.values()
        cols = first["lineage"][0]["columns"]
        self.assertEqual([c["output"] for c in cols], ["px", None, None])
        self.assertEqual([c["projection_label"] for c in cols[1:]], ["px1", "px1"])
        self.assertEqual(second["lineage"][0]["effect"], "version-dependent-invalid-query")
        self.assertEqual(collect_lineage(snap, "f.px1", "upstream")["trace"]["hops"], [])
        self.assertEqual(collect_lineage(snap, "g.p", "upstream")["trace"]["hops"], [])
        self.assertFalse(any(f["kind"] == "column-map-candidate" for f in second["facts"]))

    def test_drop_target_and_virtual_result_name_follow_different_rules(self):
        snap = self.read('f:{[] delete i from `.feed}\ng:{[] select i from .feed}')
        self.assertEqual([d["lineage"][0]["columns"][0]["output"] for d in snap.definitions.values()], ["i", "x"])
