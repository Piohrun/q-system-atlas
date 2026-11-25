"""Structural comparisons through the real Git snapshot/indexing path."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atlas.demo import fixture_git
from atlas.map_delta import compare
from atlas.workspace import snapshots


def row(result, name, kind="process"):
    return next(scope for scope in result["scopes"] if (scope["scope_kind"], scope["name"]) == (kind, name))


class MapDeltaTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = Path(folder.name, "repo")
        self.git = fixture_git(self.repo)

    def commit(self, files):
        for path, content in files.items():
            dest = self.repo / path
            if content is None:
                dest.unlink()
            else:
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_text(content, encoding="utf-8")
        self.git("add", ".")
        self.git("commit", "-qm", "snapshot")
        return self.git("rev-parse", "HEAD")

    def test_location_multiplicity_and_math_do_not_change_structure(self):
        body = ".calc.price:{[x].calc.adjust[x]*2}\n"
        base = self.commit({"index.q": body, "math.q": ".calc.adjust:{x+1}\n", ".qatlas.json":
                            json.dumps({"schema_version": 1, "processes": {"RDB": ["*.q"]}})})
        layout = self.commit({"index.q": "/ moved\n\n" + body})
        formula = self.commit({"index.q": body.replace("*2", "*4")})
        twice = self.commit({"index.q": ".calc.price:{[x].calc.adjust[x]+.calc.adjust[x]}\n"})
        other = self.commit({"index.q": ".calc.price:{[x]x+2}\n"})
        old, moved, recalculated, repeated, removed = snapshots(self.repo, [base, layout, formula, twice, other])
        for snap in (moved, recalculated, repeated):
            result = compare(old, snap)
            self.assertEqual(result["topology_sha256"]["base"], result["topology_sha256"]["head"])
            self.assertEqual(result["summary"]["added"] + result["summary"]["removed"], 0)
        data = row(compare(moved, removed), "RDB")
        edge = next(e for e in data["removed"] if e["kind"] == "possible call")
        self.assertEqual((edge["source"], edge["target"], edge["target_path"]), (".calc.price", ".calc.adjust", "math.q"))
        self.assertEqual([(s["side"], s["path"], s["line"]) for s in edge["sites"]], [("base", "index.q", 3)])

    def test_qsql_write_and_field_mapping_use_source_scopes(self):
        s = ".book.price:{[]update px:2*px from trade}\n"
        q = ".book.view:{[]select net:px from trade}\n"
        a = self.commit({"desk.q": s + q})
        b = self.commit({"desk.q": s.replace("from trade","from `trade") + q.replace("net:px", "gross:px")})
        before, after = snapshots(self.repo, [a, b])
        scope = row(compare(before, after), "desk.q", "file")
        self.assertTrue(any(e["kind"] == "write-column-by-name" and e["target"] == "trade.px"
                            and e["resolution"] == "invocation-namespace" for e in scope["added"]))
        added = next(e for e in scope["added"] if e["kind"] == "lineage value" and e["via"] == ".book.view")
        dropped = next(e for e in scope["removed"] if e["kind"] == "lineage value" and e["via"] == ".book.view")
        self.assertEqual((added["source"], added["target"], dropped["target"]), ("trade.px", ".book.view.gross", ".book.view.net"))
        self.assertEqual(added["sites"][0]["side"], "head")

    def test_declared_load_puts_library_lineage_in_the_process_map(self):
        config = {"schema_version": 1, "processes": {"Book": ["main.q"]},
                  "load_contexts": {"Book": {"entrypoint": "main.q"}}}
        a = self.commit({"main.q": "\\l lib.q\n", "lib.q": ".book.f:{select px from trade}\n",
                         ".qatlas.json": json.dumps(config)})
        b = self.commit({"lib.q": ".book.f:{select ask from quote}\n"})
        before, after = snapshots(self.repo, [a, b])
        book = row(compare(before, after), "Book")
        self.assertNotEqual(book["base"]["sha256"], book["head"]["sha256"])
        self.assertTrue(any(e["kind"] == "lineage value" and e["source"] == "quote.ask"
                            and e["sites"][0]["path"] == "lib.q" for e in book["added"]))
        self.assertTrue(any(e["kind"] == "lineage value" and e["source"] == "trade.px" for e in book["removed"]))

    def test_declarations_loads_and_capabilities(self):
        def cfg(callee):
            return json.dumps({"schema_version": 1, "processes": {"T": ["t.q"], "R": ["r.q"], "H": ["h.q"]},
                               "capabilities": {"Book prices": [callee]}, "deployment": {"ipc_aliases": {"T": {".wire": callee}}}})
        a = self.commit({"t.q": "\\l r.q\n", "r.q":"R:{x}\n", "h.q":"H:{x}\n", ".qatlas.json":cfg("R")})
        b = self.commit({"t.q": "\\l h.q\n", ".qatlas.json":cfg("H")})
        before, after = snapshots(self.repo,[a,b])
        result = compare(before,after)
        for direction, target in (("removed","R"),("added","H")):
            edges = row(result, "T")[direction]
            self.assertTrue(any(e["kind"] == "possible script load" and e["target"] == target.lower()+".q" for e in edges))
            alias = next(e for e in edges if e["kind"] == "declares peer")
            self.assertEqual((alias["source"],alias["target"],alias["sites"][0]["pointer"]), (".wire",target,"/deployment/ipc_aliases/T/.wire"))
            self.assertTrue(any(e["kind"]=="includes function" and e["target"]==target for e in row(result,target)[direction]))

    def test_withheld_counterpart_and_unrelated_verified_edit(self):
        a = self.commit({"lib.q":".lib.fn:{x+1}\n.lib.table:([]x:`int$());\n", "app.q":".app.do:{.lib.fn[x]}\n",
                         ".qatlas.json":json.dumps({"schema_version":1,"processes":{"P":["*.q"]}})})
        b = self.commit({"lib.q":".lib.fn:{x+\n", "added.q":".new.f:{x}\n"})
        before, after = snapshots(self.repo,[a,b])
        scope = row(compare(before,after),"P")
        self.assertIn("lib.q",after.unavailable)
        self.assertTrue(any(e["kind"]=="possible call" and e["direction"]=="removed" for e in scope["uncertain"]))
        self.assertEqual(scope["removed"],[])
        self.assertTrue(any(e["target"]==".new.f" for e in scope["added"]))
        self.assertEqual(scope["head"]["gap_counts"]["withheld-source"],1)

    def test_startup_order_changes_the_selected_callee_without_changing_its_body(self):
        from examples.load_context.check import create_fixture

        with TemporaryDirectory() as tmp:
            p = Path(tmp, "launch")
            a, b = create_fixture(p)
            scopes = compare(*snapshots(p, [a, b]))
        night = row(scopes, "Night")
        candidates = [(e["source"], e["target_path"]) for e in night["added"]
                      if e["kind"] == "application after declared startup"]
        self.assertEqual(candidates, [(".night.quote", "rules/common.q")])
        self.assertEqual(row(scopes, "Day")["counts"]["added"], 0)

    def test_persisting_dynamic_load_and_edge_budget(self):
        a = self.commit({"a.q":'system "l ",getenv "SCRIPT"\n.a.f:{x+1}\n'})
        b = self.commit({"a.q":'system "l ",getenv "OTHER"\n.a.f:{x+2}\n.b.f:{x}\n'})
        before, after = snapshots(self.repo,[a,b])
        with patch("atlas.map_delta.MAX_EDGES",1):
            result = compare(before,after)
            scope = row(result,"a.q","file")
            self.assertIn("unresolved-load",scope["base"]["gap_counts"])
            self.assertIn("unresolved-load",scope["head"]["gap_counts"])
            self.assertTrue(scope["head"]["limited"])
            self.assertIsNone(result["topology_sha256"]["head"])
            self.assertIsNone(scope["head"]["sha256"])
            self.assertEqual(scope["status"], "uncertain")

    def test_declared_interface_mapping_ignores_artifact_bytes(self):
        cfg = {"schema_version":1,"processes":{"T":["t.q"],"R":["r.q"],"H":["h.q"]}}
        a = self.commit({"t.q":".t.fn:{x}\n", ".qatlas.json": json.dumps(cfg)})
        before, after = snapshots(self.repo,[a,a])
        # This unit isolates normalization from manifest validation and blob hashing.
        before.config["release_inputs"]={"T":{"contracts":{"trades":{"path":"v1.csv","consumers":["R"]}}}}
        after.config["release_inputs"]={"T":{"contracts":{"trades":{"path":"v2.csv","consumers":["R"]}}}}
        self.assertEqual(compare(before,after)["summary"]["changed_scopes"],0)
        after.config["release_inputs"]["T"]["contracts"]["trades"]["consumers"]=["H"]
        result = compare(before,after)
        self.assertTrue(any(e["source_owner"]=="T" and e["target"]=="R" for e in row(result,"R")["removed"]))
        self.assertTrue(any(e["source_owner"]=="T" and e["target"]=="H" for e in row(result,"H")["added"]))


if __name__ == "__main__":
    unittest.main()
