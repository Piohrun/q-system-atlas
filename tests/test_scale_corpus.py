import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.source_browser import search
from atlas.workspace import snapshot
from examples.scale_corpus.generator import generate
from examples.scale_corpus.measure import ROOT


class ScaleCorpusTests(unittest.TestCase):
    def test_small_fixture_runs_through_normal_cli_and_repeats(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "one"
            spec = generate(repo, 2)
            self.assertEqual(spec, generate(root / "two", 2))
            snap = snapshot(repo, spec["head"])
            self.assertEqual((len(snap.blobs), len(snap.definitions), snap.diagnostics), (16, 64, []))
            self.assertEqual(len(set(snap.blobs.values())), 16)
            got = subprocess.check_output([ROOT / "qatlas", "review", "--repo", repo, "--base", spec["base"],
                                           "--head", spec["head"], "--format", "json"])
            report = json.loads(got)
            change, = report["changes"]
            self.assertEqual((change["name"],change["path"]),(".s0000.allow",spec["changed_paths"][0]))
            self.assertIn(".s0000.ready", {d["name"] for d in change["callers"]})
            self.assertTrue(any(r["kind"]=="unresolved-peer" and r["name"]==".s0000.push" for r in report["unresolved_sites"]))
            for needle, n in ((".s0000.allow:{",1), ("(neg h)",2)):
                data = search(repo,spec["head"],needle,limit=1)
                self.assertEqual((data["matching_lines"], data["omitted"]), (n,n-1))
            with self.assertRaisesRegex(ValueError,"fresh directory"):
                generate(repo, 2)
            with self.assertRaisesRegex(ValueError,"625 shards"):
                generate(root/"invalid", 626)


if __name__ == "__main__":
    unittest.main()
