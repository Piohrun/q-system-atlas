from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, redirect_stderr, redirect_stdout
from copy import copy
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest

from atlas.cli import main
from atlas.demo import fixture_git
from atlas.evidence_store import evidence_document, open_store, select_snapshot, store_snapshots
from atlas.repository import AtlasError
from atlas.workspace import snapshots

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "test/desk"
MANIFEST = {
    "schema_version": 1,
    "processes":{"rdb":["main.q","a.q","b.q"],"hdb":["hdb.q"]},
    "capabilities":{"Calculate margin":[".risk.run"]},
    "catalog":{"Calculate margin":{"owner":"Risk","description":"Reconcile desk margin","aliases":["Intraday value"],"tests":["risk.01"]}},
    "deployment":{"tables":{"rdb":{".feed.trade":{"storage":"fast","service":"intraday"}}}}
}


class StoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "app"
        git = fixture_git(cls.repo)
        for path, text in {"main.q":"/ naïve source\n.risk.run:{[x] .risk.scale[x]}\n.feed.trade:([]qty:1 2)\n"
                              ".risk.out:select gross:qty*2 from .feed.trade\n",
                           "a.q":".risk.scale:{x+1}\n","b.q":".risk.scale:{x+2}\n","hdb.q":".risk.scale:{x+3}\n"}.items():
            (cls.repo / path).write_text(text)
        (cls.repo / ".qatlas.json").write_text(json.dumps(MANIFEST))
        git("add",".")
        git("commit","-qm","Source evidence")
        base = git("rev-parse","HEAD")
        (cls.repo/"a.q").write_text("/ shifted definition\n.risk.scale:{x+10}\n")
        git("add","a.q")
        git("commit","-qm","Change one possible target")
        head = git("rev-parse","HEAD")
        cls.base, cls.head = snapshots(cls.repo,[base,head])
        cls.store = Path(tmp.name) / "index.sqlite"
        with open_store(cls.store,write=True,create=True) as db:
            store_snapshots(db,PROJECT,[cls.base,cls.head])

    def test_multiple_candidates_source_spans_declared_provenance_and_scope(self):
        with open_store(self.store) as db:
            data = evidence_document(db,PROJECT,self.base.revision,".risk.scale",process="rdb")
            members = [r for r in data["entities"]["rows"] if r["kind"]=="function"]
            self.assertEqual({r["path"] for r in members},{"a.q","b.q"})
            edges = [r for r in data["relationships"]["rows"] if r["role"]=="possible application"]
            self.assertEqual({r["target_id"] for r in edges},{e["entity_id"] for e in members})
            self.assertEqual({r["source"] for r in edges},{".risk.run"})
            site, = [r for r in data["sites"]["rows"] if r["site_id"]==edges[0]["site_id"]]
            self.assertEqual(site["basis"],"source")
            self.assertEqual((site["path"],site["line"],site["blob"],site["sha256"]),
                             ("main.q",2,self.base.blobs["main.q"],self.base.hashes["main.q"]))
            self.assertEqual((self.repo/"main.q").read_bytes()[site["byte_start"]:site["byte_end"]],b".risk.scale")
            new = evidence_document(db,PROJECT,self.head.revision,".risk.scale",process="rdb")
            self.assertEqual({r["entity_id"] for r in members},{r["entity_id"] for r in new["entities"]["rows"]})
            q = evidence_document(db,PROJECT,self.base.revision,".feed.trade")
            self.assertIn("declared storage", {r["role"] for r in q["relationships"]["rows"]})
            self.assertIn("query input binding", {r["role"] for r in q["relationships"]["rows"]})
            for r in q["sites"]["rows"]:
                if r["basis"]=="declared":
                    self.assertEqual(r["blob"],self.base.manifest_blob)
                    self.assertTrue(r["detail"]["pointer"].startswith("/deployment/"))
            self.assertIn("literal column declaration",{r["rule"] for r in evidence_document(
                db,PROJECT,self.base.revision,".feed.trade.qty")["sites"]["rows"]})

    def test_authored_search_exact_ids_and_paging(self):
        with open_store(self.store) as db:
            def lookup(term, **kwargs):
                return evidence_document(db,PROJECT,self.head.revision,term,**kwargs)
            exact = lookup("INTRADAY VALUE")
            eid = exact["entities"]["rows"][0]["entity_id"]
            self.assertEqual([r["name"] for r in lookup(eid)["entities"]["rows"]],["Calculate margin"])
            self.assertEqual(lookup("desk margin",search=True)["entities"]["total"],1)
            self.assertEqual(lookup("%",search=True)["entities"]["total"],0)
            self.assertEqual({r["target"] for r in exact["relationships"]["rows"]},{".risk.run","risk.01"})
            page1 = lookup(".risk.scale",limit=1)
            page2 = lookup(".risk.scale",limit=1,offset=1)
            self.assertEqual(page1["entities"]["total"],3)
            self.assertNotEqual(page1["entities"]["rows"],page2["entities"]["rows"])
            self.assertEqual(lookup(".risk.scale",offset=999)["entities"],{"total":3,"rows":[]})
            for bad in (self.head.revision[:8],"HEAD"):
                with self.assertRaisesRegex(AtlasError,"full"):
                    select_snapshot(db,PROJECT,bad)
            with self.assertRaisesRegex(AtlasError,"No indexed"):
                select_snapshot(db,"wrong",self.head.revision)

    def test_optional_rules_preserve_competing_snapshots_and_atomic_failure(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "versions.sqlite"
            other = copy(self.head)
            other.analyzer = dict(self.head.analyzer,rules_sha256="f"*64)
            with open_store(path,write=True,create=True) as db:
                def broken():
                    yield self.head
                    raise ValueError("analysis interrupted")
                with self.assertRaisesRegex(ValueError,"interrupted"):
                    store_snapshots(db,PROJECT,broken())
                self.assertEqual(db.execute("select count(*) from atlas_snapshots").fetchone()[0],0)
                store_snapshots(db,PROJECT,[self.head,other,self.head])
                with self.assertRaisesRegex(AtlasError,"Multiple analyzers"):
                    select_snapshot(db,PROJECT,self.head.revision)
                self.assertEqual(select_snapshot(db,PROJECT,self.head.revision,"f"*64)["rules"],"f"*64)
                self.assertEqual(db.execute("select count(*) from atlas_snapshots").fetchone()[0],2)

    def test_unrelated_and_corrupt_artifacts_remain_unchanged(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            cases = [tmp/"empty",tmp/"json",tmp/"cache",tmp/"broken"]
            cases[0].touch()
            cases[1].write_text('{"original":true}')
            with closing(sqlite3.connect(cases[2])) as db:
                db.execute("create table qatlas_parse (data text)")
            shutil.copyfile(self.store,cases[3])
            with closing(sqlite3.connect(cases[3])) as db:
                db.execute("drop index atlas_rel_sites")
            for path in cases:
                before=sha256(path.read_bytes()).digest()
                with self.subTest(path=path),self.assertRaises(AtlasError):
                    with open_store(path,write=True,create=True):
                        self.fail("Invalid artifact accepted")
                self.assertEqual(sha256(path.read_bytes()).digest(),before)
            with self.assertRaises(AtlasError):
                with open_store(tmp/"absent"):
                    self.fail("Created a database during lookup")
            self.assertFalse((tmp/"absent").exists())

    def test_concurrent_publish_and_repeat_are_idempotent(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"parallel.sqlite"
            start = Barrier(2)
            def write(snap):
                start.wait()
                with open_store(path,write=True,create=True) as db:
                    return store_snapshots(db,PROJECT,[snap])
            with ThreadPoolExecutor(2) as workers:
                futures=[workers.submit(write,snap) for snap in (self.base,self.head)]
                for f in futures:
                    self.assertEqual(len(f.result()),1)
            with open_store(path,write=True) as db:
                before=evidence_document(db,PROJECT,self.head.revision,".risk.scale")
                store_snapshots(db,PROJECT,[self.head])
                self.assertEqual(before,evidence_document(db,PROJECT,self.head.revision,".risk.scale"))
                self.assertEqual(db.execute("select count(*) from atlas_snapshots").fetchone()[0],2)

    def test_read_query_without_git_parser_or_working_tree(self):
        with TemporaryDirectory() as tmp:
            standalone=Path(tmp)/"evidence.sqlite"
            shutil.copyfile(self.store,standalone)
            before=sha256(standalone.read_bytes()).hexdigest()
            cmd=[sys.executable,str(ROOT/"qatlas"),"evidence","Intraday value","--project",PROJECT,
                 "--revision",self.head.revision,"--store",str(standalone),"--format","json"]
            env=dict(os.environ,PATH="")
            first=subprocess.check_output(cmd,cwd=tmp,env=env)
            self.assertEqual(first,subprocess.check_output(cmd,cwd=tmp,env=env))
            self.assertEqual(json.loads(first)["entities"]["rows"][0]["name"],"Calculate margin")
            self.assertEqual(sha256(standalone.read_bytes()).hexdigest(),before)
            with open_store(standalone) as db:
                with self.assertRaises(sqlite3.OperationalError):
                    db.execute("DELETE FROM atlas_sites")

    def test_index_rejects_ambiguous_git_ref_and_unrelated_existing_cache(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            git = fixture_git(repo)
            (repo / "a.q").write_text("f:{x+1}\n")
            git("add", ".")
            git("commit", "-qm", "fixture")
            git("tag", "pilot")
            git("branch", "pilot")
            store, cache = root/"store", root/"cache"
            common = ["index","--repo",str(repo),"--project",PROJECT,"--store",str(store)]
            with redirect_stderr(StringIO()) as err:
                self.assertEqual(main(common+["--ref","pilot"]),1)
            self.assertIn("Ambiguous Git ref",err.getvalue())
            self.assertFalse(store.exists())
            with closing(sqlite3.connect(cache)) as db:
                db.execute("create table unrelated(value)")
            before = cache.read_bytes()
            with redirect_stderr(StringIO()) as err:
                self.assertEqual(main(common+["--cache",str(cache)]),1)
            self.assertIn("not an Atlas parse cache",err.getvalue())
            self.assertEqual(cache.read_bytes(),before)
            self.assertFalse(store.exists())
            with redirect_stdout(StringIO()):
                self.assertEqual(main(common+["--ref","refs/tags/pilot"]),0)

    def test_index_cli_two_refs_and_cache_collision(self):
        with TemporaryDirectory() as tmp:
            store=Path(tmp)/"evidence.sqlite"
            args=["index","--repo",str(self.repo),"--ref",self.base.revision,"--ref",self.head.revision,
                  "--project",PROJECT,"--store",str(store)]
            with redirect_stdout(StringIO()) as stdout:
                self.assertEqual(main(args),0)
            self.assertEqual(len(json.loads(stdout.getvalue())["indexed"]),2)
            before = store.read_bytes()
            with open(os.devnull,"w") as err:
                with redirect_stderr(err):
                    self.assertEqual(main(args+["--cache",str(store)]),1)
            self.assertEqual(store.read_bytes(),before)
