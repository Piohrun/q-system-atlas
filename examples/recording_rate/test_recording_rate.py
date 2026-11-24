"""Check the archived comparison, including the high-rate rotation replicate that lost records."""
import gzip
import json
import unittest
from zipfile import ZipFile

from harness import HERE, cells, encoded, oracle
from hashlib import sha256


class RateEvidence(unittest.TestCase):
    def test_counterbalance_and_cold_oracle(self):
        times=json.loads(gzip.decompress((HERE/"recorded/timings.json.gz").read_bytes()))
        runs=times["runs"]
        self.assertEqual([(r["repeat"],r["offered_rate"],r["mode"]) for r in runs],list(cells(False)))
        for rate in (512,2048):
            for position in range(4):
                order=[r["mode"] for r in runs if r["offered_rate"]==rate]
                self.assertEqual(len(set(order[position::4])),4)
        expected=oracle(1536)
        self.assertEqual(times["business"]["summary"],expected["summary"])
        self.assertEqual(times["business"]["ordered_rows_sha256"],sha256(encoded(expected["ledger"])).hexdigest())
        self.assertEqual({r["cold_ledger_sha256"] for r in runs},{times["business"]["cold_file_sha256"]})

    def test_directly_reopen_the_unassisted_high_rate_loss_sample(self):
        prefix="r4-2048-rotate/"
        with ZipFile(HERE/"recorded/raw-traces.zip") as z:
            manifest=json.loads(z.read(prefix+"manifest.json"))
            segments=manifest["streams"][0]["segments"]
            read=[]
            for s in segments:
                raw=z.read(prefix+s["log"])
                self.assertEqual(sha256(raw).hexdigest(),s["sha256"])
                self.assertEqual(len(raw),s["bytes"])
                read.append(json.loads(raw.splitlines()[-1]))
        self.assertEqual(sum(p["dropped"] for p in read),560)
        self.assertEqual([(p["segment"],p["dropped"]) for p in read if p["dropped"]],[(9,16),(10,544)])
        self.assertEqual(read[-1]["last_seq"],1536)
