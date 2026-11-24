from copy import deepcopy
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from atlas.repository import AtlasError
from atlas.trace_coverage import from_store, format_text, process_coverage
from examples.trace_coverage.baseline import ROOT, populate


class DetachedRecordingCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        work = Path(temp.name)
        source = work / "producer"
        source.mkdir()
        cls.store = work / "evidence.sqlite"
        cls.rev, _ = populate(ROOT / "qatlas", source, cls.store)
        shutil.rmtree(source)

    def get(self, run, **opts):
        return from_store(self.store, "booking", self.rev, run, **opts)

    def test_native_restart_reuses_first_receipt_without_double_counting(self):
        d = self.get("bounded-crash")
        first, second = d["processes"]
        self.assertEqual((first["process"], second["process"]), ("book@1", "book@2"))
        self.assertEqual(first["status"], "checkpointed prefix")
        self.assertEqual(first["totals"], dict(attempted=2, recorded=2, missing=0, reported_drops=0, complete=False))
        self.assertEqual(len(first["observations"]), 2)
        self.assertEqual(first["segments"][0]["attachment_ids"], [a["attachment_id"] for a in d["attachments"]])
        self.assertEqual((second["status"], second["totals"]["attempted"]), ("finished recording",3))
        self.assertIn("Later attempts and losses are unknown.", format_text(d))
        self.assertEqual(len(self.get("bounded-crash", process="book@2")["attachments"]), 1)
        page, = self.get("bounded-crash", process="book@2", limit=1, offset=1)["processes"]
        self.assertEqual((page["segment_count"], len(page["segments"]), page["segments"][0]["segment"]), (2,1,2))

    def test_zero_markers_and_unknown_or_wrong_scope(self):
        for run, expected in (("lost-markers", 3), ("empty-checkpoint", 0)):
            entry, = self.get(run)["processes"]
            self.assertEqual(entry["totals"], dict(attempted=expected, recorded=0, missing=expected,
                                                    reported_drops=expected, complete=False))
        for data in (self.get("no run"), self.get("bounded-crash", process="no such process")):
            self.assertEqual(data["attachments"], [])
            self.assertIn("No matching process", format_text(data))
        for opts in (dict(limit=0), dict(offset=-1), dict(limit=501), dict(rules="bad")):
            with self.subTest(opts=opts), self.assertRaises(AtlasError):
                self.get("bounded-crash", **opts)

    def test_conflicting_receipts_conditions_and_unindexed_old_summaries(self):
        p = self.get("bounded-crash", process="book@2")["processes"][0]
        a = dict(attachment_id="first", producer="native")
        b = dict(attachment_id="second", producer="native")
        parts = [{k:v for k,v in entry.items() if k != "attachment_ids"} for entry in p["segments"]]
        finish = dict(id="book@2", label="worker", last_seq=3, dropped=0, missing=0, complete=True, segments=parts)
        prefix = dict(finish, last_seq=2, complete=False, segments=parts[:1])
        def report(left, right, writer=b):
            return process_coverage("book@2", [(a,left), (writer,right)], 50, 0)
        same = report(prefix,finish)
        self.assertEqual((same["segment_count"], same["totals"]["attempted"]), (2,3))
        self.assertEqual(report(finish,prefix)["totals"], same["totals"])
        conflict = deepcopy(finish)
        conflict["segments"][0]["artifact"]["sha256"] = "0" * 64
        disputed = report(prefix,conflict)
        self.assertEqual((disputed["status"], disputed["conflict"]["segment"], disputed["totals"]),
                         ("conflicting segments", 1, None))
        self.assertEqual(len(disputed["conflict"]["claims"]), 2)
        self.assertEqual(report(prefix,finish,dict(b,runtime="other"))["status"], "incompatible recording conditions")
        legacy = dict(finish)
        del legacy["segments"]
        mixed = report(legacy,prefix)
        self.assertEqual(mixed["totals"]["attempted"], 2)
        self.assertIn("Only the attachments with segment receipts", mixed["limitations"][0])
        self.assertIsNone(report(legacy,legacy)["totals"])
        single = process_coverage("book@2", [(a,legacy)], 50, 0)
        self.assertEqual((single["status"], single["totals"]["attempted"]), ("individual process summaries",3))
