from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.history import build_history
from atlas.history_view import render_html, render_text
from examples.capability_history.fixture import LABEL, create


class CapabilityHistoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)/"app"
        cls.c = create(cls.repo)
        cls.doc = build_history(cls.repo,LABEL,cls.c["base"],cls.c["removed"],kind="capability")
        cls.events = {e["revision"]:e["changes"] for e in cls.doc["events"]}

    def test_transient_named_write_survives_revert_but_unrelated_changes_do_not(self):
        self.assertEqual(self.doc["transitions_examined"],10)
        self.assertEqual(list(self.events),[self.c[k] for k in ("writer","revert","guide","broaden","repeat","recover","catalog_only","removed")])
        for step in ("writer","revert"):
            change, = self.events[self.c[step]]
            self.assertEqual(change["change"],"q syntax changed")
            self.assertEqual(change["path"],"close.q")
            self.assertEqual(change["first_edit"]["after"]["line"],1)
        self.assertIn("from `trade",self.events[self.c["writer"]][0]["after"][0]["excerpt"])
        self.assertNotIn("from `trade",self.events[self.c["revert"]][0]["after"][0]["excerpt"])

    def test_manifest_changes_reference_exact_blob_and_escape_both_pointers(self):
        change, = self.events[self.c["guide"]]
        b,a = (change["declarations"][s] for s in ("before","after"))
        self.assertNotEqual(b["blob"],a["blob"])
        self.assertEqual(a["patterns_pointer"],"/capabilities/Rates ~1 close~0out")
        self.assertEqual(a["catalog_pointer"],"/catalog/Rates ~1 close~0out")
        self.assertEqual(b["value"]["catalog"]["owner"],"Rates desk")
        self.assertEqual(a["value"]["catalog"]["tests"],["close named state","close row count"])
        self.assertIn("Declared tests · close named state, close row count",render_html(self.doc))
        self.assertIn("Owner · Rates operations",render_text(self.doc))

    def test_catalog_existence_is_separate_from_matching_implementations(self):
        broad = self.events[self.c["broaden"]]
        self.assertEqual([r["change"] for r in broad],["capability declaration changed","source joined capability"])
        self.assertEqual(broad[1]["owner"],".desk.reconcile")
        retired = self.events[self.c["catalog_only"]]
        self.assertEqual(sum(r["change"]=="source left capability" for r in retired),2)
        self.assertIsNotNone(retired[0]["declarations"]["after"]["value"]["catalog"])
        self.assertIsNone(self.doc["head_state"]["declaration"]["value"])
        self.assertEqual(self.doc["head_state"]["sites"],[])

    def test_ambiguous_binding_retains_coverage_then_recovers(self):
        for event in ("repeat","recover"):
            changes=self.events[self.c[event]]
            self.assertIn("binding or source uncertain",[r["change"] for r in changes])
            self.assertIn("matching repeated bindings changed",[r["change"] for r in changes])
        coverage = next(p for p in self.doc["coverage"] if p["revision"]==self.c["repeat"])
        self.assertEqual(coverage["withheld_bindings"],[dict(path="checks.q",name=".desk.reconcile")])

    def test_file_filter_keeps_the_global_declaration_and_limits_implementation(self):
        doc=build_history(self.repo,LABEL,self.c["guide"],self.c["broaden"],kind="capability",path="close.q")
        self.assertEqual([r["change"] for r in doc["events"][0]["changes"]],["capability declaration changed"])
        self.assertEqual([r["path"] for r in doc["head_state"]["sites"]],["close.q"])
