from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from atlas.demo import create_demo
from atlas.repository import AtlasError
from atlas.runtime import load_trace
from atlas.runtime_view import render_runtime, render_runtime_document, render_runtime_text

SAMPLE = Path(__file__).resolve().parents[1] / "examples/replay/trace.json"


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.doc = json.loads(SAMPLE.read_bytes())
        self.rev = self.doc["revision"]

    def load(self, repo=None):
        path = self.directory / "capture.json"
        path.write_text(json.dumps(self.doc))
        return load_trace(path, self.rev, repo=repo)

    def test_actual_capture_and_source_binding(self):
        repo = self.directory / "system"
        _, ref = create_demo(repo, system=True)
        self.assertEqual(ref, self.rev)
        actual = self.load(repo)
        event, = actual["deliveries"]
        self.assertEqual(event, dict(sender="tickerplant-1", recipient="rdb-1", correlation="message-2",
                                     topic="trade", send_seq=3, receive_seq=1))
        self.assertEqual(len(actual["events"]), 6)
        self.assertFalse(actual["limitations"])
        self.assertTrue(next(s for s in actual["sources"] if s["id"] == "pricing")["verified"])
        self.assertFalse(next(s for s in actual["sources"] if s["id"] == "probe")["verified"])

    def test_two_harness_snapshots_and_their_source_bindings(self):
        repo = self.directory / "system"
        base, head = create_demo(repo, system=True)
        for name, ref in [("base-trace.json", base), ("trace.json", head)]:
            data = load_trace(SAMPLE.with_name(name), ref, repo=repo)
            self.assertEqual(len(data["deliveries"]), 1)
            self.assertEqual(data["profiles"][0]["count"], 1)
            for source in data["sources"]:
                if source["scope"] == "harness":
                    path = SAMPLE.parents[2] / source["path"]
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), source["sha256"])
        harness = SAMPLE.with_name("subscriber.q").read_text()
        oracle = SAMPLE.with_name("subscriber.base.q").read_text()
        self.assertEqual(harness.replace("(enlist 22)", "(enlist 11)"), oracle)

    def test_repeated_tokens_are_ambiguous(self):
        event = deepcopy(self.doc["events"][2])
        event["seq"] = 4
        self.doc["events"].append(event)
        self.doc["processes"][0]["last_seq"] = 4
        result = self.load()
        self.assertFalse(result["deliveries"])
        self.assertIn("reused", result["limitations"][0])

    def test_fanout_with_one_token_and_explicit_peers(self):
        self.doc["processes"].append(dict(self.doc["processes"][1], id="rdb-2", last_seq=1))
        self.doc["processes"][0]["last_seq"] = 4
        self.doc["events"] += [dict(self.doc["events"][2], seq=4, peer="rdb-2"),
                               dict(self.doc["events"][3], process="rdb-2")]
        self.assertEqual(2, len(self.load()["deliveries"]))

    def test_external_peer_and_unmatched_send(self):
        self.doc["events"][3]["peer"] = "unknown"
        result = self.load()
        self.assertFalse(result["deliveries"])
        self.assertIn("unmatched send", str(result["limitations"]))
        self.assertIn("no known peer", str(result["limitations"]))

    def test_missing_events_suppress_affected_correlations(self):
        self.doc["events"].pop(1)
        self.doc["processes"][0]["dropped"] = 1
        value = self.load()
        self.assertFalse(value["deliveries"])
        self.assertIn("producer-reported drops", str(value["limitations"]))
        self.doc["processes"][0]["dropped"] = 2
        with self.assertRaisesRegex(AtlasError, "more dropped"):
            self.load()

    def test_mismatched_topics(self):
        self.doc["events"][3]["topic"] = "quote"
        self.assertIn("inconsistent topics", str(self.load()["limitations"]))

    def test_process_local_order_contradiction(self):
        self.doc["events"][1].update(kind="receive", peer="rdb-1", correlation="reply", topic="ack")
        self.doc["events"][4].update(kind="send", peer="tickerplant-1", correlation="reply", topic="ack")
        result = self.load()
        self.assertFalse(result["deliveries"])
        self.assertIn("Cyclic", str(result["limitations"]))

    def test_bad_sequences_and_profile_counts(self):
        self.doc["events"][0]["seq"] = self.doc["events"][1]["seq"]
        with self.assertRaisesRegex(AtlasError, "sequence"):
            self.load()
        self.doc["events"][0]["seq"] = 1
        self.doc["profiles"][0]["count"] = True
        with self.assertRaisesRegex(AtlasError, "count must be an integer"):
            self.load()

    def test_sampling_provenance(self):
        p = self.doc["profiles"][0]
        del p["duration_ns"]
        del p["clock"]
        p.update(method="stack-samples", count=3, samples_taken=4, interval_ns=100)
        self.assertIn("3 / 4 snapshots", render_runtime_text(self.load()))
        p["count"] = 5
        with self.assertRaisesRegex(AtlasError, "per snapshot"):
            self.load()

    def test_fail_closed_on_wrong_revision_source_or_line(self):
        repo = self.directory / "system"
        _, _ = create_demo(repo, system=True)
        self.doc["revision"] = "0" * 40
        with self.assertRaisesRegex(AtlasError, "revision differs"):
            self.load(repo)
        self.doc["revision"] = self.rev
        self.doc["profiles"][0]["line"] = 432
        with self.assertRaisesRegex(AtlasError, "outside verified"):
            self.load(repo)
        next(s for s in self.doc["sources"] if s["scope"] == "revision")["sha256"] = "0"*64
        with self.assertRaisesRegex(AtlasError, "digest disagrees"):
            self.load(repo)

    def test_shuffled_input_and_html_escaping(self):
        self.doc["scenario"] = '<b>Replay & inspect</b>'
        first = self.load()
        for field in ("processes", "events", "sources"):
            self.doc[field].reverse()
        self.assertEqual(first, self.load())
        html = render_runtime_document(first)
        self.assertIn("&lt;b&gt;Replay &amp; inspect", html)
        self.assertNotIn("<script", html)
        self.assertIn("Received by", render_runtime(first))
        self.assertIn("tickerplant-1 #3 → rdb-1 #1", render_runtime_text(first))


if __name__ == "__main__":
    unittest.main()
