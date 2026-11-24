"""Replay actual buffered q logs offline, including ambiguous and interrupted boundaries."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import create_demo
from atlas.import_trace import build_capture
from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from atlas.runtime_view import render_runtime_document, render_runtime_text

EXAMPLE = Path(__file__).resolve().parents[1] / "examples/instrumentation"


class BufferedTraceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.repo = cls.root / "app"
        _, cls.revision = create_demo(cls.repo, system=True)
        cls.capture = build_capture(EXAMPLE / "recorded/manifest.json", cls.repo, cls.revision)

    def view(self, doc):
        return validate_trace(doc, self.revision, repo=self.repo)

    def test_verified_nested_calls_and_delivery(self):
        view = self.view(self.capture)
        self.assertFalse(view["limitations"])
        self.assertEqual(len(view["deliveries"]), 1)
        self.assertEqual(len(view["spans"]), 3)
        by_name = {s["function"]: s for s in view["spans"]}
        child = by_name[".desk.reprice"]
        self.assertEqual(child["parent"], by_name[".fixture.consume"]["id"])
        self.assertEqual(by_name[".fixture.consume"]["messages"], [2])
        self.assertEqual(by_name[".fixture.publish"]["messages"], [2])
        for s in view["spans"]:
            self.assertEqual(s["outcome"], "return")
            self.assertGreaterEqual(s["duration_ns"], 0)
        for src in view["sources"]:
            if src["scope"] == "harness":
                self.assertEqual(src["sha256"], hashlib.sha256((EXAMPLE / Path(src["path"]).name).read_bytes()).hexdigest())
        html = render_runtime_document(view)
        self.assertIn("Recorded call spans", html)
        self.assertIn('href="#at-span-0">Parent #1', html)
        self.assertIn("Message #2", html)
        self.assertIn("Harness-declared implementation · src/pricing.q:1", html)
        self.assertIn(".desk.reprice", render_runtime_text(view))

    def test_declared_implementation_is_separate_and_verified(self):
        doc = deepcopy(self.capture)
        begin = next(e for e in doc["events"] if e.get("implementation"))
        self.assertEqual(begin["source"], "consumer")
        self.assertEqual(begin["implementation"], dict(source="pricing", line=1))
        begin["implementation"]["line"] = 99999
        with self.assertRaisesRegex(AtlasError, "outside verified source"):
            self.view(doc)
        begin["implementation"].update(source="consumer", line=1)
        with self.assertRaisesRegex(AtlasError, "revision-scoped"):
            self.view(doc)
        begin["implementation"] = dict(source="pricing", line=1)
        doc["events"][next(i for i,e in enumerate(doc["events"]) if e["kind"] == "send")]["implementation"] = begin["implementation"]
        with self.assertRaisesRegex(AtlasError, "belongs to a span entry"):
            self.view(doc)

    def test_loss_and_incomplete_streams_keep_endpoints(self):
        doc = deepcopy(self.capture)
        consumer = next(p for p in doc["processes"] if p["id"] == "book-1")
        doc["events"] = [e for e in doc["events"] if (e["process"], e["seq"]) != ("book-1", 5)]
        consumer["dropped"] = 1
        view = self.view(doc)
        self.assertFalse(view["deliveries"])
        book = [s for s in view["spans"] if s["process"] == "book-1"]
        self.assertIsNone(book[0]["end_seq"])
        self.assertEqual(book[1]["outcome"], "return")
        self.assertTrue(all(s["parent"] is None and s["duration_ns"] is None for s in book))
        self.assertIn("Missing span exit", str(view["limitations"]))
        self.assertIn("unverified enclosing span", str(view["limitations"]))

    def test_declared_ancestry_and_crossing_are_checked(self):
        doc = deepcopy(self.capture)
        events = {e["seq"]: e for e in doc["events"] if e["process"] == "book-1"}
        events[3]["span"]["parent"] = 2  # A receive site, no such span.
        self.assertIn("declared parent", str(self.view(doc)["limitations"]))
        events[3]["span"]["parent"] = 1
        events[4]["seq"], events[5]["seq"] = 5, 4
        view = self.view(doc)
        self.assertIn("crossing call spans", str(view["limitations"]))
        self.assertTrue(all(s["parent"] is None and s["duration_ns"] is None
                            for s in view["spans"] if s["process"] == "book-1"))

    def test_error_exit_and_reversing_clock(self):
        doc = deepcopy(self.capture)
        end = next(e for e in doc["events"] if (e["process"], e["seq"]) == ("book-1", 4))
        end["span"].update(phase="error", offset_ns=-1)
        view = self.view(doc)
        child = next(s for s in view["spans"] if s["function"] == ".desk.reprice")
        self.assertEqual(child["outcome"], "error")
        self.assertIsNone(child["duration_ns"])
        self.assertIn("backwards", str(view["limitations"]))
        end["span"]["extra_error_payload"] = "unwanted"
        with self.assertRaisesRegex(AtlasError, "metadata-only"):
            self.view(doc)

    def test_only_validated_workload_identity_round_trips(self):
        with TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "logs"
            shutil.copytree(EXAMPLE / "recorded", bundle)
            manifest = bundle / "manifest.json"
            src = json.loads(manifest.read_bytes())
            src["workload_sha256"] = "d" * 64
            manifest.write_text(json.dumps(src))
            capture = build_capture(manifest, self.repo, self.revision)
            self.assertEqual(self.view(capture)["workload_sha256"], src["workload_sha256"])
            src["workload_sha256"] = "missing"
            manifest.write_text(json.dumps(src))
            with self.assertRaisesRegex(AtlasError, "workload_sha256"):
                build_capture(manifest, self.repo, self.revision)
