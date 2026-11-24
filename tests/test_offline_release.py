from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from atlas.demo import fixture_git
from examples.distribution.qualify import verify_demo, verify_sources
from tools import offline_release


class OfflineReleaseTests(unittest.TestCase):
    def test_standalone_demo_carries_selected_notice_and_preserves_legacy_checks(self):
        with TemporaryDirectory() as td:
            source, generated, packaged = [Path(td) / name for name in ("source", "generated", "packaged")]
            for path in (source, generated, packaged):
                path.mkdir()
            for path in (generated, packaged):
                (path / "index.html").write_text("demo")
            (source / "LICENSE").write_text("notice from selected revision")
            verify_demo(generated, packaged, source, {})
            manifest = {"demo_license": "LICENSE"}
            for contents in (None, "unrelated notice"):
                if contents is not None:
                    (packaged / "LICENSE").write_text(contents)
                with self.assertRaisesRegex(ValueError, "source license"):
                    verify_demo(generated, packaged, source, manifest)
            (packaged / "LICENSE").write_bytes((source / "LICENSE").read_bytes())
            verify_demo(generated, packaged, source, manifest)

    def test_archive_comes_from_committed_bytes_and_preserves_modes(self):
        with TemporaryDirectory() as td:
            work = Path(td)
            repo = work / "source"
            git = fixture_git(repo)
            (repo / "engine.q").write_text("work:{x+1};\n")
            (repo / "runner").write_text("#!/bin/sh\nexit 0\n")
            (repo / "runner").chmod(0o755)
            git("add", ".")
            git("commit","-qm","stable")
            ref = git("rev-parse","HEAD")
            (repo / "engine.q").write_text("working copy\n")
            (repo / "notes").write_text("untracked\n")
            a = offline_release.tracked_sources(repo,ref,work/"stage")
            for i, entries in enumerate([a, list(reversed(a))]):
                dst = work/f"source-{i}.zip"
                offline_release.archive(dst,entries,"q-system-atlas/")
                self.assertEqual(verify_sources(dst,repo,ref),2)
                with ZipFile(dst) as z:
                    self.assertEqual(z.read("q-system-atlas/engine.q"), b"work:{x+1};\n")
            self.assertEqual((work/"source-0.zip").read_bytes(),(work/"source-1.zip").read_bytes())
            # Preserve mode is part of the source check, even if all bytes still match.
            altered = [(n,p,0o644) for n,p,m in a]
            offline_release.archive(work/"bad.zip",altered,"q-system-atlas/")
            with self.assertRaisesRegex(ValueError,"mode or bytes"):
                verify_sources(work/"bad.zip",repo,ref)

    def test_failed_build_leaves_destination_absent_and_existing_outputs_intact(self):
        with TemporaryDirectory() as td:
            work = Path(td)
            repo = work/"repo"
            git = fixture_git(repo)
            (repo/"source.q").write_text("worker:{x};\n")
            git("add",".")
            git("commit","-qm","fixture")
            dest = work/"release"
            with patch.object(offline_release,"PROJECT",repo), patch.object(offline_release,"archive",side_effect=OSError("disk error")):
                with self.assertRaisesRegex(OSError,"disk error"):
                    offline_release.package("HEAD",dest)
                self.assertFalse(dest.exists())
                self.assertFalse(list(work.glob(".atlas-distribution-*")))
                dest.mkdir()
                (dest/"record").write_text("preserve")
                with self.assertRaisesRegex(ValueError,"new output"):
                    offline_release.package("HEAD",dest)
                self.assertEqual((dest/"record").read_text(),"preserve")
