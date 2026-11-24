from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.capture_sources import inspect
from atlas.demo import fixture_git
from atlas.repository import AtlasError
from atlas.runtime import _location, _source_map


class SourceLineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name) / "fixture"
        git = fixture_git(cls.root)
        files = {"name[1].q": b"/ note\rinside comment\r\nf:{x}\n", "stream.txt": b"z"*(256*1024-1) + "€".encode() + b"\nend",
                 "large.q": (b"/ comment\n"*420000)+b"/\x00", "broken.q":b"f:{x}\n/\xff\n", "empty.q":b""}
        for name, data in files.items():
            (cls.root/name).write_bytes(data)
        (cls.root/"linked.q").symlink_to("name[1].q")
        git("add",".")
        git("commit","-qm","Line endings and source aliases")
        cls.revision = git("rev-parse","HEAD")
        cls.raw = dict(files, **{"linked.q":b"name[1].q"})

    def test_lines_follow_lf_offsets_in_the_committed_file(self):
        def descriptor(key):
            return dict(id=key,path="name[1].q",scope="revision",sha256=sha256(self.raw["name[1].q"]).hexdigest())
        sites = _source_map(dict(sources=[descriptor("a"),descriptor("b")]),self.revision,self.root)
        self.assertEqual(sites["a"]["lines"],2)
        self.assertEqual(sites["b"]["lines"],2)
        self.assertEqual(_location(dict(source="a",line=2),sites),dict(source="a",line=2))
        with self.assertRaisesRegex(AtlasError,"outside verified source"):
            _location(dict(source="b",line=3),sites)
        self.assertEqual(inspect(self.root,self.revision,"empty.q")[1]["lines"],0)
        self.assertEqual(inspect(self.root,self.revision,"stream.txt")[1],dict(verified=True,lines=2))

    def test_digest_can_match_without_a_trustworthy_source_location(self):
        for name in ("linked.q","broken.q","large.q"):
            with self.subTest(name=name):
                actual, info = inspect(self.root,self.revision,name)
                self.assertEqual(actual,sha256(self.raw[name]).hexdigest())
                self.assertFalse(info["verified"])
                self.assertTrue(info["digest_verified"])
                self.assertNotIn("lines",info)
        with self.assertRaisesRegex(AtlasError,"No committed"):
            inspect(self.root,self.revision,"absent.q")
