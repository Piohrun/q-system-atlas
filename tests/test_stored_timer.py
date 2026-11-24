import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.store_observed import collect
from atlas.workspace import snapshot
from examples.timer_delivery.measure import fixture, HERE


class StoredTimer(unittest.TestCase):
    def test_native_windows_have_denominators_and_verified_sites(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)/"repo"
            snap = snapshot(repo,fixture(repo))
            trace = HERE/"recorded/trace-1.json"
            meta, rows = collect(snap, repo, trace=trace)
            self.assertEqual(meta["receipts"]["trace"]["bytes"], trace.stat().st_size)
            chosen = [r for r,terms in rows if r["kind"] == "timer observation window" and ".z.ts" in terms]
            self.assertEqual(len(chosen), 8)
            for row in chosen:
                values = row["details"]
                self.assertIsNone(values["missed_ticks"])
                self.assertEqual(row["site"]["blob"], snap.blobs[row["site"]["path"]])
                if values["requested_ms"] == 0:
                    self.assertEqual(values["deliveries_seen"], 0)
                    self.assertEqual(values["adjacent_gaps"]["count"], 0)
                if values["requested_ms"] == 10:
                    self.assertEqual((values["deliveries_seen"], values["adjacent_gaps"]["count"],
                                      values["handler_durations"]["count"]),(6,5,6))
            entries = [r for r,terms in rows if r["kind"] == "timer callback entry" and ".timer.tick" in terms]
            self.assertEqual(len(entries),20)
            for entry in entries:
                self.assertEqual(entry["site"]["blob"],snap.blobs["application.q"])
                self.assertIn("source_registration",entry["details"])
            self.assertEqual({r["process"] for r in entries},
                             {p["id"] for p in json.loads(trace.read_bytes())["processes"]})
