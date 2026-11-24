from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.evidence_store import open_store, store_snapshots
from atlas.repository import AtlasError
from atlas.stack_routes import compare
from atlas.stack_routes_view import render
from atlas.stack_samples import load_stack_report
from atlas.store_observed import collect, persist
from atlas.stored_stack_routes import from_store
from atlas.workspace import snapshots
from examples.stack_routes.capture import fixture


HERE = Path(__file__).resolve().parents[1] / "examples/stack_routes"


class StoredStackRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "app"
        cls.revs = fixture(cls.repo)
        cls.snaps = dict(zip(cls.revs, snapshots(cls.repo, list(cls.revs.values()))))
        cls.workload = sha256((HERE / "workload.json").read_bytes()).hexdigest()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "evidence.sqlite"
        with open_store(self.db, write=True, create=True) as conn:
            ids = store_snapshots(conn, "desk", self.snaps.values())
        self.ids = {r["revision"]:r["snapshot_id"] for r in ids}
        self.raw = {s:[] for s in self.revs}

    def add(self, side, path):
        snap = self.snaps[side]
        attachment, rows = collect(snap, self.repo, stack_samples=path)
        with open_store(self.db, write=True) as conn:
            created = persist(conn, self.ids[snap.revision], attachment, rows)
        if created:
            self.raw[side].append(load_stack_report(path, snap))

    def add_series(self, mutate=None):
        for side in self.revs:
            for path in sorted((HERE / "recorded").glob(f"route-{side}-*.json")):
                if mutate and path.stem == "route-base-1":
                    raw = json.loads(path.read_bytes())
                    mutate(raw)
                    path = self.root / "modified.json"
                    path.write_text(json.dumps(raw), encoding="utf-8")
                self.add(side, path)

    def read(self, **kwargs):
        return from_store(self.db, "desk", self.revs["base"], self.revs["head"], self.workload, **kwargs)

    def assert_same_as_raw(self):
        document = self.read()
        document.pop("store_selection")
        self.assertEqual(document, compare(self.raw, self.revs, self.workload))
        return document

    def test_all_receipts_and_all_pair_details_match_raw_captures(self):
        self.add_series()
        model = self.assert_same_as_raw()
        self.assertEqual(sorted(r["difference_pp"] for r in model["routes"]), [-50,-50,0,0,50,50])
        self.assertEqual([len(series) for series in self.read(role="route worker")["runs"].values()], [5,5])
        wrong = self.read(role="other")
        self.assertEqual(wrong["store_selection"]["excluded"], {s:{"different role":5} for s in self.revs})
        self.assertIn("5 captures outside", render(wrong))

    def test_failed_empty_missing_and_unmatched_frame_roundtrip(self):
        def mutate(raw):
            raw["samples"].pop()
            raw["samples"][0] = dict(seq=1, error="sample failed")
            raw["samples"][1] = dict(seq=2, frames=[])
            for sample in raw["samples"][2:]:
                for frame in sample["frames"]:
                    if frame["name"] == ".route.a":
                        frame["text_sha256"] = "0"*64
        self.add_series(mutate)
        model = self.assert_same_as_raw()
        run = model["runs"]["base"][0]
        self.assertEqual((run["failed"],run["empty"],run["missing"],run["observed"]), (1,1,1,8))
        self.assertTrue(all(r["difference_pp"] is None for r in model["routes"]))

    def test_duplicate_id_or_changed_request_withholds_differences(self):
        def mutate(raw):
            raw.update(run_id="route-head-1", requested=11)
        self.add_series(mutate)
        model = self.assert_same_as_raw()
        self.assertTrue(any("more than once" in s for s in model["limitations"]))
        self.assertTrue(any("requested sample count" in s for s in model["limitations"]))
        self.assertTrue(all(r["difference_pp"] is None for r in model["routes"]))

    def test_workload_selection_tracks_unknown_and_explicit_mismatch(self):
        def mutate(raw):
            del raw["workload_sha256"]
        self.add_series(mutate)
        raw = json.loads((HERE / "recorded/route-head-1.json").read_bytes())
        raw.update(workload_sha256="f"*64)
        path = self.root / "different.json"
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.add("head", path)
        model = self.read()
        self.assertEqual(model["store_selection"]["excluded"], {"base":{"unknown workload":1}, "head":{"different workload":1}})
        self.assertTrue(any("belong to this cohort" in s for s in model["limitations"]))
        self.assertTrue(all(r["difference_pp"] is None for r in model["routes"]))
        with self.assertRaisesRegex(AtlasError, "SHA-256"):
            from_store(self.db, "desk", *self.revs.values(), "xyz")

    def test_positive_frames_do_not_supply_missing_legacy_adjacency(self):
        self.add_series()
        with open_store(self.db, write=True) as conn:
            sid = self.ids[self.revs["base"]]
            for aid, summary in conn.execute("SELECT attachment_id,summary FROM observed_artifacts WHERE snapshot_id=?", (sid,)).fetchall():
                value = json.loads(summary)
                value.pop("stack_routes_version")
                value.pop("label")
                conn.execute("UPDATE observed_artifacts SET summary=? WHERE snapshot_id=? AND attachment_id=?",
                             (json.dumps(value), sid, aid))
                rows = conn.execute("SELECT ordinal,row_json FROM observed_rows WHERE snapshot_id=? AND attachment_id=?", (sid,aid))
                for ordinal, record in rows.fetchall():
                    if json.loads(record)["kind"] == "sampled call":
                        for table in ("observed_terms", "observed_rows"):
                            conn.execute(f"DELETE FROM {table} WHERE snapshot_id=? AND attachment_id=? AND ordinal=?", (sid,aid,ordinal))
            conn.commit()
        model = self.read()
        self.assertTrue(all(r["median_share"]["base"] is None for r in model["routes"]))
        for row in model["routes"]:
            self.assertTrue(all(r["adjacent"] is None and r["share"] is None for r in row["readings"]["base"]))
        self.assertEqual(len(model["runs"]["base"]), 5)
        self.assertIn("role unknown", render(model))
        self.assertIn("unknown/10 snapshots", render(model))
        scoped = self.read(role="route worker")
        self.assertEqual(scoped["store_selection"]["excluded"]["base"], {"unknown role":5})
