import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.release_impact.demo import build
from atlas.map_release_view import process_anchor


class ReleaseReviewWorkflow(unittest.TestCase):
    def test_bundle_explains_code_asset_and_remote_contract_changes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / "work"
            work.mkdir()
            out = root / "review"
            build(out, work)
            review = json.loads((out/"data/review.json").read_bytes())
            scopes = {s["name"]: s for s in review["map_delta"]["scopes"]}
            self.assertEqual(scopes["Pricing"]["base"]["sha256"], scopes["Pricing"]["head"]["sha256"])
            self.assertIn("trade.px", [e["target"] for e in scopes["Book"]["added"]])
            processes = {p["process"]: p for p in review["release_impact"]["processes"]}
            self.assertEqual(processes["Book"]["status"], "reload-review")
            self.assertTrue(processes["Book"]["base"]["complete"])
            self.assertTrue(processes["Book"]["incomplete_evidence"])
            self.assertGreater(processes["Book"]["base"]["analysis_gap_count"], 0)
            self.assertEqual(processes["Pricing"]["source_status"], "reload-review")
            self.assertEqual(processes["Pricing"]["status"], "uncertain")
            self.assertEqual([r["match"] for r in processes["Pricing"]["deployed"]], ["base", "unverified"])
            risk = processes["Risk"]
            self.assertEqual(risk["base"]["release_sha256"], risk["head"]["release_sha256"])
            self.assertEqual((risk["status"], risk["peers"]), ("contract-review", ["Feed"]))
            self.assertEqual(processes["Mirror"]["status"], "uncertain")
            self.assertEqual(processes["Audit"]["status"], "no-known-change")
            doc = (out/"review.html").read_text()
            for section in ("map-delta", "release-impact"):
                self.assertIn(f'id="{section}"', doc)
                self.assertIn(f'href="review.html#{section}"', (out/"index.html").read_text())
            self.assertIn('id="' + process_anchor("Pricing") + '"', doc)
