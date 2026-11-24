from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import unittest

from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from atlas.runtime_view import render_runtime_document, render_runtime_text
from atlas.write_messages import message_paths

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples/reconnect"


def capture(messages):
    sample = json.loads((ROOT / "examples/replay/trace.json").read_bytes())
    seq = {}
    events = []
    for actor, peer, kind, topic, token, *connection in messages:
        seq[actor] = seq.get(actor, 0) + 1
        e = dict(source=sample["sources"][0]["id"],line=1,process=actor,peer=peer,kind=kind,
                 correlation=token,topic=topic,seq=seq[actor])
        if connection:
            e["connection"] = connection[0]
        events.append(e)
    sample.update(schema_version=2 if any("connection" in e for e in events) else 1,
                  events=events,profiles=[],processes=[dict(id=a,label=a,last_seq=n,dropped=0,complete=True) for a,n in seq.items()])
    return sample


def check(rows):
    raw = capture(rows)
    return validate_trace(raw,raw["revision"])


class ReconnectTests(unittest.TestCase):
    def test_recorded_native_answers_normal_cli_and_retried_sqlite_attachment(self):
        result = json.loads(subprocess.check_output([sys.executable,str(FIXTURE/"qualify.py"),"--require-correct"]))
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(["event insert","event insert","event receive","event send"],result["orphan_lookup_kinds"])
        self.assertEqual(len(result["trace"]),4)
        self.assertEqual(result["sqlite_marker_count"],25)

    def test_missing_generation_on_otherwise_scoped_peer_pair(self):
        rows=[("p","s","send","trade","m","e1"),("s","p","receive","trade","m","e1"),
              ("s","p","receive","trade","m"),("p","s","send","trade","other"),("s","p","receive","trade","other")]
        trace=check(rows)
        self.assertFalse(trace["deliveries"])
        self.assertIn("missing connection generation",str(trace["limitations"]))
        paths=message_paths(trace,dict(markers=[]))["paths"]
        self.assertFalse(any(p["delivery"] for p in paths))

    def test_reused_generation_and_id_distinct_peers_and_topic_conflict(self):
        rows=[]
        def pair(peer, topic, epoch):
            rows.extend([("p",peer,"send",topic,"id",epoch),(peer,"p","receive",topic,"id",epoch)])
        pair("s","trade","e1")
        pair("s","trade","e1")
        pair("s","quote","e1")
        pair("s","quote","e2")
        pair("other","trade","e1")
        rows += [("p","other","send","trade","m","e1"),("other","p","receive","quote","m","e1")]
        trace=check(rows)
        self.assertEqual({(x["recipient"],x["topic"],x["connection"]) for x in trace["deliveries"]},
                         {("s","quote","e2"),("other","trade","e1")})
        self.assertIn("inconsistent topics",str(trace["limitations"]))
        self.assertIn("reused message identity",str(trace["limitations"]))
        self.assertIn("Connection e2",render_runtime_document(trace))
        self.assertIn("connection e2",render_runtime_text(trace))

    def test_legacy_and_different_generation_write(self):
        base=[("p","s","send","quote","m"),("s","p","receive","quote","m")]
        tr=check(base)
        self.assertNotIn("connection",tr["deliveries"][0])
        marked=[(*row,"e1") for row in base] + [("s","p","insert","quote","m","other-session")]
        paths=message_paths(check(marked),dict(markers=[dict(process="s",seq=2,phase="after-success",site=0,
                                                              status="declared statement matches source")]))["paths"]
        specific=next(p for p in paths if p["writes"])
        self.assertFalse(specific["writes"][0]["delivery_match"])
        self.assertIsNone(specific["delivery"])
        for invalid in (None, "", 4):
            test=deepcopy(marked)
            test[0]=(*base[0],invalid)
            with self.assertRaisesRegex(AtlasError,"connection"):
                check(test)
