import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import parse_qs, urlsplit

from atlas.repository import AtlasError
from atlas.source_browser import available_link, bundle_citations, render_source, search, source_model
from atlas.workspace import snapshots

ROOT = Path(__file__).resolve().parents[1]


class SourceBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        path = cls.repo
        def git(*args):
            subprocess.run(["git", "-C", path, "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
                            "-c", "user.name=Source", "-c", "user.email=src@example.invalid", *args], check=True, capture_output=True)
        git("init", "-q", "--template=")
        (path / "a & +#.q").write_text('/ € JUMP\n.book.f:{x+1}\n')
        (path / "absent.q").write_text('/ head replaced this file')
        (path / "opaque.q").write_bytes(b'\x00JUMP')
        (path / "real.q").write_text('/ plain\r\n')
        (path / "link.q").symlink_to("real.q")
        (path / "empty.q").write_bytes(b'')
        (path / "a & +#.q.copy.q").write_text('/ € JUMP\n.book.f:{x+1}\n')
        git("add", "."); git("commit", "-qm", "base")
        (path / "a & +#.q").write_text('/ € JUMP\n.book.f:{x+2}\n/ </script> JUMP\n')
        (path / "absent.q").unlink()
        (path / "recovery.q").write_text('/ JUMP\n.unclosed:{')
        git("add", "-A"); git("commit", "-qm", "head")
        # Local worktree changes must never enter either view.
        (path / "real.q").write_text('JUMP unrelated working copy')
        cls.before, cls.after = snapshots(path, ["HEAD~", "HEAD"])
        cls.model = source_model(cls.before, cls.after)

    def test_exact_git_search_preserves_byte_columns_and_reports_skips(self):
        got = search(self.repo, "HEAD", "JUMP", limit=2)
        self.assertEqual(got["matching_lines"], 4)
        self.assertEqual(got["omitted"], 2)
        self.assertEqual(got["matches"][0]["column"], 7)
        self.assertEqual({r["path"] for r in got["skipped"]}, {"opaque.q", "link.q"})
        self.assertEqual(search(self.repo, "HEAD", "jump")["matching_lines"], 0)
        self.assertEqual(search(self.repo, "HEAD", "JUMP", path="recovery.q")["matches"][0]["line"], 1)
        with self.assertRaises(AtlasError):
            search(self.repo, "HEAD", "JUMP", path="absent.q")
        for needle, limit in (("", 50), ("\n", 5), ("x", 0), ("x", 1001)):
            with self.assertRaises(AtlasError): search(self.repo, "HEAD", needle, limit=limit)

    def test_bundle_retains_raw_source_with_deduplication_and_change_ranges(self):
        model = self.model
        row = model["paths"]["a & +#.q"]
        self.assertEqual(row["edits"], [[1, 2, 1, 3]])
        self.assertEqual(row["base"]["oid"], model["paths"]["a & +#.q.copy.q"]["head"]["oid"])
        unchanged = model["paths"]["real.q"]
        self.assertEqual(unchanged["change"], "unchanged")
        self.assertEqual(model["blobs"][unchanged["head"]["oid"]]["lines"], ["/ plain\r"])
        self.assertTrue(model["paths"]["recovery.q"]["head"]["analysis_withheld"])
        self.assertTrue(model["paths"]["opaque.q"]["head"]["unavailable"])
        self.assertEqual(model["paths"]["absent.q"]["change"], "removed")
        source = render_source(model)
        self.assertNotIn('/ </script> JUMP', source)
        self.assertIn("Content-Security-Policy", source)
        self.assertNotIn("https://", source)

    def test_bundle_citations_check_revision_line_and_encode_special_paths(self):
        self.assertIsNone(available_link("base", "absent.q", 1))
        with bundle_citations(self.model):
            href = available_link("head", "a & +#.q", 2)
            self.assertEqual(parse_qs(urlsplit(href).fragment),
                             dict(path=["a & +#.q"], side=["head"], line=["2"]))
            for side, path, n in (("base", "recovery.q", 1), ("head", "opaque.q", 1), ("head", "real.q", 2),
                                  ("head", "empty.q", 1), ("head", "link.q", 1)):
                self.assertIsNone(available_link(side, path, n))
            self.assertIsNotNone(available_link("head", "recovery.q", 1))
        self.assertIsNone(available_link("head", "a & +#.q", 2))

    def test_search_cli_needs_only_git_and_python(self):
        import os, shutil
        with TemporaryDirectory() as tmp:
            for name in ("python3", "git"):
                Path(tmp, name).symlink_to(shutil.which(name))
            res = subprocess.run([ROOT / "qatlas", "search", "JUMP", "--repo", self.repo, "--format", "json"],
                                 env=dict(os.environ, PATH=tmp), capture_output=True, text=True, check=True)
            self.assertEqual(json.loads(res.stdout)["matching_lines"], 4)


if __name__ == "__main__":
    unittest.main()
