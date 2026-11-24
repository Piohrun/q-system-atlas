import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git


class GapTests(unittest.TestCase):
    def test_diff_counts_with_source_digest_utf8_columns_and_excluded_files(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            git = fixture_git(repo)
            source = '.desk.inspect:{[args] note:"€";value args};\n'
            file = repo / "risk.q"
            file.write_text(source)
            (repo / "broken.q").write_text("unfinished:{[\n")
            (repo / ".qatlas.json").write_text('{"schema_version":1,"processes":{"Risk":["*.q"]}}')
            git("add", ".")
            git("commit", "-qm", "base")
            file.write_text('/ moved below one more line\n' + source + '.desk.route:{[h;t;m] neg[h] (`upd;t;m)};\n')
            git("add", ".")
            git("commit", "-qm", "head")
            args = [Path(__file__).resolve().parents[1] / "qatlas", "gaps", "--repo", repo, "--process", "Risk",
                    "--base", "HEAD~", "--format", "json"]
            doc = json.loads(subprocess.check_output(args))
            self.assertEqual(doc["head"]["withheld_files"], ["broken.q"])
            old, = doc["base"]["sites"]
            self.assertEqual(old["side"], "base")
            self.assertEqual(old["column"], source.encode().index(b"value") + 1)
            self.assertIn("end_column", old)
            self.assertEqual(old["blob"], git("rev-parse", "HEAD~:risk.q"))
            self.assertEqual(old["source_excerpt"], source.rstrip())
            self.assertIn("symbol", doc["head"]["evidence_needed"]["unresolved-value"])
            self.assertEqual([(r["kind"], len(r["base_sites"]), len(r["head_sites"])) for r in doc["count_changes"]],
                             [("unresolved-peer", 0, 1)])
            # Scope follows the committed process map and records its blob.
            self.assertEqual(doc["head"]["manifest_blob"], git("rev-parse", "HEAD:.qatlas.json"))
            self.assertEqual(doc["head"]["files_in_scope"], 2)
