from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.stack_routes import compare
from atlas.stack_samples import build_stack_report, load_stack_report
from atlas.workspace import snapshots
from examples.stack_routes.capture import fixture


HERE = Path(__file__).resolve().parents[1] / "examples/stack_routes"


class StackRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        repo = Path(tmp.name) / "app"
        cls.revisions = fixture(repo)
        cls.snaps = dict(zip(("base","head"), snapshots(repo, list(cls.revisions.values()))))
        cls.digest = sha256((HERE / "workload.json").read_bytes()).hexdigest()
        cls.reports = {s:[load_stack_report(p, snap) for p in sorted((HERE / "recorded").glob(f"route-{s}-*.json"))]
                       for s, snap in cls.snaps.items()}

    def model(self, reports=None):
        return compare(reports or self.reports, self.revisions, self.digest)

    def test_native_route_swap_despite_equal_inclusive_counts(self):
        model = self.model()
        self.assertEqual(model["limitations"], [])
        by_name = {(r["caller"]["name"],r["callee"]["name"]):r for r in model["routes"]}
        self.assertEqual(len(by_name), 6)
        for caller, callee, expected in (("left","a",-50),("left","b",50),("right","a",50),("right","b",-50)):
            pair = by_name[".route."+caller,".route."+callee]
            self.assertEqual(pair["difference_pp"], expected)
            for side in ("base","head"):
                for reading in pair["readings"][side]:
                    self.assertEqual(reading["observed"], 10)
                    self.assertTrue(reading["both_endpoints_verified"])
        for side, series in self.reports.items():
            for run in series:
                self.assertEqual(sorted(f["inclusive"] for f in run["frames"] if f["name"].startswith(".route.")), [5]*4)
        self.assertEqual(self.model({s:list(reversed(rs)) for s,rs in self.reports.items()}), model)

    def test_missing_failed_and_empty_are_distinct(self):
        raw = json.loads((HERE/"recorded/route-base-1.json").read_bytes())
        raw["samples"][0] = {"seq":1, "frames":[]}
        raw["samples"][1] = {"seq":2, "error":"collector reported no target"}
        raw["samples"].pop()
        report = build_stack_report(raw, self.snaps["base"])
        report["artifact"] = self.reports["base"][0]["artifact"]
        model = self.model(dict(self.reports, base=[report,*self.reports["base"][1:]]))
        run = model["runs"]["base"][0]
        self.assertEqual((run["observed"],run["requested"],run["empty"],run["failed"],run["missing"]), (8,10,1,1,1))
        self.assertTrue(all(r["difference_pp"] is None for r in model["routes"]))
        self.assertTrue(any("failed" in s for s in model["limitations"]))

    def test_context_and_insufficient_distinct_runs(self):
        for key, value in (("run_id","route-base-1"),("label","archive"),("interval_ns",123),("producer","different sampler"),
                           ("runtime","different q"),("scenario","different phase order"),("workload_sha256","0"*64),("requested",20)):
            with self.subTest(key=key):
                reports = deepcopy(self.reports)
                reports["head"][0][key] = value
                model = self.model(reports)
                self.assertTrue(model["limitations"])
                self.assertTrue(all(r["difference_pp"] is None for r in model["routes"]))
        model = self.model({s:rs[:3] for s,rs in self.reports.items()})
        self.assertTrue(model["limitations"])
        self.assertEqual(len(model["runs"]["base"]), 3)

    def test_source_mismatch_keeps_names_and_zero_distinct(self):
        raw = json.loads((HERE/"recorded/route-base-1.json").read_bytes())
        for sample in raw["samples"]:
            for frame in sample["frames"]:
                if frame["name"] == ".route.a":
                    frame["text_sha256"] = "0"*64
        report = build_stack_report(raw, self.snaps["base"])
        report["artifact"] = self.reports["base"][0]["artifact"]
        model = self.model(dict(self.reports, base=[report,*self.reports["base"][1:]]))
        pairs = {tuple(r[k]["name"] for k in ("caller","callee")):r for r in model["routes"]}
        a = pairs[".route.left",".route.a"]
        self.assertIsNone(a["difference_pp"])
        self.assertIsNone(a["readings"]["base"][0]["share"])
        self.assertNotIn((".route.left",".sample.spin"), pairs)
        self.assertEqual(pairs[".route.right",".route.b"]["difference_pp"], -50)

    def test_recursive_adjacency_counts_once_and_unmapped_frame_breaks_path(self):
        raw = json.loads((HERE/"recorded/route-base-1.json").read_bytes())
        spin = next(f for f in raw["samples"][0]["frames"] if f["name"] == ".sample.spin")
        left = next(f for f in raw["samples"][0]["frames"] if f["name"] == ".route.left")
        raw.update(requested=1, samples=[dict(seq=1, frames=[left, dict(spin,name=""), spin,spin,spin])])
        report = build_stack_report(raw, self.snaps["base"])
        report["artifact"] = self.reports["base"][0]["artifact"]
        model = self.model({"base":[report], "head":[]})
        route, = model["routes"]
        self.assertEqual([route[k]["name"] for k in ("caller","callee")], [".sample.spin"]*2)
        self.assertEqual(route["readings"]["base"][0]["adjacent"], 1)
