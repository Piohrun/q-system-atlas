"""Keep changes to a q value's attributes separate from named table mutations."""
import unittest

from atlas.analyze import analyze_file
from atlas.workspace import grammar


class AttributeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ctx = grammar()
        cls.lib = ctx.__enter__()
        cls.addClassCleanup(ctx.__exit__, None, None, None)

    def facts(self, code):
        doc = analyze_file((".desk.review:{[t;k;f] " + code + "}\n").encode(), self.lib)
        self.assertFalse(doc["withheld"], doc["diagnostics"])
        return doc["definitions"][0]["facts"]

    def test_value_fields_and_original_byte_span(self):
        for code, label in (("g", "grouped"), ("s", "sorted"), ("u", "unique"), ("p", "parted")):
            expression = f"@[0#t;`sym;`{code}#]"
            with self.subTest(attribute=code):
                facts = self.facts(expression)
                row, = [f for f in facts if f["kind"] == "value-attribute-candidate"]
                self.assertEqual((row["field"], row["target"], row["scope"], row["operand"]),
                                 ("sym", f"sym ({label})", "value", "0#t"))
                src = (".desk.review:{[t;k;f] " + expression + "}").encode()
                self.assertEqual(src[row["column"]-1:row["end_column"]-1], b"`sym")
                self.assertFalse(any(f["kind"] in {"write-table-by-name", "write-column-by-name"} for f in facts))

    def test_literal_table_and_parentheses(self):
        self.assertIn("value-attribute-candidate", [f["kind"] for f in self.facts("@[([]sym:t);`sym;(`g#)]")])

    def test_uncertain_apply_and_dynamic_attribute_keep_generic_gap(self):
        for code in ("@[`t;`sym;`g#]", "@[t;`sym;`g#]", "@[0#t;k;`g#]", "@[0#t;`sym;f]",
                     "@[0#t;`sym;`invalid#]", "@[t;`sym;:;3]"):
            with self.subTest(code=code):
                kinds = {f["kind"] for f in self.facts(code)}
                self.assertNotIn("value-attribute-candidate", kinds)
                self.assertIn("unresolved-indirect-operation", kinds)
