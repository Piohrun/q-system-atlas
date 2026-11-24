from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

from tools import toolchain_stage as tool


class ToolchainTests(unittest.TestCase):
    def test_mismatched_vendor_bytes_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'Wrong size or SHA-256'):
            tool.verify(tool.CLI,b'different content')

    def test_incomplete_transfer_or_existing_installation_remains_untouched(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            transfer=root/'transfer.zip'
            with ZipFile(transfer,'w') as z:
                z.writestr('unrecognized','example')
            target=root/'install'
            with self.assertRaisesRegex(ValueError,'archive contents'):
                tool.install(transfer,target)
            self.assertFalse(target.exists())
            target.mkdir()
            (target/'record').write_text('original')
            with self.assertRaisesRegex(ValueError,'new output'):
                tool.install(transfer,target)
            self.assertEqual((target/'record').read_text(),'original')

    def test_python_310_platform_zstd_fallback_checks_decoded_size(self):
        payload=bytes.fromhex('28b52ffd200c61000073746167656420696e707574')
        try:
            actual=tool.platform_zstd(payload,12)
        except OSError:
            self.skipTest('This optional Fedora staging test needs the platform libzstd')
        self.assertEqual(actual,b'staged input')
        with self.assertRaisesRegex(ValueError,'output size'):
            tool.platform_zstd(payload,5)
