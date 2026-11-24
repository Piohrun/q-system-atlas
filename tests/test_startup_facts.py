import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.demo import fixture_git
from atlas.evidence_store import open_store, store_snapshots
from atlas.explore import build_explorer
from atlas.gaps import inventory
from atlas.index import Snapshot
from atlas.lineage import collect_lineage
from atlas.query_compare import query_changes
from atlas.workspace import grammar, snapshots


class StartupFacts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = grammar()
        cls.lib = compiler.__enter__()
        cls.addClassCleanup(compiler.__exit__, None, None, None)
        cls.source = (Path(__file__).with_name("fixtures") / "startup_sites.q").read_bytes()

    def parse(self, src):
        report = analyze_file(src, self.lib)
        self.assertFalse(report["withheld"], report["diagnostics"])
        return report

    def test_native_cases_by_name_by_value_and_deferred_handlers(self):
        rows = self.parse(self.source)["top_level"]
        def facts(prefix):
            row, = [s for s in rows if s["text"].startswith(prefix)]
            return row.get("startup_facts", [])
        def names(prefix):
            return [f["target"] for f in facts(prefix) if f["kind"] == "write-table-by-name"]
        self.assertEqual(names("via_name"), [".startx.table"])
        for prefix in ("by_value", "stored", "ok:", "onerror", "takepartial", "startupview::"):
            self.assertFalse(names(prefix), prefix)
        guarded, = [f for f in facts("if[enabled;") if f["kind"] == "write-table-by-name"]
        self.assertEqual([(g["form"], g["branch"], g["expression"]) for g in guarded["guards"]], [("if", "true", "enabled")])
        self.assertFalse(names("if[0b;"))
        self.assertEqual([f["kind"] for f in facts("if[0b;")], ["inactive-startup-branch"])
        for prefix in ("ok:", "onerror"):
            self.assertIn("unresolved-trap-handler", [f["kind"] for f in facts(prefix)])
        self.assertIn("unresolved-update-target", [f["kind"] for f in facts("by_value")])
        self.assertIn("replace-binding-by-name", [f["kind"] for f in facts("stored")])
        self.assertIn("unresolved-handle-resource", [f["kind"] for f in facts("if[enabled;")])

    def test_views_own_the_line_and_never_supply_eager_bindings(self):
        src = b"""\\d .desk
v::dep;bad: {x}; ([]id:1 2)
eager ::([]id:1);
xx:1;other:: ([]id:2)
f:{[]local::4}
"""
        r = self.parse(src)
        view, = [s for s in r["top_level"] if s.get("lazy_view")]
        self.assertEqual(view["lazy_view"], "v")
        self.assertEqual(view["startup_gaps"][0]["kind"], "unresolved-view-evaluation")
        self.assertNotIn(".desk.bad", [d["name"] for d in r["definitions"]])
        declared = {s["table"]: s for s in r["table_shapes"]}
        self.assertEqual(declared["v"]["scope"], "deferred view result")
        self.assertEqual(declared["v"]["guards"][0]["form"], "view")
        self.assertIn(".desk.eager", declared)
        self.assertIn(".desk.other", declared)
        self.assertEqual(r["definitions"][0]["name"], ".desk.f")

    def test_view_queries_and_discarded_literals_remain_deferred(self):
        rows = self.parse(self.source)["top_level"]
        snap = Snapshot("a" * 40, config={"processes": {}})
        snap.top_level["module.q"] = rows
        operations = collect_lineage(snap)["operations"]
        for name, dest in (("qview", "view-result"), ("quietview", "intermediate")):
            operation, = [q for q in operations if q.get("view") == name]
            self.assertEqual((operation["phase"], operation["function"], operation["destination"]["kind"]),
                             ("view-evaluation", name, dest))
        declarations = self.parse(b"v::([]id:1);\nreturned::([]n:4)\n")["table_shapes"]
        self.assertEqual([r["table"] for r in declarations], [None, "returned"])

    def test_indexed_and_dynamic_sites_and_deferred_arguments(self):
        r = self.parse(b"""a:value expr;
b:eval tree;
c:hopen spec;
val:getenv `KDB_HOME;
d:set[`.n;];
e:(`a)!enlist {[x]`.never upsert x};
items[1]:value arg;
out:$[mode;`.one upsert row;mode2;`.two upsert row;`.three upsert row];
""")
        facts = [f for s in r["top_level"] for f in s.get("startup_facts", [])]
        self.assertEqual({f["kind"] for f in facts if f["target"] in {"expr", "tree", "spec", "items[1]", "arg"}},
                         {"unresolved-value", "unresolved-eval", "unresolved-handle-resource", "unresolved-indexed-assignment"})
        writes = {f["target"]: [(g["expression"], g["branch"]) for g in f["guards"]]
                  for f in facts if f["kind"] == "write-table-by-name"}
        self.assertEqual(writes, {".one": [("mode", "true")], ".two": [("mode", "false"), ("mode2", "true")],
                                  ".three": [("mode", "false"), ("mode2", "false")]})
        self.assertFalse(any(f["kind"] == "replace-binding-by-name" for f in facts))
        self.assertTrue(any(f["kind"] == "environment-key-read" and f["target"] == "KDB_HOME" for f in facts))

    def test_revision_gap_explorer_query_and_evidence_store_keep_source_phase(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            git = fixture_git(repo)
            for flag in ("before", "after"):
                (repo / "run.q").write_text(f"if[{flag};`.book upsert row];\nres:value payload;\n")
                git("add", "run.q")
                git("commit", "-qm", flag)
            base, head = snapshots(repo, ["HEAD~", "HEAD"])
            gaps = inventory(head, kind="unresolved-value", phase="startup")["sites"]
            self.assertEqual(inventory(head, kind="unresolved-value", phase="view-evaluation")["sites"], [])
            self.assertEqual([(g["path"], g["name"], g["phase"], g["line"]) for g in gaps],
                             [("run.q", "<top level>", "startup", 2)])
            file, = build_explorer(head)["scripts"]
            self.assertIn("unresolved-value", {s["kind"] for s in file["startup_facts"]})
            change, = [q for q in query_changes(base, head) if q["operation"] == "upsert"]
            self.assertEqual(change["status"], "changed")
            self.assertEqual(change["head"][0]["guards"][0]["expression"], "after")
            with open_store(Path(tmp) / "evidence.sqlite", write=True, create=True) as conn:
                store_snapshots(conn, "test", [head])
                row, = conn.execute("SELECT line, detail FROM atlas_sites WHERE rule='unresolved-value'").fetchall()
                self.assertEqual((row[0], json.loads(row[1])["phase"]), (2, "startup"))
