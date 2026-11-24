"""The staged parser must preserve source evidence, including across warm cache hits."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from atlas.demo import create_demo
from atlas.prepare_parser import prepare, verify_bundle
from atlas.repository import AtlasError

ROOT = Path(__file__).resolve().parents[1]


class PreparedParserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name)
        cls.staged = prepare(cls.root / "prepared")
        cls.project = cls.root / "project"
        cls.base, cls.head = create_demo(cls.project, system=True)
        cls.commands = cls.root / "analyst-tools"
        cls.commands.mkdir()
        for name in ("git", "tree-sitter"):
            (cls.commands / name).symlink_to(shutil.which(name))

    def review(self, env, db, check=True):
        return subprocess.run([sys.executable, ROOT / "qatlas", "review", "--repo", self.project, "--base", self.base,
                               "--head", self.head, "--format", "json", "--cache", db],
                              cwd=self.project, env=env, capture_output=True, check=check)

    def test_identical_modes_and_cache_without_compiler(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            root = Path(tmp)
            ordinary = dict(os.environ)
            ordinary.pop("QATLAS_PARSER_DIR", None)
            baseline = self.review(ordinary, root / "build-cache").stdout
            (self.project / ".qatlas-parser").mkdir(exist_ok=True)
            (self.project / ".qatlas-parser" / "manifest.json").write_text("{}")
            analyst = dict(ordinary, PATH=str(self.commands))
            self.assertIsNone(shutil.which("cc", path=analyst["PATH"]))
            missing = self.review(analyst, root / "unused-cache", check=False)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn(b"Missing cc", missing.stderr)
            analyst["QATLAS_PARSER_DIR"] = str(self.staged)
            self.assertEqual(self.review(analyst, root / "build-cache").stdout, baseline)
            self.assertEqual(self.review(analyst, root / "other-cache").stdout, baseline)
            # The library must still be checked on a fully warm cache.
            bad = root / "corrupt"
            shutil.copytree(self.staged, bad)
            (bad / "q.so").write_bytes(b"invalid")
            analyst["QATLAS_PARSER_DIR"] = str(bad)
            rejected = self.review(analyst, root / "build-cache", check=False)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"SHA-256 differs", rejected.stderr)

    def test_incompatible_or_incomplete_bundles_are_rejected_before_loading(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            target = Path(tmp) / "copy"
            shutil.copytree(self.staged, target)
            original = (target / "manifest.json").read_text()
            for field, value in [("kind", "other"), ("schema_version", True), ("language_abi", 14),
                                 ("platform", {"machine": "other"}), ("tree_sitter_cli", "other release"),
                                 ("grammar_sources", {})]:
                with self.subTest(field=field):
                    manifest = json.loads(original)
                    manifest[field] = value
                    (target / "manifest.json").write_text(json.dumps(manifest))
                    with patch("atlas.prepare_parser._probe", side_effect=AssertionError("unexpected load")):
                        with self.assertRaisesRegex(AtlasError, field):
                            verify_bundle(target)
            (target / "manifest.json").write_text(original)
            (target / "q.so").unlink()
            (target / "q.so").symlink_to(self.staged / "q.so")
            with self.assertRaisesRegex(AtlasError, "regular"):
                verify_bundle(target)
            with self.assertRaisesRegex(AtlasError, "absolute"):
                verify_bundle(Path(".qatlas-parser"))

    def test_library_loader_probe_rejects_unusable_bytes(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            target = Path(tmp) / "copy"
            shutil.copytree(self.staged, target)
            manifest = json.loads((target / "manifest.json").read_text())
            (target / "q.so").write_bytes(b"not a shared library")
            manifest["library_sha256"] = hashlib.sha256((target / "q.so").read_bytes()).hexdigest()
            (target / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaisesRegex(AtlasError, "could not load"):
                verify_bundle(target)

    def test_atomic_idempotent_preparation_and_preservation(self):
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            dst = Path(tmp) / "prepared"
            with ThreadPoolExecutor(2) as workers:
                self.assertEqual(list(workers.map(prepare, (dst, dst))), [dst, dst])
            with patch("atlas.prepare_parser.compile_grammar", side_effect=AssertionError("unnecessary build")):
                self.assertEqual(prepare(dst), dst)
            kept = Path(tmp) / "other"
            kept.mkdir()
            (kept / "notes.txt").write_text("retain")
            with self.assertRaisesRegex(AtlasError, "regular"):
                prepare(kept)
            self.assertEqual((kept / "notes.txt").read_text(), "retain")
