"""Run the Jenkins agent's actual shell stages on the two-revision system fixture."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from xml.etree import ElementTree as ET

from atlas.demo import create_demo

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "examples/jenkins/review.sh"
EVIDENCE = ROOT / "examples/system/evidence"


@unittest.skipUnless(all(shutil.which(t) for t in ("tree-sitter", "git", "bash", "cc")), "needs Atlas parser tools")
class PipelineRecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.repo = Path(cls.tmp.name, "existing checkout")
        cls.base, cls.head = create_demo(cls.repo, system=True)

    def stage(self, name, **settings):
        env = {k: v for k, v in os.environ.items() if not k.startswith("ATLAS_")}
        env.update(ATLAS_HOME=str(ROOT), ATLAS_BASE=self.base, WORKSPACE=str(self.repo), BUILD_NUMBER="7")
        env.update({key: str(value) for key, value in settings.items()})
        return subprocess.run([SCRIPT, name], env=env, cwd=self.repo, capture_output=True, text=True)

    def collect(self, **settings):
        proc = self.stage("collect", **settings)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        directory = self.repo / proc.stdout.strip()
        self.assertIn("<html", (directory / "review.html").read_text())
        self.assertGreater((directory / "review.txt").stat().st_size, 0)
        review = json.loads((directory / "review.json").read_bytes())
        self.assertEqual([review["base"], review["head"]], [self.base, self.head])
        return directory, review

    def test_two_real_resq_runs_and_observations(self):
        directory, review = self.collect(
            ATLAS_BASE_RESULTS=EVIDENCE / "base", ATLAS_HEAD_RESULTS=EVIDENCE / "head",
            ATLAS_BASE_STATE=EVIDENCE / "base/state.json", ATLAS_HEAD_STATE=EVIDENCE / "head/state.json",
            ATLAS_BASE_TRACE=ROOT / "examples/replay/base-trace.json", ATLAS_HEAD_TRACE=ROOT / "examples/replay/trace.json")
        self.assertEqual(review["evidence"]["head"]["tests"][0]["functions"], [".desk.reprice"])
        self.assertTrue(review["measurement_changes"])
        self.assertEqual(review["profiles"]["pairs"][0]["function"], ".desk.reprice")
        self.assertEqual(self.stage("check-head", ATLAS_REVIEW_DIR=directory.name).returncode, 0)

    def test_junit_failure_remains_available_for_archiving(self):
        source = self.repo / "head results.xml"
        suite = ET.Element("testsuite", name="Assessment", tests="1", failures="1")
        case = ET.SubElement(suite, "testcase", classname="Exposure", name="limit")
        ET.SubElement(case, "failure", message="Exceeded")
        ET.ElementTree(suite).write(source, encoding="utf-8", xml_declaration=True)
        directory, review = self.collect(ATLAS_HEAD_JUNIT=source.name)
        self.assertEqual((directory / "junit.xml").read_bytes(), source.read_bytes())
        self.assertEqual(review["evidence"]["head"]["tests"][0]["status"], "fail")
        gate = self.stage("check-head", ATLAS_REVIEW_DIR=directory.name)
        self.assertEqual(gate.returncode, 1)
        self.assertIn("Assessment / Exposure / limit", gate.stdout)
        self.assertTrue((directory / "review.html").is_file())

    def test_source_only_and_runner_status(self):
        directory, review = self.collect()
        self.assertIsNone(review["evidence"]["head"])
        self.assertEqual(self.stage("check-head", ATLAS_REVIEW_DIR=directory.name).returncode, 0)
        failed = self.stage("check-head", ATLAS_REVIEW_DIR=directory.name, ATLAS_HEAD_EXIT=17)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("17", failed.stdout)
        retry, repeated = self.collect()
        self.assertNotEqual(directory, retry)
        self.assertEqual(review, repeated)

    def test_invalid_ref_or_mismatched_evidence_produces_no_bundle(self):
        before = set(self.repo.glob("atlas-review-*"))
        bad = self.stage("collect", ATLAS_BASE='no-such;touch marker')
        self.assertNotEqual(bad.returncode, 0)
        self.assertFalse((self.repo / "marker").exists())
        mismatch = self.stage("collect", ATLAS_HEAD_RESULTS=EVIDENCE / "base")
        self.assertNotEqual(mismatch.returncode, 0)
        self.assertIn("differs from the requested Git revision", mismatch.stderr)
        self.assertEqual(set(self.repo.glob("atlas-review-*")), before)


if __name__ == "__main__":
    unittest.main()
