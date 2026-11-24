from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.qprof import duration, load, measurements
from atlas.qprof_view import render
from atlas.workspace import snapshot
from examples.qprof.capture import fixture, HERE


class NativeQprofTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp=TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.work=Path(tmp.name)
        cls.repo=cls.work/"repo"
        cls.refs=fixture(cls.repo)
        cls.snaps={side:snapshot(cls.repo,rev) for side,rev in cls.refs.items()}
        cls.base=HERE/"recorded/first/base"

    def read(self, *, rows=None, meta=None, side="base"):
        standard=HERE/"recorded/first"/side
        if rows is None:
            path=standard/"rows.json"
        else:
            path=self.work/"rows.json"
            path.write_text(json.dumps(rows))
        if meta is None:
            metadata=standard/"capture.json"
        else:
            metadata=self.work/"capture.json"
            metadata.write_text(json.dumps(meta))
        return load(path,metadata,repo=self.repo,snap=self.snaps[side])

    def test_per_group_native_counts_two_distinct_elapsed_values_and_locations(self):
        for side in self.refs:
            report=self.read(side=side)
            native=json.loads((HERE/"recorded/first"/side/"rows.json").read_bytes())
            original={ (r["Name"],r["Line"]):r for r in native }
            for row in report["groups"]:
                raw=original[row["name"],row["native_line"]]
                self.assertEqual(raw,row["native"])
                self.assertEqual(row["status"],"source located")
                self.assertEqual(row["count"],raw["Count"])
                self.assertEqual((row["total_ns"],row["own_ns"]),(duration(raw["Total"]),duration(raw["Own"])))
            quote={r["native_line"]:r for r in report["groups"] if r["name"]==".risk.quote"}
            self.assertEqual({i:r["source"]["line"] for i,r in quote.items()},{0:4,3:5,5:8,7:9,9:11,10:12,11:13})
            self.assertEqual([p["column"] for p in quote[5]["source"]["statements"]],[2,27])
            self.assertGreater(quote[5]["total_ns"],quote[5]["own_ns"])
            self.assertEqual(quote[5]["count"],2 if side=="base" else 1)
            self.assertEqual(quote[9]["statement"],quote[10]["statement"])
            self.assertEqual(next(f for f in report["functions"] if f["name"]==".risk.unused")["reported_groups"],0)
            self.assertIn("outer expressions share this count",render(report,True))

    def test_measurements_remain_readable_without_source_or_with_unmatched_bindings(self):
        report=load(self.base/"rows.json")
        self.assertTrue(all(r["count"]>0 and "source" not in r for r in report["groups"]))
        doc=json.loads((self.base/"capture.json").read_bytes())
        for key,value in (("line",5),("file","unmapped"),("text_sha256","0"*64),("text_sha256",None)):
            copy=deepcopy(doc)
            copy["functions"][1][key]=value
            result=self.read(meta=copy)
            rows=[r for r in result["groups"] if r["name"]==".risk.quote"]
            self.assertEqual(len(rows),7)
            self.assertTrue(all("source" not in r for r in rows))
            self.assertTrue(all("source" in r for r in result["groups"] if r["name"]!=".risk.quote"))
        wrong=deepcopy(doc)
        wrong["sources"][0]["sha256"]="0"*64
        self.assertTrue(all("source" not in r for r in self.read(meta=wrong)["groups"]))
        wrong=deepcopy(doc)
        wrong["profiler_revision"]="a"*40
        self.assertTrue(all("unsupported profiler" in r["status"] for r in self.read(meta=wrong)["groups"]))

    def test_source_prefix_needs_native_index_and_hash(self):
        data=json.loads((self.base/"rows.json").read_bytes())
        meta=json.loads((self.base/"capture.json").read_bytes())
        data[0]["Stmt"]="misspelled"
        data[-1]["Line"]=104
        with self.assertRaisesRegex(ValueError,"digest differs"):
            self.read(rows=data,meta=meta)
        meta["data_sha256"]=sha256(json.dumps(data).encode()).hexdigest()
        rows=self.read(rows=data,meta=meta)["groups"]
        self.assertIn("prefix differs",rows[0]["status"])
        self.assertIn("no matching closed group",rows[-1]["status"])

    def test_rejections_and_signed_native_times(self):
        raw=json.loads((self.base/"rows.json").read_bytes())
        with self.assertRaisesRegex(ValueError,"Repeated qprof"):
            measurements(raw+raw)
        for bad in (None,"","123ns","0D24:00:00.000000000","0D00:60:00.000000000"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                duration(bad)
        self.assertEqual(duration("1D00:00:01.000000003"),86401000000003)
        negative=deepcopy(raw[0])
        negative["Own"]="-0D00:00:00.000000001"
        row,=measurements([negative])
        self.assertEqual(row["own_ns"],-1)
        self.assertIn("inconsistent",row["timing_status"])
        with self.assertRaisesRegex(ValueError,"revision differs"):
            load(self.base/"rows.json",self.base/"capture.json",repo=self.repo,snap=self.snaps["head"])
