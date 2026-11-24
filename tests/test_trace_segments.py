from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.cli import canonical
from atlas.import_trace import build_capture
from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from atlas.runtime_view import render_runtime_document, render_runtime_text
from examples.reconnect.native import HERE as RECONNECT, fixture
from examples.trace_segments.check import ROOT, receipt, save, split_logs, view_without_segments, write_part


class ClosedSegments(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.repo = self.root / "repo"
        self.revision = fixture(self.repo)
        self.spec = split_logs(self.root)
        self.path = self.root / "manifest.json"

    def capture(self, spec=None):
        if spec is not None:
            save(self.path, spec)
        return build_capture(self.path, self.repo, self.revision)

    def part(self, spec, stream=0, index=0):
        ref = spec["streams"][stream]["segments"][index]
        path = self.root / ref["log"]
        return ref, [json.loads(line) for line in path.read_bytes().splitlines()]

    def test_native_replay_preserves_complete_single_file_answers_and_raw_receipts(self):
        single = build_capture(RECONNECT / "recorded-v2/manifest.json", self.repo, self.revision)
        known = json.loads((RECONNECT / "qualified-v2.json").read_bytes())
        self.assertEqual(sha256(canonical(single).encode()).hexdigest(), known["capture_sha256"])
        segmented = self.capture()
        self.assertEqual(segmented["probe_manifest"], receipt(self.path.read_bytes()))
        view = validate_trace(segmented, self.revision, repo=self.repo)
        self.assertEqual(view_without_segments(view), validate_trace(single, self.revision, repo=self.repo))
        self.assertEqual(len(view["deliveries"]), 4)
        self.assertEqual(len(view["events"]), 25)
        for p in view["processes"]:
            ref = next(stream for stream in self.spec["streams"] if stream["id"] == p["id"])
            self.assertEqual([part["artifact"] for part in p["segments"]],
                             [receipt((self.root / entry["log"]).read_bytes()) for entry in ref["segments"]])

    def test_prefix_and_local_missing_counts_distinguish_reporting_from_unknown_suffix(self):
        spec = self.spec
        stream = spec["streams"][0]
        spec["streams"] = [stream]
        ref, rows = self.part(spec)
        closed = rows[-1]
        parts = []
        boundaries = [(1, 0, 0, []), (1, 3, 2, []),
                      (4, 4, 0, [dict(rows[0], seq=4)]),
                      (5, 4, 0, [dict(record="profile", site="sent", function=".tx.send",
                                      method="call-count", count=17)])]
        for i, (first, last, drops, content) in enumerate(boundaries, 1):
            trailer = dict(closed, record="checkpoint-v2", segment=i, first_seq=first, last_seq=last, dropped=drops)
            parts.append(write_part(self.root, f"prefix.{i}", [*content, trailer]))
        stream["segments"] = parts
        raw = self.capture(spec)
        view = validate_trace(raw, self.revision)
        p, = view["processes"]
        self.assertEqual((p["complete"], p["last_seq"], p["dropped"], p["missing"]), (False, 4, 2, 3))
        self.assertEqual([part["recorded"] for part in p["segments"]], [0, 0, 1, 0])
        self.assertEqual([part["missing"] for part in p["segments"]], [0, 3, 0, 0])
        profile, = view["profiles"]
        self.assertEqual(profile["count"], 17)
        for report in (render_runtime_document(view), render_runtime_text(view)):
            self.assertIn("Later attempts and losses are unknown", report)
        self.assertIn("3 missing, 2 producer-reported drops", render_runtime_document(view))
        stream["segments"] = parts[:2]
        prefix = validate_trace(self.capture(spec), self.revision)
        self.assertIn("checkpoint 2 (last attempted sequence 3)", render_runtime_text(prefix))

    def test_mixed_single_log_and_segmented_process_and_deliberately_shortened_manifest(self):
        p, s = self.spec["streams"]
        p["log"] = str(RECONNECT / "recorded-v2/publisher.jsonl")
        del p["segments"]
        s["segments"].pop()
        model = validate_trace(self.capture(self.spec), self.revision)
        p, s = model["processes"]
        self.assertNotIn("segments", p)
        self.assertTrue(p["complete"])
        self.assertEqual((s["complete"], s["last_seq"]), (False, 16))

    def test_malformed_last_record_event_and_wire_rejected_even_with_matching_raw_digest(self):
        ref, rows = self.part(self.spec)
        t = rows[-1]
        variants = {"no trailer": rows[:-1], "after trailer": rows + [rows[0]], "double close": rows + [t],
                    "early finish": rows[:-1] + [dict(t, record="finish-v2")],
                    "other run": rows[:-1] + [dict(t, run_id="other")],
                    "other process": rows[:-1] + [dict(t, process="wrong")],
                    "wrong ordinal": rows[:-1] + [dict(t, segment=2)],
                    "missing prefix": rows[:-1] + [dict(t, first_seq=2)],
                    "interval overflow": rows[:-1] + [dict(t, last_seq=3)],
                    "invalid loss": rows[:-1] + [dict(t, dropped=1)],
                    "boolean sequence": [dict(rows[0], seq=True)] + rows[1:],
                    "oversized sequence": [dict(rows[0], seq=2**63)] + rows[1:],
                    "event version": [dict(rows[0], record="event")] + rows[1:],
                    "mislabelled event": [dict(rows[0], process="subscriber@1")] + rows[1:],
                    "duplicate event": rows[:1] + rows,
                    "unrecognized kind": [dict(rows[0], record=[])] + rows[1:]}
        for case, bad in variants.items():
            with self.subTest(case=case), self.assertRaises(AtlasError):
                ref.update(write_part(self.root, ref["log"], bad))
                self.capture(self.spec)
        raw = b'{"record":"event-v2","record":"event-v2"}\n'
        (self.root / ref["log"]).write_bytes(raw)
        ref.update(receipt(raw))
        with self.assertRaisesRegex(AtlasError, "Duplicate JSON field"):
            self.capture(self.spec)

    def test_raw_corruption_reordering_repetition_and_path_aliases(self):
        parts = self.spec["streams"][0]["segments"]
        bad_indices = ([parts[1], parts[0]], [parts[0], parts[0]], [parts[1]])
        for indexes in bad_indices:
            spec = deepcopy(self.spec)
            spec["streams"][0]["segments"] = indexes
            with self.subTest(indexes=indexes), self.assertRaises(AtlasError):
                self.capture(spec)
        ref, _ = self.part(self.spec)
        raw = self.root / ref["log"]
        alias = self.root / "alias"
        os.link(raw, alias)
        for path in (raw, alias, self.path):
            with self.subTest(path=path.name), self.assertRaisesRegex(AtlasError, "distinct paths"):
                save(self.path, self.spec)
                build_capture(self.path, self.repo, self.revision, output=path)
        payload = raw.read_bytes()
        for changed in (payload[:-1], payload + b" ", payload.replace(b"repeat", b"repeax", 1)):
            raw.write_bytes(changed)
            with self.subTest(length=len(changed)), self.assertRaises(AtlasError):
                self.capture(self.spec)
        output = self.root / "existing.json"
        output.write_bytes(b"prior report\n")
        failed = subprocess.run([ROOT / "qatlas", "import-trace", self.path, "--repo", self.repo, "--output", output],
                                capture_output=True, text=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("receipt", failed.stderr)
        self.assertEqual(output.read_bytes(), b"prior report\n")

    def test_malformed_manifest_entries_and_normalized_index(self):
        for parts in (True, None, "file", [], [None], [{"log": False}], [{"log": "publisher.1.jsonl"}]):
            spec = deepcopy(self.spec)
            spec["streams"][0]["segments"] = parts
            with self.subTest(parts=parts), self.assertRaises(AtlasError):
                self.capture(spec)
        spec = deepcopy(self.spec)
        spec["streams"][0]["log"] = "extra.jsonl"
        with self.assertRaisesRegex(AtlasError, "either a single log"):
            self.capture(spec)
        single = self.capture(self.spec)
        bad_versions = dict(single, schema_version=1)
        with self.assertRaises(AtlasError):
            validate_trace(bad_versions, self.revision)
        del single["probe_manifest"]
        with self.assertRaisesRegex(AtlasError, "manifest receipt"):
            validate_trace(single, self.revision)
        for key, value in (("last_seq", 7), ("segment", False), ("dropped", -1),
                           ("complete", False), ("artifact", {"sha256": "0" * 63, "bytes": 12})):
            bad = self.capture()
            bad["processes"][0]["segments"][-1][key] = value
            with self.subTest(key=key), self.assertRaises(AtlasError):
                validate_trace(bad, self.revision)
        bad = self.capture()
        bad["processes"][1]["segments"][0]["artifact"] = bad["processes"][0]["segments"][0]["artifact"]
        with self.assertRaisesRegex(AtlasError, "same raw segment"):
            validate_trace(bad, self.revision)
