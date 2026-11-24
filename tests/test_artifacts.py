import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import create_demo, EXAMPLES
from atlas.evidence import load_junit
from atlas.render import render_html, render_text


class ArtifactReceiptTests(unittest.TestCase):
    def test_original_bytes_of_each_evidence_file(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            base, head = create_demo(repo, system=True)
            directory = EXAMPLES / "system/evidence/head"
            inputs = {"resq_report": directory / "test-results.json", "resq_coverage": directory / "coverage.json",
                      "state": directory / "state.json", "trace": EXAMPLES / "replay/trace.json"}
            # Same decoded state, different bytes including CRLF and leading whitespace.
            filename = Path(tmp) / "sensitive-machine-name.json"
            filename.write_bytes(b" \r\n" + inputs["state"].read_bytes())
            inputs["state"] = filename
            cmd = [EXAMPLES.parent / "qatlas", "review", "--repo", repo, "--base", base, "--head", head,
                   "--head-report", inputs["resq_report"], "--head-coverage", inputs["resq_coverage"],
                   "--head-state", filename, "--head-trace", inputs["trace"], "--format", "json"]
            raw = subprocess.check_output(cmd)
            review = json.loads(raw)
            self.assertNotIn(filename.name.encode(), raw)
            expected = {}
            for role, path in inputs.items():
                data = path.read_bytes()
                expected[role] = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
            self.assertEqual(review["artifacts"], dict(base={}, head=expected))
            self.assertIn("trade.px", str(review["observations"]))
            for output in (render_html(review), render_text(review)):
                for receipt in expected.values():
                    self.assertIn(receipt["sha256"], output)
            junit = Path(tmp) / "suite.xml"
            xml = b'<testsuite><testcase name="price" /></testsuite>\r\n'
            junit.write_bytes(xml)
            parsed = load_junit(junit, head)
            self.assertEqual(parsed["artifacts"]["junit"], dict(bytes=len(xml), sha256=hashlib.sha256(xml).hexdigest()))
