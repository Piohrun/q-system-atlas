import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from atlas.repository import AtlasError
from atlas.store_observed import collect, lookup_observed, persist
from atlas.workspace import snapshot
from examples.foreign_keys import replay


class StoredLookups(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work = Path(tmp.name)
        cls.repo = cls.work / "repo"
        rev = replay.project(cls.repo)
        cls.snap = snapshot(cls.repo, rev)
        cls.native = replay.HERE / "recorded/synthetic-intraday.json"

    def connection(self):
        db = sqlite3.connect(":memory:")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("CREATE TABLE atlas_snapshots(snapshot_id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO atlas_snapshots VALUES ('snap')")
        db.commit()
        self.addCleanup(db.close)
        return db

    def attach(self, db, path):
        meta, rows = collect(self.snap, self.repo, lookup_observation=path)
        return persist(db, "snap", meta, rows)

    def test_detached_terms_and_matching_byte_receipt(self):
        db = self.connection()
        self.assertTrue(self.attach(db, self.native))
        self.assertFalse(self.attach(db, self.native))
        rows = lookup_observed(db, "snap", "fkPeopleA.desk")
        self.assertGreater(rows["total"], 0)
        attachment, = rows["attachments"]
        self.assertEqual(attachment["receipts"]["lookup_observation"]["bytes"], self.native.stat().st_size)
        for r in rows["rows"]:
            self.assertEqual(r["basis"], "observed agreement")
            self.assertEqual(r["details"]["terminal"]["table"], "fkPeopleA")
            self.assertEqual(r["site"]["blob"], self.snap.blobs["src/app.q"])
        self.assertEqual(lookup_observed(db,"snap",".fk.desk",process="different-instance")["total"], 0)
        other = lookup_observed(db,"snap","synthetic-intraday")
        self.assertTrue(any(r["basis"] == "withheld" for r in other["rows"]))

    def test_conflicting_claims_roll_back_across_attachments(self):
        db = self.connection()
        doc = json.loads(self.native.read_bytes())
        fn = self.work / "part.json"
        def part(windows, **changes):
            fn.write_text(json.dumps(dict(doc,windows=windows,**changes)))
            return self.attach(db, fn)
        self.assertTrue(part([doc["windows"][2]]))
        self.assertTrue(part([doc["windows"][0]]))
        self.assertEqual(lookup_observed(db,"snap",doc["run_id"])["total"], 2)
        changed = json.loads(json.dumps(doc["windows"][0]))
        changed["query"]["comparison"]["matching"] = 0
        with self.assertRaisesRegex(AtlasError, "Conflicting foreign-key"):
            part([changed])
        with self.assertRaisesRegex(AtlasError, "Conflicting process role"):
            part([doc["windows"][2]], workload_sha256="1" * 64)
        clash = json.loads(json.dumps(doc["windows"][1]))
        time = clash["after"]["utc"]
        for key in ("before","query","after"):
            clash[key]["window"] = 99
            clash[key]["utc"] = time
        with self.assertRaisesRegex(AtlasError, "overlaps or is out of order"):
            part([doc["windows"][1],clash])
        self.assertEqual(lookup_observed(db,"snap",doc["run_id"])["total"], 2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM observed_lookup_windows").fetchone()[0], 2)
