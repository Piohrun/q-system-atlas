from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from atlas.cli import main
from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from atlas.runtime_activity import compare_writes, subscription_activity
from atlas.runtime_view import render_runtime_document, render_runtime_text
from atlas.workspace import snapshot

MATRIX = Path(__file__).resolve().parents[1] / "examples/replay_matrix"


class RuntimeActivityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name) / "repo"
        script = importlib.util.spec_from_file_location("matrix_fixture", MATRIX / "check.py")
        fixture = importlib.util.module_from_spec(script)
        script.loader.exec_module(fixture)
        cls.revision = fixture.create_fixture(cls.repo)
        cls.raw = json.loads((MATRIX / "recorded/trace.json").read_bytes())
        cls.snap = snapshot(cls.repo, cls.revision)

    def test_recorded_matrix_distinguishes_write_marker_from_declared_statement(self):
        view = validate_trace(self.raw, self.revision, repo=self.repo)
        groups = {(g["subscriber"],g["topic"]): g for g in view["subscriptions"]}
        self.assertEqual([groups[peer,"trade"]["intervals"][0]["sends"] for peer in ("book-a", "book-b@1", "book-b@2")],
                         [[4],[5,6],[9,10]])
        self.assertEqual(groups["book-a","quote"]["outside_markers"], [{"kind":"filter","seq":3}])
        closed = [i for g in groups.values() for i in g["intervals"]]
        self.assertTrue(all(i["status"] == "both markers recorded" for i in closed))
        writes = compare_writes(view, self.snap)
        self.assertEqual({(w["marker"]["source"], w["phase"], w["statement"]["source"], w["status"]) for w in writes["markers"]},
                         {("sink-probe.q", "after-success", "sink.q", "declared statement matches source")})
        self.assertEqual([(s["function"],s["operation"],len(s["markers"])) for s in writes["sites"]],
                         [(".hub.connect","insert",0),(".hub.disconnect","delete",0),(".epoch.apply","insert",4)])
        self.assertEqual(writes["sites"][-1]["destination"]["name"], ".epoch.book")
        missing_receive = [w for w in writes["markers"] if w["process"] == "book-b@2" and w["seq"] == 3]
        self.assertEqual(len(missing_receive),1)
        self.assertNotIn(("book-b@2","ack-only"), [(d["recipient"],d["correlation"]) for d in view["deliveries"]])
        view["write_comparison"] = writes
        for rendered in (render_runtime_text(view),render_runtime_document(view)):
            self.assertIn("Write statements in cited revision sources",rendered)
            self.assertIn("sink-probe.q:8",rendered)
            self.assertIn("sink.q:7:2",rendered)
            self.assertIn("Subscription markers",rendered)
        self.assertIn('href="#at-event-',render_runtime_document(view))

    def test_old_and_incorrect_write_anchors_stay_visible(self):
        raw = deepcopy(self.raw)
        marked = [e for e in raw["events"] if e["kind"] == "insert"]
        del marked[0]["write"]
        marked[1]["write"]["statement"]["column"] += 1
        marked[2]["write"]["statement"] = dict(source="publisher.q", line=10, column=2)
        del marked[3]["write"]["statement"]
        data = validate_trace(raw,self.revision,repo=self.repo)
        compared = compare_writes(data,self.snap)
        self.assertEqual([r["status"] for r in compared["markers"]],
                         ["marker only","no unique matching statement","no unique matching statement","marker only"])
        self.assertFalse(any(s["markers"] for s in compared["sites"]))
        with self.assertRaisesRegex(AtlasError,"same capture"):
            compare_writes(dict(data,revision="a"*40),self.snap)
        data = validate_trace(self.raw,self.revision)
        for source in data["sources"]:
            if source["id"]=="sink.q":
                source["sha256"]="0"*64
        compared = compare_writes(data,self.snap)
        self.assertEqual({w["status"] for w in compared["markers"]},{"statement source unavailable or digest differs"})

    def test_write_schema_failures(self):
        for mutate in ("wrong kind","unknown phase","unverified scope","bad column","out of bounds"):
            with self.subTest(mutate=mutate):
                raw = deepcopy(self.raw)
                e = next(e for e in raw["events"] if "write" in e)
                if mutate == "wrong kind":
                    e["kind"]="send"
                elif mutate == "unknown phase":
                    e["write"]["phase"]="unknown"
                elif mutate == "unverified scope":
                    next(s for s in raw["sources"] if s["id"]=="sink.q")["scope"]="harness"
                elif mutate == "bad column":
                    e["write"]["statement"]["column"]=True
                else:
                    e["write"]["statement"]["line"]=10000
                with self.assertRaises(AtlasError):
                    validate_trace(raw,self.revision,repo=self.repo)

    def test_repeats_gaps_unknown_peers_and_unmatched_boundaries(self):
        streams = {"p":{"missing":1,"complete":True},"s":{"missing":0,"complete":True}}
        def analyze(kinds, peer):
            events = [dict(kind=kind,process="p",topic="t",peer=peer,seq=n) for n,kind in enumerate(kinds,1)]
            group, = subscription_activity(events,streams)
            return group
        group = analyze(["unsubscribe","subscribe","send","subscribe","unsubscribe","subscribe"],"s")
        self.assertEqual([r["status"] for r in group["intervals"]],["unsubscribe without captured subscribe",
                         "repeated subscribe markers","subscribe without captured unsubscribe"])
        self.assertTrue(group["limitations"])
        g = analyze(["subscribe","unsubscribe"],"s")
        self.assertEqual(g["intervals"][0]["status"],"markers in incomplete publisher stream")
        unknown = analyze(["subscribe","send","unsubscribe"],None)
        self.assertEqual(len(unknown["intervals"]),2)
        self.assertEqual(unknown["outside_markers"],[dict(seq=2,kind="send")])

    def test_trace_command_optional_source_comparison(self):
        with redirect_stdout(StringIO()) as stdout:
            status = main(["trace", str(MATRIX / "recorded/trace.json"),"--repo",str(self.repo),
                           "--ref",self.revision,"--compare-writes","--format","json"])
        self.assertEqual(status,0)
        self.assertEqual(len(json.loads(stdout.getvalue())["write_comparison"]["markers"]),4)
