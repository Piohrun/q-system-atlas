from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.eod import sites
from atlas.eod_observation import checkpoint, read_capture, reports, source_index
from atlas.index import Snapshot
from atlas.lineage import collect_lineage
from atlas.workspace import grammar, snapshot
from examples.eod.fixture import fixture, HERE


class EndOfDayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.root = Path(temporary.name)
        cls.refs = fixture(cls.root / "repo")
        cls.snap = snapshot(cls.root / "repo", cls.refs["head"])
        cls.captures = HERE / "recorded/head"
        cls.doc = json.loads((cls.captures / "close.json").read_bytes())

    def read(self, doc, snap=None):
        snap = snap or self.snap
        path = self.root / "input.json"
        path.write_text(json.dumps(doc))
        return read_capture(path, snap, source_index(snap))

    def test_source_is_a_candidate_with_literal_and_open_operands(self):
        source = collect_lineage(self.snap, "deskdomain")
        site, = source["eod_sites"]
        self.assertEqual((site["helper"], site["function"], site["line"], site["column"]),
                         (".Q.dpts", ".eod.close", 1, 15))
        self.assertEqual(site["operands"]["directory"]["address"], "relative")
        self.assertEqual(site["operands"]["table"]["literal"], "trade")
        self.assertEqual(site["source_sha256"], sha256((HERE / "head.q").read_bytes()).hexdigest())
        self.assertEqual(source["operations"], [])
        all_sites = {s["function"]: s for s in sites(self.snap)}
        self.assertEqual(all_sites[".eod.all"]["table_selection"], "runtime root-table selection")
        self.assertEqual(all_sites[".eod.project"]["form"], "partial application")
        self.assertEqual(all_sites[".eod.runtime"]["operands"]["table"]["form"], "runtime expression")

    def test_native_partial_and_preexisting_survivors(self):
        captures = reports(sorted(self.captures.glob("*.json")), self.snap)
        by_name = {r["windows"][0]["site"]["function"]:r["windows"][0] for r in captures}
        error = by_name[".eod.partialFailure"]
        self.assertEqual(error["outcome"], dict(status="error",detail="type"))
        self.assertEqual(set(error["evidence"]["files"]["added"]), {"sym","2025.02.03/trade/px","2025.02.03/trade/sym"})
        self.assertEqual(error["after"]["tables"][0]["status"], "unavailable")
        replace = by_name[".eod.replace"]
        self.assertEqual(replace["evidence"]["previous_column_files_outside_new_schema"], replace["evidence"]["files"]["same_bytes"])
        self.assertEqual([c["name"] for c in replace["after"]["tables"][0]["physical_columns"]], ["sym","px"])
        self.assertEqual({t["table"] for t in by_name[".eod.all"]["after"]["tables"]}, {"trade","quote"})
        closed = by_name[".eod.close"]["after"]["tables"][0]
        self.assertEqual(closed["virtual_columns"], ["date"])
        self.assertEqual({c["enum_domain"] for c in closed["physical_columns"]}, {None,"deskdomain"})

    def test_receipt_binds_source_and_observation_scope(self):
        for field, bad, reason in (("blob","a"*40,"hashes"),("source_sha256","a"*64,"hashes"),("column",1,"one indexed site"),
                                   ("helper",".Q.dpt","one indexed site")):
            doc = deepcopy(self.doc)
            doc["windows"][0]["site"][field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,reason):
                self.read(doc)
        for field, bad, reason in (("process","other-role","scope"),("revision","a"*40,"revision"),("instance","", "instance")):
            doc = deepcopy(self.doc)
            doc[field] = bad
            with self.subTest(field=field), self.assertRaisesRegex(ValueError,reason):
                self.read(doc)
        doc = deepcopy(self.doc)
        doc["root"]["directory"] = "/unrelated"
        with self.assertRaisesRegex(ValueError,"directory operand"):
            self.read(doc)
        doc = deepcopy(self.doc)
        doc["windows"][0]["watch"][0]["table"] = "other"
        with self.assertRaisesRegex(ValueError,"literal source"):
            self.read(doc)
        with self.assertRaisesRegex(ValueError,"unique"):
            reports([self.captures/"close.json"]*2,self.snap)
        first = self.read(self.doc)
        self.assertEqual(first["windows"][0]["site"]["blob"], self.doc["windows"][0]["site"]["blob"])

    def test_readable_table_requires_a_physical_partition(self):
        frame = self.doc["windows"][0]["after"]
        watch = {("2025.02.04","trade")}
        domains = {"deskdomain","sym"}
        def check(method, reason):
            invalid=deepcopy(frame)
            method(invalid)
            with self.assertRaisesRegex(ValueError,reason):
                checkpoint(invalid, watch, domains)
        check(lambda f: f["files"].pop("2025.02.04/trade/.d"), "observed .d")
        check(lambda f: f["files"].pop("2025.02.04/trade/sym"), "observed file")
        check(lambda f: f["tables"][0].update(virtual_columns=["sym"]), "virtual fields")
        check(lambda f: f["files"].update({"other":next(iter(f["files"].values()))}), "outside")
        check(lambda f: f["tables"][0].update(status="absent",reason="claimed absent"), "although its files")
        check(lambda f: f["tables"][0].update(samples=[{"madeUp":7}]), "absent from the recorded schema")

    def test_explicit_passive_and_set_replacements_respect_process_scope(self):
        from atlas.demo import fixture_git
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)/"project"
            git=fixture_git(repo)
            (repo/".qatlas.json").write_text(json.dumps(dict(schema_version=1,processes={"writer":["writer.q","shadow.q"],"other":["other.q"]})))
            (repo/"writer.q").write_text(".save:{[].Q.dpt[`:db;2030.01.01;`trade]};\n")
            (repo/"other.q").write_text(".Q.dpt:([]v:1 2);\n")
            git("add",".")
            git("commit","-qm","Separate process has a different native helper binding")
            same,=sites(snapshot(repo,"HEAD"))
            self.assertNotIn("binding_note",same)
            for change in (".Q.dpt:42;", "\\d .Q\ndpt:42;", "`.Q.dpt set 42;"):
                (repo/"shadow.q").write_text(change+"\n")
                git("add",".")
                git("commit","-qm","Explicitly replace a helper in this writer")
                revised,=sites(snapshot(repo,"HEAD"))
                self.assertEqual(revised["binding_paths"],["shadow.q"],change)
                self.assertIn("replace this helper",revised["binding_note"])

    def test_in_memory_semantic_consumers_can_retain_an_unverified_site(self):
        with grammar() as parser:
            result = analyze_file(b'.Q.dpt[`:db;2040.01.02;`trades]\n',parser)
        partial=Snapshot(self.refs["head"],config={"processes":{}})
        partial.top_level["module.q"]=result["top_level"]
        source, = collect_lineage(partial)["eod_sites"]
        self.assertIsNone(source["blob"])
        self.assertIsNone(source["source_sha256"])
        doc=deepcopy(self.doc)
        doc["windows"][0]["site"]={k:source[k] for k in ("path","helper","line","column","blob","source_sha256")}
        with self.assertRaisesRegex(ValueError,"hashes"):
            self.read(doc,partial)
