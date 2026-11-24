from copy import deepcopy
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.runtime import validate_trace
from atlas.runtime_activity import compare_writes
from atlas.runtime_view import _anchors, render_runtime_text
from atlas.workspace import snapshot
from atlas.write_messages import text_summary
from examples.replay_matrix.check import HERE, create_fixture, verify

ROOT = HERE.parents[1]
CAPTURE = HERE / "recorded/rejections/trace.json"


def event(raw, pid, seq):
    return next(r for r in raw["events"] if (r["process"], r["seq"]) == (pid, seq))


def groups(trace):
    return {(p["publisher"], p["subscriber"], p["correlation"]): p
            for p in trace["write_comparison"]["message_paths"]["paths"]}


class WriteMessageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "repo"
        cls.revision = create_fixture(cls.repo, rejections=True)
        cls.raw = json.loads(CAPTURE.read_bytes())
        cls.snap = snapshot(cls.repo, cls.revision)

    def compare(self, raw):
        data = validate_trace(raw, self.revision, repo=self.repo)
        data["write_comparison"] = compare_writes(data, self.snap)
        return data

    def test_native_replies_state_probe_and_fanout_pairs(self):
        app = json.loads(CAPTURE.with_name("application.json").read_bytes())
        verify(self.repo, self.raw, app["instrumented"], app["control"], rejections=True)
        trace = self.compare(self.raw)
        paths = groups(trace)
        self.assertEqual(len(paths), 6)
        for peer, send_seq in (("book-a", 4), ("book-b@1", 5), ("book-b@2", 9)):
            row = paths["tp", peer, "fanout"]
            self.assertEqual((row["delivery"]["send_seq"], row["delivery"]["receive_seq"]), (send_seq, 1))
            write, = row["writes"]
            self.assertTrue(write["delivery_match"])
            site = trace["write_comparison"]["sites"][write["site"]]
            self.assertEqual((site["path"], site["line"], site["column"], site["function"]), ("sink.q", 7, 2, ".epoch.apply"))
        rejected = paths["tp", "book-b@1", "bad"]
        self.assertEqual([(r["seq"],r["delivery_match"]) for r in rejected["rejections"]], [(4,True)])
        self.assertFalse(rejected["writes"])
        filtered = paths["tp", "book-a", "quote-1"]
        self.assertEqual([e["seq"] for e in filtered["filters"]], [3])
        self.assertIsNone(filtered["delivery"])
        quiet = paths["tp", "book-b@2", "ack-only"]
        self.assertIsNone(quiet["delivery"])
        self.assertEqual(quiet["writes"][0]["status"], "send without a verified receive")
        self.assertIn("subscriber reported rejection", render_runtime_text(trace))

    def test_original_has_no_rejection_evidence_despite_same_business_oracle(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "original"
            revision = create_fixture(repo)
            raw = json.loads((HERE / "recorded/trace.json").read_bytes())
            data = validate_trace(raw, revision, repo=repo)
            data["write_comparison"] = compare_writes(data, snapshot(repo, revision))
            rejected_in_business_oracle = groups(data)["tp", "book-b@1", "bad"]
            self.assertIn("no write or rejection marker", text_summary(rejected_in_business_oracle))
            self.assertEqual(rejected_in_business_oracle["rejections"], [])

    def test_reusing_an_id_on_same_pair_withholds_only_that_pair(self):
        raw = deepcopy(self.raw)
        for pid, seq in (("tp",6), ("book-b@1",3), ("book-b@1",4)):
            event(raw, pid, seq)["correlation"] = "fanout"
        by_key = groups(self.compare(raw))
        row = by_key["tp", "book-b@1", "fanout"]
        self.assertIsNone(row["delivery"])
        self.assertIn("reused ID", row["transport"])
        self.assertEqual(len(row["sends"]), 2)
        self.assertEqual(len(row["receives"]), 2)
        self.assertFalse(any(r["delivery_match"] for r in row["writes"] + row["rejections"]))
        self.assertTrue(by_key["tp", "book-a", "fanout"]["writes"][0]["delivery_match"])

    def test_distinct_publishers_same_token_same_subscriber(self):
        raw = deepcopy(self.raw)
        raw["processes"].append(dict(id="tp2", label="Another publisher", complete=True, last_seq=1, dropped=0))
        next(p for p in raw["processes"] if p["id"] == "book-a")["last_seq"] = 4
        raw["events"].extend([
            dict(event(raw,"tp",4),process="tp2",seq=1),
            dict(event(raw,"book-a",1),peer="tp2",seq=3),
            dict(event(raw,"book-a",2),peer="tp2",seq=4)])
        by_key = groups(self.compare(raw))
        for pub, send_seq, receive_seq in (("tp",4,1), ("tp2",1,3)):
            row = by_key[pub, "book-a", "fanout"]
            self.assertEqual((row["delivery"]["send_seq"], row["delivery"]["receive_seq"]), (send_seq, receive_seq))
            self.assertEqual(row["writes"][0]["seq"], receive_seq+1)
            self.assertTrue(row["writes"][0]["delivery_match"])

    def test_unknown_peer_token_topic_phase_order_source_and_incomplete_capture(self):
        cases = {
            "missing peer": "unknown peer instance",
            "missing ID": "missing propagated ID",
            "topic": "topic differs",
            "phase": "completion is unverified",
            "order": "does not follow",
            "source": "statement is unverified",
            "incomplete": "failed trace validation",
            "filter conflict": "filter and transport markers reuse",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                raw = deepcopy(self.raw)
                post = event(raw, "book-a", 2)
                if name == "missing peer":
                    post.pop("peer")
                elif name == "missing ID":
                    post.pop("correlation")
                elif name == "topic":
                    post["topic"] = "another"
                elif name == "phase":
                    post["write"]["phase"] = "before-operation"
                elif name == "order":
                    event(raw, "book-a", 1)["seq"] = 2
                    post["seq"] = 1
                elif name == "source":
                    post["write"]["statement"]["column"] += 1
                elif name == "incomplete":
                    next(p for p in raw["processes"] if p["id"] == "book-a")["complete"] = False
                elif name == "filter conflict":
                    event(raw, "tp", 3)["correlation"] = "fanout"
                paths = self.compare(raw)["write_comparison"]["message_paths"]["paths"]
                item, = [w for p in paths for w in p["writes"] if w["process"] == "book-a"]
                self.assertFalse(item["delivery_match"])
                self.assertIn(expected, item["status"])

    def test_bundle_changed_binding_to_marker_both_endpoints_and_source(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "review"
            subprocess.run([ROOT / "qatlas", "bundle", "--repo", self.repo, "--base", "HEAD~1",
                            "--head-trace", CAPTURE, "--out", dest], check=True, capture_output=True)
            review = (dest / "review.html").read_text()
            board = review.split('id="investigate-0"',1)[1].split('</dl></section>',1)[0]
            data = json.loads((dest / "data/trace.json").read_bytes())
            self.assertEqual(data["revision"], self.revision)
            timeline = (dest / "trace.html").read_text()
            anchors = _anchors(data)
            self.assertIn('href="trace.html#message-paths"', board)
            self.assertIn('id="message-paths"', timeline)
            for peer, send_seq in (("book-a",4), ("book-b@1",5), ("book-b@2",9)):
                marker_id = anchors[peer,2]
                self.assertIn(f'href="trace.html#{marker_id}"', board)
                self.assertIn(f'tp #{send_seq} → {peer} #1', board)
                lane = timeline.split(f'id="{marker_id}"',1)[1].split('</li>',1)[0]
                self.assertIn(f'href="#{anchors["tp",send_seq]}">Publisher tp #{send_seq}', lane)
                self.assertIn(f'href="#{anchors[peer,1]}">Subscriber receipt {peer} #1', lane)
            quiet = timeline.split(f'id="{anchors["book-b@2",3]}"',1)[1].split('</li>',1)[0]
            self.assertIn("send without a verified receive", quiet)
            self.assertNotIn("Publisher tp #10", quiet)
            self.assertNotIn(f'trace.html#{anchors["book-b@1",4]}"', board)
            self.assertIn(f'href="#{anchors["book-b@1",4]}">reject book-b@1 #4', timeline)
            self.assertIn('source.html#side=head&amp;path=sink.q&amp;line=7&amp;column=2', timeline)
