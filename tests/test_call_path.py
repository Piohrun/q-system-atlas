import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.call_path import endpoints, search
from atlas.demo import fixture_git
from atlas.explore import build_explorer
from atlas.repository import AtlasError, git
from atlas.workspace import snapshot
from examples.call_paths.fixture import create


class CallPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.repo = Path(cls.temp.name)/"risk"
        cls.rev = create(cls.repo)
        cls.project = build_explorer(snapshot(cls.repo, cls.rev))

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def route(self, origin, target, **opts):
        def find(name, file):
            return endpoints(self.project, name, file, opts.get("process"))
        start = find(origin, opts.pop("from_file",None))
        end = find(target, opts.pop("to_file",None))
        return search(self.project, start, end, **opts)

    def test_directed_diamond_ties_and_exact_raw_source(self):
        r=self.route(".risk.approve",".shared.finish",process="risk")
        self.assertEqual(r["status"],"source path found")
        self.assertTrue(r["alternative_shortest"])
        self.assertEqual([h["callee"]["name"] for h in r["hops"]],[".risk.left",".shared.finish"])
        for h in r["hops"]:
            s=h["site"]
            raw=git(self.repo,"cat-file","blob",s["blob"]).split(b"\n")[s["line"]-1]
            self.assertEqual(raw[s["column"]-1:s["end_column"]-1].decode(),h["callee"]["name"])
        self.assertEqual(self.route(".shared.finish",".risk.approve",process="risk")["status"],"no supported source path")
        same=self.route(".risk.approve",".risk.approve")
        self.assertEqual((same["status"],same["hops"],same["visited"]),("same definition",[],1))

    def test_cycle_guard_and_unknown_bounds(self):
        r=self.route(".risk.maybe",".shared.finish",process="risk")
        self.assertEqual(r["hops"][0]["guards"][0]["expression"],"order>0")
        r=self.route(".risk.never",".shared.finish",process="risk")
        self.assertEqual((r["status"],r["gaps"][0]["reason"]),("no supported source path","inactive literal branch"))
        r=self.route(".risk.approve",".shared.finish",depth=1)
        self.assertEqual((r["status"],r["limits"]),("search limit reached",["depth limit"]))
        self.assertIn("visit limit",self.route(".risk.approve",".shared.finish",visits=1)["limits"])
        cycle=self.route(".risk.approve",".risk.tableCall",process="risk")
        self.assertLessEqual(cycle["visited"],4)
        with self.assertRaises(AtlasError): self.route(".risk.approve",".shared.finish",depth=1000)

    def test_competing_paths_and_dynamic_or_data_boundaries(self):
        with self.assertRaisesRegex(AtlasError,"Choose its source file"):
            self.route(".risk.amb",".fees.rate",process="risk")
        r=self.route(".risk.amb",".fees.rate",process="risk",to_file="fee-b.q")
        self.assertEqual(r["status"],"no supported source path")
        self.assertEqual({n["path"] for n in r["gaps"][0]["candidates"]},{"fee-a.q","fee-b.q"})
        for origin,reason in (("choose","unresolved-apply-or-index"),("tableCall","declared table binding"), ("dataCall","declared data binding"),
                              ("dynamic","unresolved-value"), ("defer","projection constructed at this site"),
                              ("query","qSQL column or binding"),("rebound","competing or runtime binding")):
            r=self.route(".risk."+origin,".shared.finish",process="risk")
            self.assertIn(reason,[g["reason"] for g in r["gaps"]],r)
        self.assertEqual(self.route(".risk.rebound",".limits.amount")["status"],"endpoint binding uncertain")

    def test_process_never_switches_through_shared_node(self):
        r=self.route(".risk.gateway",".archive.write")
        self.assertEqual(r["status"],"no shared declared process or unassigned source file")
        r=self.route(".risk.gateway",".shared.finish",process="risk")
        self.assertIn("target outside selected scope",[g["reason"] for g in r["gaps"]])
        with self.assertRaisesRegex(AtlasError,"Choose one shared process"): self.route(".shared.route",".shared.finish")

    def test_declared_load_plan_selects_exact_source(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)/"ctx"
            create_commit = fixture_git(repo)
            for file, code in (("a.q",".plan.rate:{x+1}"),("b.q",".plan.rate:{x+2}"),
                               ("entry.q","\\l a.q\n\\l b.q\n.plan.values:1 2 3\n.plan.request:{.plan.rate x}\n.plan.at:{.plan.values[x]}")):
                (repo/file).write_text(code+"\n")
            (repo/".qatlas.json").write_text(json.dumps({"schema_version":1,"processes":{"P":["*.q"]},
                                                         "load_contexts":{"P":{"entrypoint":"entry.q"}}}))
            create_commit("add",".")
            create_commit("commit","-qm","Model an ordered load of two implementations")
            p = build_explorer(snapshot(repo,"HEAD"))
            self.assertTrue(p["load_contexts"]["P"]["complete"])
            def run(start,end_file):
                return search(p,endpoints(p,start,"entry.q","P"),endpoints(p,".plan.rate",end_file,"P"),process="P")
            correct=run(".plan.request","b.q")
            self.assertEqual(correct["hops"][0]["basis"],"declared source target")
            self.assertEqual(run(".plan.request","a.q")["status"],"endpoint binding uncertain")
            self.assertIn("declared data binding",[g["reason"] for g in run(".plan.at","b.q")["gaps"]])


    def test_index_and_examined_site_bounds_are_explicit(self):
        from unittest.mock import patch
        with patch("atlas.call_path.MAX_INDEX_ROWS", 1):
            p = build_explorer(snapshot(self.repo, self.rev))
            r = search(p, endpoints(p, ".risk.approve", None, "risk"), endpoints(p, ".shared.finish", None, "risk"), process="risk")
            self.assertIn("source index row limit",r["limits"])
            self.assertEqual(r["status"],"incomplete index")
        with patch("atlas.call_path.MAX_STEPS",1):
            result=self.route(".risk.approve",".shared.finish",process="risk")
            self.assertEqual(result["limits"],["examined site limit"])
            self.assertEqual(result["examined_sites"],1)

    def test_byte_column_after_multibyte_text(self):
        route = self.route(".risk.utf", ".shared.finish", process="risk")
        site = route["hops"][0]["site"]
        raw = git(self.repo, "cat-file", "blob", site["blob"]).split(b"\n")[site["line"]-1]
        self.assertEqual(raw.index(b".shared.finish")+1, site["column"])
        self.assertNotEqual(raw.decode().index(".shared.finish")+1, site["column"])
