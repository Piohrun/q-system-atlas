"""Exercise captured native timer windows and adverse observer cases."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atlas.repository import AtlasError
from atlas.runtime import load_trace, validate_trace
from atlas.runtime_view import render_runtime_document, render_runtime_text
from atlas.timer_delivery import connect_changes, match_source
from atlas.workspace import snapshot
from examples.timer_delivery.measure import fixture, make_trace

RECORDED = Path(__file__).resolve().parents[1] / "examples/timer_delivery/recorded"


class TimerDeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.repo = Path(directory.name) / "app"
        cls.rev = fixture(cls.repo)
        cls.snap = snapshot(cls.repo, cls.rev, None)

    def raw(self, n=1):
        return json.loads((RECORDED / f"trace-{n}.json").read_bytes())

    def runs(self, raw):
        return validate_trace(raw, self.rev)["timer_delivery"]["windows"]

    def first(self, raw):
        rows = self.runs(raw)
        pid = raw["events"][0]["process"]
        return next(w for w in rows if w["process"] == pid)

    def test_native_archive_and_source_matching(self):
        for n in (1, 2):
            raw = self.raw(n)
            native = json.loads((RECORDED / f"native-{n}.json").read_bytes())
            self.assertEqual(raw["revision"], self.rev)
            self.assertEqual(
                [x["checkpoints"] for x in native["instances"]], [[[6, 21, 0], [10, 55, 0], [10, 55, 0]]] * 4
            )
            measured = [x for x in native["instances"] if x["instrumented"]]
            self.assertEqual(make_trace(measured, self.rev, native["run_id"]), raw)
            trace = load_trace(RECORDED / f"trace-{n}.json", self.rev, repo=self.repo)
            match_source(trace, self.snap)
            model = trace["timer_delivery"]
            self.assertEqual(model["missed_ticks"], None)
            self.assertEqual(len(model["artifact"]["sha256"]), 64)
            self.assertEqual(len(model["windows"]), 8)
            html = render_runtime_document(trace)
            self.assertIn("at-timer-window-7", html)
            self.assertIn("Callback elapsed time", html)
            self.assertIn("Callback body · application.q:4", render_runtime_text(trace))
            for w in model["windows"]:
                expected = {10: 6, 20: 4, 0: 0}[w["requested_ms"]]
                self.assertEqual(w["deliveries_seen"], expected)
                self.assertEqual(w["adjacent_gaps"]["count"], max(expected - 1, 0))
                self.assertEqual(w["handler_durations"]["count"], expected)
                self.assertTrue(w["source_setting"]["matched"])
                if w["requested_ms"] == 20:
                    self.assertEqual(w["source_setting"]["guards"][0]["expression"], "6=.timer.count")
                if expected:
                    excess = w["longer_than_interval"]
                    self.assertEqual(excess["measured"], expected)
                    self.assertEqual(excess["count"], expected if w["process"].startswith("busy@") else 0)
                self.assertGreater(w["elapsed_ns"], 0)
                if w["requested_ms"] == 0:
                    self.assertEqual(w["entries"], [])
                for e in w["entries"]:
                    self.assertTrue(e["source_registration"]["matched"])
                    self.assertTrue(e["source_body"]["matched"])
                    self.assertEqual(e["source_body"]["blob"], self.snap.blobs["application.q"])
                if expected:
                    self.assertIsNone(w["entries"][0]["adjacent_gap_ns"])

    def test_dropped_partial_clock_and_restart_boundaries(self):
        raw = self.raw()
        raw["processes"][0]["complete"] = False
        w = self.first(raw)
        self.assertEqual(
            (w["deliveries_seen"], w["adjacent_gaps"]["count"], w["handler_durations"]["count"]), (6, 0, 0)
        )
        self.assertIsNone(w["elapsed_ns"])
        raw = self.raw()
        raw["events"].pop(2)
        raw["processes"][0]["dropped"] = 1
        self.assertEqual(self.first(raw)["adjacent_gaps"]["count"], 0)
        raw = self.raw()
        raw["events"][0]["timer"]["offset_ns"] = 2**60
        self.assertEqual(self.first(raw)["handler_durations"]["count"], 0)
        self.assertTrue(any("backwards" in s for s in self.first(raw)["limitations"]))
        raw = self.raw()
        raw["events"][0]["timer"]["clock"] = "another clock"
        self.assertEqual(self.first(raw)["adjacent_gaps"]["count"], 0)
        self.assertEqual(self.first(raw)["handler_durations"]["count"], 6)
        raw = self.raw()
        raw["events"][3]["timer"]["requested_ms"] = 0
        w = self.first(raw)
        self.assertEqual(w["adjacent_gaps"]["count"], 3)
        self.assertTrue(any("disabled" in s for s in w["limitations"]))

    def test_no_setting_or_end_and_reused_span_ids(self):
        raw = self.raw()
        raw["events"][0].update(kind="call", topic="other")
        del raw["events"][0]["timer"]
        w = self.first(raw)
        self.assertIsNone(w["requested_ms"])
        self.assertEqual(w["adjacent_gaps"]["count"], 0)
        raw = self.raw()
        pid = raw["processes"][0]["id"]
        last = [e for e in raw["events"] if e["process"] == pid][-1]
        del last["timer"]
        last["kind"] = "call"
        w = [w for w in self.runs(raw) if w["process"] == pid][-1]
        self.assertIsNone(w["end_seq"])
        self.assertIsNone(w["elapsed_ns"])
        raw = self.raw()
        # Two process instances reuse their local span tokens and still produce separate readings.
        by_pid = {
            p["id"]: [
                e["seq"]
                for e in raw["events"]
                if e["process"] == p["id"] and e.get("timer", {}).get("boundary") == "delivery"
            ]
            for p in raw["processes"]
        }
        a, b = by_pid.values()
        self.assertEqual(a, b)
        self.assertEqual(sum(w["deliveries_seen"] for w in self.runs(raw)), 20)

    def test_invalid_metadata_source_drift_and_ambiguous_registration(self):
        edits = (
            (0, "timer", {"boundary": "setting", "clock": "clock", "offset_ns": "0", "requested_ms": 10}),
            (1, "timer", {"boundary": "delivery", "requested_ms": True}),
            (2, "timer", {"boundary": "delivery", "requested_ms": 10}),
            (0, "timer", None),
            (
                0,
                "timer",
                {"boundary": "setting", "clock": "clock", "offset_ns": 0, "requested_ms": 2**31 - 1},
            ),
            (
                1,
                "timer",
                {
                    "boundary": "delivery",
                    "requested_ms": 10,
                    "registration": {"source": "observer", "line": 1, "column": 1},
                },
            ),
        )
        for idx, k, v in edits:
            with self.subTest(idx=idx, value=v), self.assertRaises(AtlasError):
                raw = self.raw()
                raw["events"][idx][k] = v
                self.runs(raw)
        raw = self.raw()
        next(s for s in raw["sources"] if s["id"] == "start.q")["sha256"] = "0" * 64
        with self.assertRaisesRegex(AtlasError, "digest"):
            validate_trace(raw, self.rev, repo=self.repo)
        raw = self.raw()
        raw["events"][0]["timer"]["declaration"]["column"] = 2
        raw["events"][1]["timer"]["registration"]["column"] = 1
        raw["events"][1]["implementation"]["name"] = ".other"
        trace = validate_trace(raw, self.rev, repo=self.repo)
        match_source(trace, self.snap)
        w = next(w for w in trace["timer_delivery"]["windows"] if w["process"] == raw["processes"][0]["id"])
        self.assertFalse(w["source_setting"]["matched"])
        self.assertFalse(w["entries"][0]["source_registration"]["matched"])
        self.assertFalse(w["entries"][0]["source_body"]["matched"])
        with patch("atlas.timer_delivery.MAX_BOUNDARIES", 1), self.assertRaisesRegex(AtlasError, "at most"):
            self.runs(self.raw())

    def test_probe_log_import_preserves_literal_timer_metadata(self):
        from atlas.import_trace import _read_stream

        raw = self.raw()
        setting, entry, returned = raw["events"][:3]
        rows = [
            dict(
                record="event",
                site=str(e["seq"]),
                **{k: e[k] for k in ("seq", "kind", "topic", "timer", "span") if k in e},
            )
            for e in (setting, entry, returned)
        ]
        rows.append(dict(record="finish", last_seq=3, dropped=0))
        sites = {
            str(e["seq"]): {k: e[k] for k in ("source", "line", "implementation") if k in e}
            for e in (setting, entry, returned)
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "timer.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows))
            finished, events, _ = _read_stream(path, entry["process"], sites)
        self.assertTrue(finished["complete"])
        self.assertEqual(events[0]["timer"], setting["timer"])
        self.assertEqual(events[1]["timer"], entry["timer"])
        self.assertEqual(events[1]["implementation"], entry["implementation"])

    def test_reverse_links_use_only_matching_head_sites_and_known_pages(self):
        trace = validate_trace(self.raw(), self.rev, repo=self.repo)
        match_source(trace, self.snap)
        base = [dict(kind="timer-interval", line=1, column=1, milliseconds=250)]
        head = [
            dict(kind="timer-interval", line=1, column=1, milliseconds=10),
            dict(kind="timer-interval", line=1, column=2, milliseconds=10),
        ]
        changes = [dict(path="start.q", base=base, head=head)]
        connect_changes(changes, [("trace.html", trace), ("javascript:run()", trace)])
        self.assertNotIn("observed_windows", base[0])
        self.assertNotIn("observed_windows", head[1])
        observed = head[0]["observed_windows"]
        self.assertEqual(len(observed), 2)
        self.assertTrue(
            all(
                o["href"].startswith("trace.html#at-timer-window-") and o["deliveries_seen"] == 6
                for o in observed
            )
        )
