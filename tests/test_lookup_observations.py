from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import unittest

from atlas.lineage import collect_lineage
from atlas.lookup_observations import read_capture, reports
from atlas.repository import AtlasError
from atlas.workspace import snapshot
from examples.foreign_keys import replay


class LookupObservationsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.repo = cls.work / "repo"
        rev = replay.project(cls.repo)
        cls.snap = snapshot(cls.repo, rev)
        cls.path = replay.HERE / "recorded/synthetic-intraday.json"
        cls.restart = replay.HERE / "recorded/synthetic-restart.json"
        cls.data = json.loads(cls.path.read_bytes())

    def read(self, changed):
        path = self.work / "changed.json"
        path.write_text(json.dumps(changed))
        return read_capture(path, self.snap)

    def test_native_longitudinal_processes_and_rejection_controls(self):
        report = read_capture(self.path, self.snap)
        rows = report["windows"]
        self.assertEqual([(r["window"],r["terminal"]["table"],r["terminal"]["field"]) for r in rows if "terminal" in r],
                         [(1,"fkPeopleA","desk"),(2,"fkAreaEast","region"),(6,"fkPeopleB","desk"),(7,"fkAreaWest","region")])
        self.assertEqual([h["key"] for h in rows[1]["hops"]],["id","id"])
        self.assertEqual([h["target"] for h in rows[6]["hops"]],["fkPeopleB","fkAreaWest"])
        self.assertEqual([r["status"] for r in rows[2:5]],["no remote field","no remote field","withheld"])
        self.assertEqual([r["status"] for r in rows[7:]],["withheld"]*4)
        self.assertEqual(rows[8]["comparison"]["matching"],1)
        self.assertEqual(rows[9]["comparison"]["sampled"],0)
        self.assertEqual(rows[10]["comparison"]["lookup"],"null input key")
        narrow = reports([self.path, self.restart],self.snap,"fkPeopleA.desk")
        self.assertNotEqual(narrow[0]["instance"], narrow[1]["instance"])
        self.assertEqual([r["windows"][0]["window"] for r in narrow],[1,1])
        self.assertEqual([r["windows"][0]["comparison"]["matching"] for r in narrow],[2,2])
        self.assertEqual([p["windows"] for p in reports([self.path], self.snap, "unmentioned.target")],[[]])
        with self.assertRaisesRegex(AtlasError, "duplicate"):
            reports([self.path,self.path], self.snap, None)

    def test_disjoint_documents_for_one_process_must_agree_on_scope_and_sequence(self):
        left, right = (deepcopy(self.data) for _ in range(2))
        left["windows"] = left["windows"][:1]
        right["windows"] = right["windows"][1:2]
        paths = [self.work / name for name in ("left.json","right.json")]
        for path, doc in zip(paths,(left,right)):
            path.write_text(json.dumps(doc))
        self.assertEqual(len(reports(paths,self.snap,None)),2)
        collision = right["windows"][0]
        collision["before"]["utc"] = left["windows"][0]["before"]["utc"]
        paths[1].write_text(json.dumps(right))
        with self.assertRaisesRegex(AtlasError,"overlapping windows across captures"):
            reports(paths,self.snap,None)
        right["workload_sha256"] = "a"*64
        paths[1].write_text(json.dumps(right))
        with self.assertRaisesRegex(AtlasError,"conflicting process, workload"):
            reports(paths,self.snap,None)

    def test_no_cross_run_process_window_or_source_matching(self):
        for phase, field, value, reason in [
                ("after","instance","different-process","mismatch"),
                ("before","role","other-role","mismatch"),
                ("query","window",2,"mismatch"),
                ("query","run","different-run","mismatch"),
                ("before","body_sha256","a"*64,"loaded q function digest"),
                ("query","utc","1970.01.01D00:00:00.000000000","out of order"),
                ("site","line",2,"selector location"),
                ("site","column",6,"selector location"),
                ("site","source_sha256","a"*64,"source bytes")]:
            with self.subTest(phase=phase,field=field):
                copy = deepcopy(self.data)
                copy["windows"][0][phase][field] = value
                with self.assertRaisesRegex(AtlasError,reason):
                    self.read(copy)
        wrong = deepcopy(self.data)
        first, second = wrong["windows"][:2]
        second["before"]["utc"] = first["before"]["utc"]
        with self.assertRaisesRegex(AtlasError,"overlapping"):
            self.read(wrong)
        wrong = deepcopy(self.data)
        wrong["revision"] = "0"*40
        with self.assertRaisesRegex(AtlasError,"revision mismatch"):
            self.read(wrong)
        wrong = deepcopy(self.data)
        wrong["collector"]["sha256"] = "0"*64
        with self.assertRaisesRegex(AtlasError,"collector source differs"):
            self.read(wrong)
        wrong = deepcopy(self.data)
        wrong["process"] = "outside-declared-scope"
        with self.assertRaisesRegex(AtlasError,"outside the recorded process scope"):
            self.read(wrong)

    def test_filtered_source_is_withheld_even_with_updated_matching_digests(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "app"
            replay.project(repo)
            source = repo / replay.SOURCE
            original = b"{[]select v:trader.desk from .fk.rows}"
            changed = b"{[]select v:trader.desk from .fk.rows where qty>0}"
            source.write_bytes(source.read_bytes().replace(original, changed))
            subprocess.run(["git", "-C", repo, "-c", "user.name=Atlas fixture", "-c", "user.email=fixture@example.invalid",
                            "-c", "commit.gpgsign=false", "commit", "-qam", "All synthetic rows pass this filter"], check=True)
            snap = snapshot(repo,"HEAD")
            packet = deepcopy(self.data)
            packet["revision"] = snap.revision
            packet["windows"] = packet["windows"][:1]
            row, = packet["windows"]
            row["site"]["source_sha256"] = sha256(source.read_bytes()).hexdigest()
            for stage in ("before","after","query"):
                row[stage]["body_sha256"] = sha256(changed).hexdigest()
            artifact = root / "altered.json"
            artifact.write_text(json.dumps(packet))
            with self.assertRaisesRegex(AtlasError,"direct select observation contract"):
                read_capture(artifact, snap)

    def test_confirmed_rows_require_consistent_types_and_schema(self):
        for field, value in (("actual_type",7),("comparison_type",7),("returned_rows",8),("sampled",1)):
            bad = deepcopy(self.data)
            comparison = bad["windows"][0]["query"]["comparison"]
            comparison[field] = value
            if field=="sampled":
                comparison["matching"] = 1
            row = self.read(bad)["windows"][0]
            self.assertEqual(row["status"],"withheld")
            self.assertNotIn("terminal",row)
        for gap in ("domain", "missing key", "conflicting key type", "unobserved target"):
            packet = deepcopy(self.data)
            row = packet["windows"][0]
            old_hash = row["before"]["schema_sha256"]
            schema = packet["schemas"][old_hash]
            t = {table["name"]:table for table in schema}
            if gap=="domain":
                t[".fk.rows"]["fkeys"]["trader"] = "fkPeopleB"
            elif gap=="missing key":
                t["fkPeopleA"]["keys"] = []
            elif gap=="conflicting key type":
                t["fkPeopleA"]["columns"][0]["t"] = "f"
            else:
                schema.remove(t["fkPeopleA"])
            with self.assertRaisesRegex(AtlasError, "schema content digest mismatch"):
                self.read(packet)
            new_hash=sha256(json.dumps(schema,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()).hexdigest()
            packet["schemas"]={new_hash:schema}
            packet["windows"]=[row]
            row["before"]["schema_sha256"]=row["after"]["schema_sha256"]=new_hash
            parsed, = self.read(packet)["windows"]
            self.assertEqual(parsed["status"],"withheld",gap)
            self.assertNotIn("terminal",parsed)

    def test_result_agreement_does_not_modify_source_lineage_or_exports(self):
        before = collect_lineage(self.snap, ".fk.desk","upstream")
        self.assertEqual(before["operations"][0]["columns"][0]["inputs"],[])
        report = read_capture(self.path,self.snap)
        after = collect_lineage(self.snap, ".fk.desk","upstream")
        self.assertEqual(before,after)
        self.assertNotIn("fkPeopleA.desk", json.dumps(before))
        self.assertIn("fkPeopleA", json.dumps(report["windows"][0]["terminal"]))
