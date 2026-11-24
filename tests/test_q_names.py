import unittest
from pathlib import Path

from atlas.analyze import analyze_file, identifier
from atlas.deployment import validate_deployment
from atlas.repository import AtlasError
from atlas.workspace import grammar


class QNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = grammar()
        cls.lib = compiler.__enter__()
        cls.addClassCleanup(compiler.__exit__, None, None, None)

    def test_names_in_named_write_template_filters_and_join_keys(self):
        source = Path(__file__).with_name("fixtures") / "q_names.q"
        data = analyze_file(source.read_bytes(), self.lib)
        self.assertFalse(data["withheld"], data["diagnostics"])
        defs = {d["name"]: d for d in data["definitions"]}
        table = ".risk_box.book_v2"
        joined, = defs[".risk_box.join_book"]["lineage"]
        self.assertEqual([col["inputs"] for col in joined["columns"]],
                         [[table + "." + key, ".risk_box.quotes_v2." + key] for key in ("sym_id", "ex_id")])
        marked, = defs[".risk_box.mark_book"]["lineage"]
        self.assertEqual((marked["effect"], marked["destination"]["name"]), ("named-write", table))
        self.assertEqual([(col["role"], col["inputs"]) for col in marked["columns"]],
                         [("value", [table + ".mid_px"]), ("filter", [table + ".mid_px"])])
        self.assertIn("floor_px", " ".join(marked["unknown"]))
        literal = next(r["table_declaration"] for r in data["top_level"] if r.get("table_declaration"))
        self.assertEqual([c["name"] for c in literal["columns"]], ["sym_id", "ex_id", "mid_px"])
        self.assertTrue(identifier("under_score"))
        self.assertFalse(identifier("_"))

    def test_process_mappings_distinguish_valid_names_from_non_bindings(self):
        for name in [".risk_box.book_v2", "book_v2"]:
            manifest = {"tables": {"rdb": {name: {"storage": "region-one"}}}}
            self.assertEqual(validate_deployment(manifest, {"rdb"})["tables"], manifest["tables"])
        for name in [".risk..book", ".risk.book.", "_", "1st", ".risk.2nd", ".risk._tmp"]:
            with self.subTest(name=name), self.assertRaises(AtlasError):
                validate_deployment({"tables": {"rdb": {name: {"storage": "region-one"}}}}, {"rdb"})
