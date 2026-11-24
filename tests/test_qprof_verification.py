"""Protect the independent native observations that distinguish loader and profiler behavior."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.qprof_verification.capture import HERE, digest, fixture


def read(path):
    return json.loads(path.read_bytes())


class IndependentQprofControls(unittest.TestCase):
    def test_original_captures_and_regenerated_git_revisions(self):
        records=HERE/"recorded"
        receipt=read(records/"receipt.json")
        self.assertEqual(receipt["protocol_sha256"],digest(HERE/"protocol.json"))
        with TemporaryDirectory() as tmp:
            refs=fixture(Path(tmp)/"app")
            for run,detail in receipt["runs"].items():
                meta=read(records/run/"capture.json")
                self.assertIn(detail["revision"],refs.values())
                self.assertEqual(meta["revision"],detail["revision"])
                self.assertEqual(meta["data_sha256"],digest(records/run/"rows.json"))
                self.assertEqual(detail["raw_sha256"],meta["data_sha256"])
                self.assertEqual(meta["profiler_revision"],receipt["profiler_revision"])

    def test_actual_tab_and_escaped_tab_differ_during_instrumentation(self):
        for run in ("lexical-lf","lexical-crlf"):
            with self.subTest(run=run):
                doc=read(HERE/"recorded"/run/"native.json")
                self.assertEqual(doc["before"],["a\tb","a\tb","a  b",3])
                self.assertEqual(doc["during"],["a b","a\tb","a  b",3])
                self.assertEqual(doc["after"],doc["before"])
                self.assertTrue(doc["restored"])
                bodies={row["name"]:row["text"] for row in doc["functions"]}
                self.assertIn('"a\tb"',bodies[".pv.literalraw"])
                self.assertIn('"a\\tb"',bodies[".pv.escaped"])

    def test_identical_file_origin_and_display_can_survive_a_real_function_change(self):
        records=HERE/"recorded"
        def extract(run):
            meta=read(records/run/"capture.json")
            row,=[r for r in read(records/run/"rows.json") if r["Name"]==".pv.inner"]
            entry,=[e for e in meta["functions"] if e["name"]==".pv.inner"]
            return (meta["revision"],meta["sources"],entry["file"],entry["line"],row["Line"],row["Stmt"],row["Count"]),entry["text_sha256"]
        original,old_digest=extract("crlf")
        modified,new_digest=extract("clipped-spaces")
        self.assertEqual(original,modified)
        self.assertNotEqual(old_digest,new_digest)
        self.assertEqual(read(records/"crlf/native.json")["during"][-1],8)
        self.assertEqual(read(records/"clipped-spaces/native.json")["during"][-1],7)

    def test_repeated_nested_prefix_measures_only_the_enclosing_closed_groups(self):
        recorded=HERE/"nested-recorded"
        header=b"if[price"
        matching_lines=[i for i,line in enumerate((HERE/"nested.q").read_bytes().splitlines(),1) if line.lstrip().startswith(header)]
        self.assertEqual(matching_lines,[3,4,6])
        native_rows=[r for r in read(recorded/"rows.json") if r["Stmt"]==header.decode()]
        self.assertEqual([(r["Line"],r["Count"]) for r in native_rows],[(2,3),(5,3)])
        control=read(recorded/"native.json")
        self.assertEqual(control["before"],control["during"])
        self.assertEqual(control["after"],[0,3,5])
