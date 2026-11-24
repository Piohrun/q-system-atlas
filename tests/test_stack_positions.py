from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from atlas.stack_samples import build_stack_report, as_profile_capture
from atlas.workspace import snapshot
from examples.stack_samples.capture import make_repo

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "examples/stack_samples/positions/caret-1.json"


class NativeCaretTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "source"
        cls.rev = make_repo(cls.repo, True)
        cls.snap = snapshot(cls.repo, cls.rev)
        cls.raw = json.loads(RAW.read_bytes())

    def test_independent_native_runs_recover_two_call_sites_in_one_body(self):
        for capture in sorted(RAW.parent.glob("caret-*.json")):
            model = build_stack_report(json.loads(capture.read_bytes()), self.snap)
            frame, = [f for f in model["frames"] if f.get("function") == ".sample.branch"]
            self.assertEqual((frame["self"],frame["inclusive"]), (0,10))
            self.assertEqual([(p["position"],p["line"],p["column"],p["self"],p["inclusive"]) for p in frame["positions"]],
                             [(29,9,21,0,5),(61,10,12,0,5)])
            self.assertTrue(all(p["at"] == "." and p["after"].startswith("sample.spin") for p in frame["positions"]))

    def test_no_claim_for_unavailable_interior_or_out_of_range_carets(self):
        doc = deepcopy(self.raw)
        branch = next(f for f in doc["samples"][0]["frames"] if f["name"] == ".sample.branch")
        text = self.snap.definitions["worker.q",".sample.branch"]["source"].split(":",1)[1].encode()
        bogus = [None,-1,len(text),text.index(b"\n"),text.index("£".encode())+1]
        doc.update(requested=1,samples=[dict(seq=1,frames=[dict(branch,pos=p) for p in (*bogus,29,61,29)])])
        report = build_stack_report(doc,self.snap)
        frame, = report["frames"]
        located = [r for r in frame["positions"] if r["status"] == "source located"]
        self.assertEqual([(s["position"],s["inclusive"],s["self"]) for s in located], [(29,1,1),(61,1,0)])
        for r in frame["positions"]:
            if r not in located:
                self.assertNotIn("line", r)
        self.assertEqual(frame["inclusive"],1)
        self.assertEqual(as_profile_capture(report)["profiles"][0]["count"],1)
        branch["text_sha256"] = "0"*64
        doc["samples"][0]["frames"] = [branch]
        self.assertEqual(build_stack_report(doc,self.snap)["frames"][0]["positions"][0]["status"], "source text unverified")

    def test_detached_query_keeps_byte_receipt_observed_sites_and_both_counts(self):
        with TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            src = tmp/"repo"
            make_repo(src, True)
            capture = tmp/"capture.json"
            shutil.copyfile(RAW,capture)
            store = tmp/"portable.sqlite"
            cmd = [sys.executable, ROOT/"qatlas"]
            params = ["--project","caret-fixture","--store",store]
            subprocess.run([*cmd,"index",*params,"--repo",src],capture_output=True,check=True)
            out = subprocess.check_output([*cmd,"attach",*params,"--repo",src,"--stack-samples",capture])
            receipt = json.loads(out)["receipts"]["stack_samples"]
            self.assertEqual(receipt,dict(bytes=RAW.stat().st_size,sha256=sha256(RAW.read_bytes()).hexdigest()))
            shutil.rmtree(src)
            capture.unlink()
            out = subprocess.check_output([*cmd,"evidence",".sample.branch",*params,"--revision", self.rev,
                                           "--format","json"],env=dict(os.environ,PATH=""),cwd=tmp)
            obs = json.loads(out)["observations"]
            points = [r for r in obs["rows"] if r["kind"] == "sampled execution position"]
            self.assertEqual(obs["attachments"][0]["receipts"]["stack_samples"],receipt)
            self.assertEqual([(r["site"]["line"],r["site"]["column"],r["details"]["inclusive"]) for r in points],
                             [(9,21,5),(10,12,5)])
            self.assertTrue(all(r["site"]["blob"]==self.snap.blobs["worker.q"] for r in points))
            text = subprocess.check_output([*cmd,"evidence",".sample.branch",*params,"--revision", self.rev],
                                           env=dict(os.environ,PATH=""),cwd=tmp,text=True)
            self.assertIn("worker.q:10:12 · 0 self / 5 inclusive snapshots", text)
