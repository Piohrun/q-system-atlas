"""Exercise the single-writer local durability contract using actual native packet bytes."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from fixture import HERE
from publisher import initialize, publish


class SegmentPublication(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"run"
        self.captured=HERE/"recorded/complete"
        manifest=json.loads((self.captured/"manifest.json").read_bytes())
        self.stream,=manifest["streams"]
        initialize(self.root,dict(manifest,streams=[]))

    def packet(self,n,session="synthetic-session"):
        entry=self.stream["segments"][n-1]
        raw=(self.captured/entry["log"]).read_bytes()
        lines=raw.decode().splitlines()
        footer=json.loads(lines[-1])
        token=json.dumps(dict(session=session,footer=footer),separators=(",",":"))
        return dict(token=token,segment=n,lines=lines),raw

    def commit(self,p):
        return publish(self.root,self.stream["id"],self.stream["label"],p)

    def test_only_contiguous_segments_can_be_registered_and_retries_repeat_bytes(self):
        first,raw=self.packet(1)
        second,_=self.packet(2)
        with self.assertRaisesRegex(ValueError,"out of order"):
            self.commit(second)
        self.assertFalse(list(self.root.glob(".writer-*")))
        self.assertEqual(self.commit(first),(first["token"],raw))
        manifest=(self.root/"manifest.json").read_bytes()
        self.assertEqual(self.commit(first),(first["token"],raw))
        self.assertEqual((self.root/"manifest.json").read_bytes(),manifest)
        self.commit(second)
        self.assertEqual(len(json.loads((self.root/"manifest.json").read_bytes())["streams"][0]["segments"]),2)

    def test_reuse_by_fresh_owner_or_corruption_prevents_ack(self):
        p,_=self.packet(1)
        another,_=self.packet(1,"other-session")
        self.commit(p)
        with self.assertRaisesRegex(ValueError,"different writer session"):
            self.commit(another)
        old=self.stream["segments"][0]["log"]
        (self.root/old).write_bytes(b"altered\n")
        with self.assertRaisesRegex(ValueError,"differs"):
            self.commit(p)
        next_packet,_=self.packet(2)
        with self.assertRaisesRegex(ValueError,"Previous segment bytes differ"):
            self.commit(next_packet)
