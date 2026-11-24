import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.replay_matrix.check import create_fixture, HERE, verify


class NativeMatrixTests(unittest.TestCase):
    def test_application_oracle_and_missing_receive(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            rev = create_fixture(repo)
            data = json.loads((HERE / "recorded/trace.json").read_bytes())
            app = json.loads((HERE / "recorded/application.json").read_bytes())
            self.assertEqual(rev, data["revision"])
            result = verify(repo, data, app["instrumented"], app["control"])
            self.assertTrue(all(s["verified"] for s in result["sources"]))
            self.assertTrue(all(s["complete"] and s["dropped"] == 0 for s in result["processes"]))
            self.assertEqual(len(result["limitations"]), 1)
            self.assertNotIn("ack-only", [d["correlation"] for d in result["deliveries"]])
            self.assertEqual([e["correlation"] for e in result["events"]
                              if e["kind"] == "insert" and e["process"] == "book-b@2"], ["fanout", "ack-only"])
            damaged = copy.deepcopy(app["instrumented"])
            damaged["sinks"]["book-b@1"]["errors"] = 0
            with self.assertRaisesRegex(ValueError, "outcomes"):
                verify(repo, data, damaged, app["control"])
