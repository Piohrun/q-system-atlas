from copy import deepcopy
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.import_trace import _read_stream
from atlas.repository import AtlasError
from atlas.runtime import validate_trace
from examples.reconnect.native import HERE,fixture
from examples.reconnect.upgrade import upgrade


class TraceWireTests(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.repo=self.root/"repo"
        self.revision=fixture(self.repo,legacy=True)
        self.data=gzip.decompress((HERE/"legacy/unprotected-v1-trace.json.gz").read_bytes())
        self.capture=json.loads(self.data)

    def test_normalized_and_raw_migrations_produce_identical_guarded_payload(self):
        original=self.root/"original.json"
        original.write_bytes(self.data)
        r1=upgrade(original,self.root/"normalized",self.repo)
        r2=upgrade(HERE/"recorded/manifest.json",self.root/"raw",self.repo)
        self.assertEqual(r1["trace"],r2["trace"])
        self.assertEqual(r1["original"]["sha256"],json.loads((HERE/"qualified.json").read_bytes())["capture_sha256"])
        safe=json.loads((self.root/"normalized/trace.json").read_bytes())
        self.assertEqual(safe,dict(self.capture,schema_version=2))
        self.assertEqual(original.read_bytes(),self.data)
        tr=validate_trace(safe,self.revision,repo=self.repo)
        self.assertEqual(len(tr["deliveries"]),4)
        self.assertEqual(tr["trace_schema_version"],2)
        with self.assertRaisesRegex(ValueError,"fresh output"):
            upgrade(original,self.root/"raw",self.repo)

    def test_unprotected_unsafe_incomplete_and_already_stripped(self):
        with self.assertRaisesRegex(AtlasError,"schema_version 2"):
            validate_trace(self.capture,self.revision)
        raw=deepcopy(self.capture)
        for e in raw["events"]:
            e.pop("connection",None)
        self.assertFalse(validate_trace(dict(raw,schema_version=2),self.revision)["deliveries"])
        old=self.root/"stripped.json"
        old.write_text(json.dumps(raw))
        with self.assertRaisesRegex(ValueError,"No recorded transport generation"):
            upgrade(old,self.root/"refused",self.repo)
        self.assertFalse((self.root/"refused").exists())

    def test_v1_manifest_cannot_interpose_over_raw_generations(self):
        sites={"sent":{"source":"publisher-probe.q","line":5}}
        cases=[("recorded/publisher.jsonl",1,"requires a v2 manifest"),
               ("recorded/publisher.jsonl",2,"requires raw event-v2 records"),
               ("recorded-v2/publisher.jsonl",1,"requires raw event records")]
        for src,version,err in cases:
            with self.subTest(src=src,version=version),self.assertRaisesRegex(AtlasError,err):
                _read_stream(HERE/src,"publisher@1",sites,version=version)
        stream,events,profiles=_read_stream(HERE/"recorded-v2/publisher.jsonl","publisher@1",sites,version=2)
        self.assertFalse(profiles)
        self.assertTrue(stream["complete"])
        self.assertEqual(len(events),8)
        self.assertEqual(events[0]["connection"],"epoch-1")
