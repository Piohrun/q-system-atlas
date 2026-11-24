from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.eod_checkpoint import take


class FileCheckpointTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.table = self.root / "17/trades"
        self.table.mkdir(parents=True)
        for path, data in ((".d", b"header"), ("qty", b"quantities"), ("nested#", b"auxiliary")):
            (self.table/path).write_bytes(data)
        (self.root/"deskdomain").write_bytes(b"symbols")
        (self.root/"other").write_bytes(b"unwatched data")

    def test_real_cli_budgets_and_scope(self):
        root = Path(__file__).resolve().parents[1]
        out = subprocess.check_output([root/"qatlas", "eod-checkpoint", "--root", self.root, "--table", "17/trades",
                                       "--table", "18/trades", "--domain", "deskdomain"])
        checkpoint = json.loads(out)
        self.assertEqual(set(checkpoint["files"]), {"17/trades/.d","17/trades/qty","17/trades/nested#","deskdomain"})
        self.assertEqual(checkpoint["files"]["17/trades/.d"], dict(bytes=6,sha256=sha256(b"header").hexdigest()))
        self.assertEqual([t["status"] for t in checkpoint["tables"]], ["unavailable","absent"])
        with self.assertRaisesRegex(ValueError,"byte budget"):
            take(self.root, ["17/trades"], [], 5)

    def test_optional_metadata_needs_physical_receipts_for_this_partition(self):
        meta=dict(partition="17",table="trades",status="readable",row_count=3,virtual_columns=["int"],
                  physical_columns=[dict(name="qty",q_type=7,enum_domain=None,attribute="")])
        report=take(self.root,["17/trades"],[],50,[meta])
        self.assertEqual(report["tables"][0]["row_count"],3)
        (self.table/".d").unlink()
        with self.assertRaisesRegex(ValueError,"observed .d"):
            take(self.root,["17/trades"],[],50,[meta])
        with self.assertRaisesRegex(ValueError,"says absent"):
            take(self.root,["17/trades"],[],50,[dict(partition="17",table="trades",status="absent",reason="absent")])

    def test_special_files_and_unselected_symlinks(self):
        (self.root/"unselected").symlink_to(self.root/"other")
        take(self.root,["17/trades"],[],50)
        (self.table/"extra").symlink_to(self.root/"other")
        with self.assertRaisesRegex(ValueError,"regular EOD file"):
            take(self.root,["17/trades"],[],50)
        (self.table/"extra").unlink()
        os.mkfifo(self.table/"queue")
        with self.assertRaisesRegex(ValueError,"regular EOD file"):
            take(self.root,["17/trades"],[],50)
        with self.assertRaisesRegex(ValueError,"path component"):
            take(self.root,["../other"],[],50)

    def test_change_during_read_discards_checkpoint(self):
        from unittest.mock import patch
        original=os.read
        altered=False
        def change(fd, limit):
            nonlocal altered
            data=original(fd, limit)
            if data==b"quantities" and not altered:
                (self.table/"qty").write_bytes(b"different")
                altered=True
            return data
        with patch("atlas.eod_checkpoint.os.read",side_effect=change):
            with self.assertRaisesRegex(ValueError,"changed while reading"):
                take(self.root,["17/trades"],[],50)
