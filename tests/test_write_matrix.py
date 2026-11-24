import json
import unittest

from atlas.analyze import analyze_file
from atlas.openlineage import build_export
from atlas.workspace import grammar
from examples.write_matrix import check


class WriteMatrixTests(unittest.TestCase):
    def test_frozen_target_predictions_and_native_business_state(self):
        report, native, _ = check.check()
        rows = report["sites"]
        self.assertEqual(len(rows), 22)
        self.assertTrue(all(r["correct"] for r in rows))
        self.assertEqual(sum(bool(r["positive_targets"]) for r in rows), 8)
        self.assertEqual(sum(bool(r["false_named"]) for r in rows), 0)
        self.assertEqual(sum(r["before"] != r["after"] for r in native), 18)
        self.assertEqual(sum(r["returned"]["status"] == "error" for r in native), 2)
        self.assertEqual(report["supplementary_functional_controls"], {
            "trials": 88, "invalid_write_controls": 40, "valid_write_controls": 28,
            "unverified_write_controls": 4, "empty_symbol_keyed_update_successes": 8, "select_successes": 8})
        baseline = json.loads((check.HERE / "recorded/first-source.json").read_text())
        self.assertEqual([r["function"] for r in baseline["sites"] if r["false_named"]], [".wm.invalidFunctionalDelete"])
        self.assertEqual(baseline["source_sha256"], report["source_sha256"])
        self.assertEqual(baseline["labels_sha256"], report["labels_sha256"])

    def test_invalid_operands_emit_source_reason_and_no_export(self):
        code = ".wm.bad:{[] ![`.wm.book;();0b;( ( ) )]};"
        with grammar() as lib:
            doc = analyze_file(code.encode(), lib)
        self.assertFalse(doc["withheld"], doc["diagnostics"])
        d, = doc["definitions"]
        op, = d["lineage"]
        self.assertEqual(op["inputs"], [{"kind": "invalid-write-operand", "name": ".wm.book"}])
        self.assertEqual(op["effect"], "invalid-write-specification")
        fact, = [f for f in d["facts"] if f["kind"] == "invalid-functional-write"]
        self.assertEqual(code[fact["column"] - 1:][:len(fact["target"])], fact["target"])
        self.assertFalse(any(f["kind"].startswith("write-") for f in d["facts"]))
        provenance = {"revision": "a" * 40, "analyzer": {}, "diagnostics": [],
                      "operations": [dict(op, path="a.q", function=d["name"], processes=[])]}
        exported = build_export(provenance, "urn:test", "2026-01-01T00:00:00Z")
        self.assertEqual(exported["events"], [])
        self.assertEqual(exported["coverage"]["omitted_sites"], 1)
        self.assertIn("empty general list", " ".join(exported["coverage"]["issues"][0]["reasons"]))

    def test_runtime_control_compares_qtype_and_return_as_well_as_tables(self):
        trial = check.cases()[0]
        observed = {k: trial[k] for k in ("function", "trial", "before", "after", "returned")}
        bad = dict(observed, returned=dict(observed["returned"], qtype=98))
        with self.assertRaisesRegex(ValueError, "returned"):
            check.check_native([trial], [bad])
