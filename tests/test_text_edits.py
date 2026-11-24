import unittest

from atlas.text_edits import function_edits
from atlas.render import _source_panels


def definition(source, line=1, column=1):
    return dict(source=source, line=line, column=column, path="app.q")


class EditTests(unittest.TestCase):
    def test_far_single_edit_after_utf8_prefix_and_offset_first_line(self):
        old = definition("f:{\"£\";x+1}", line=4, column=7)
        new = definition("f:{\"£\";x+2}", line=5, column=7)
        change = function_edits(old,new)
        self.assertEqual(change, dict(coarse=False, regions=[dict(
            base=dict(line=4,end_line=4,column=17), head=dict(line=5,end_line=5,column=17))]))
        old = definition("prefix\n"*1600+" total+:1;\n"+"suffix\n"*1600, line=11)
        new = definition(old["source"].replace("total+:1","total+:2"), line=11)
        result = function_edits(old,new)
        self.assertFalse(result["coarse"])
        self.assertEqual(result["regions"][0]["head"],dict(line=1611,end_line=1611,column=9))
        panel = _source_panels(dict(base=old,head=new,source_edits=result),0)
        self.assertIn('href="#change-0-head-L1611">Line 1611, column 9',panel)
        self.assertIn('id="change-0-base-L1611" class="code-line difference"',panel)

    def test_insert_delete_and_bounded_wholesale_replacement(self):
        both = function_edits(definition("a\nb"),definition("a\nadded\nb"))
        self.assertEqual(both["regions"],[dict(head=dict(line=2,end_line=2))])
        self.assertEqual(function_edits(definition("a"),None)["regions"],[dict(base=dict(line=1,end_line=1))])
        large = function_edits(definition(("before\n")*1200), definition(("after\n")*1200))
        self.assertTrue(large["coarse"])
        self.assertEqual(large["regions"][0]["base"],dict(line=1,end_line=1200))


class ExecutableEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from atlas.workspace import grammar
        context = grammar()
        cls.library = context.__enter__()
        cls.addClassCleanup(context.__exit__, None, None, None)

    def parsed(self, text):
        from atlas.analyze import analyze_file
        record = analyze_file(text.encode(), self.library)
        self.assertFalse(record.get("withheld"), record.get("diagnostics"))
        definition = next(d for d in record["definitions"] if d["name"] == "f")
        return dict(definition, path="app.q")

    def edits(self, old, new):
        from atlas.text_edits import add_executable_edits
        change = dict(base=old, head=new, source_edits=function_edits(old, new))
        add_executable_edits([change], self.library)
        return change["source_edits"]["executable"]

    def test_comments_and_a_two_token_insertion_have_distinct_context(self):
        old = self.parsed('f:{[a]\n  book:raze a;\n  count book}')
        new = self.parsed('f:{[a]\n  / why the change matters £\n  / second line\n  book:1_raze a;\n  count book}')
        added = self.edits(old, new)
        self.assertEqual(added["operation"], "insert")
        self.assertEqual(added["head"], dict(line=4, column=8, end_line=4, end_column=10, tokens=2))
        self.assertEqual(added["base_context"], dict(line=2, column=8, end_line=2, end_column=12, relation="next token"))
        self.assertNotIn("base", added)
        deleted = self.edits(new, old)
        self.assertEqual(deleted["operation"], "delete")
        self.assertEqual(deleted["base"], added["head"])
        self.assertEqual(deleted["head_context"], added["base_context"])
        self.assertNotIn("head", deleted)

    def test_byte_columns_on_offset_first_line_and_string_contents(self):
        prefix = 'label:"£";f:{note:"λ / stays";x+'
        old = self.parsed(prefix + '1}')
        new = self.parsed(prefix + '9}')
        edit = self.edits(old, new)
        col = len(prefix.encode()) + 1
        self.assertEqual(edit["operation"], "replace")
        self.assertEqual(edit["base"], dict(line=1, column=col, end_line=1, end_column=col+1, tokens=1))
        self.assertEqual(edit["head"], edit["base"])
        new = self.parsed(prefix.replace("stays", "moves") + '1}')
        point = self.edits(old, new)["head"]
        self.assertEqual(point["column"], len('label:"£";f:{note:'.encode()) + 1)
        self.assertEqual(point["end_column"] - point["column"], len('"λ / moves"'.encode()))

    def test_masked_script_block_and_empty_delimiters_preserve_coordinates(self):
        before = 'f:{[a]\n/\n  λ ] "}\n\\\n  (a)}'
        old = self.parsed(before)
        new = self.parsed(before.replace("(a)", "(1_a)"))
        self.assertEqual(self.edits(old, new)["head"],
                         dict(line=5, column=4, end_line=5, end_column=6, tokens=2))
        old, new = self.parsed("f:{[] ()}"), self.parsed("f:{[a] ()}")
        self.assertEqual(self.edits(old, new)["operation"], "insert")
        self.assertEqual(self.edits(old, new)["head"]["column"], 5)

    def test_syntax_only_and_identical_fingerprints_do_not_claim_an_executed_token(self):
        from unittest.mock import patch
        old = self.parsed("f:{[a]\n  a+1;\n  a}")
        changed = self.parsed("f:{[a]\n  / rationale\n  a + 1;\n  a}")
        with patch("atlas.text_edits._tokens", side_effect=AssertionError("Unnecessary parser pass")):
            self.assertEqual(self.edits(old, changed), {"status": "same-syntax"})
            self.assertEqual(self.edits(old, old), {"status": "same-syntax"})
            self.assertEqual(self.edits(None, old)["status"], "definition-added")
            self.assertEqual(self.edits(old, None)["status"], "definition-removed")
        mismatch = dict(old, shape_digest="0" * 64)
        self.assertEqual(self.edits(mismatch, changed)["status"], "unavailable")

    def test_review_source_and_alignment_limits_have_text_fallback(self):
        from unittest.mock import patch
        from atlas.text_edits import MAX_FUNCTION_BYTES
        old = self.parsed("f:{[a] 1+3+a}")
        new = self.parsed("f:{[a] 2*8-a}")
        with patch("atlas.text_edits.MAX_TOKEN_CELLS", 3):
            self.assertEqual(self.edits(old, new)["status"], "limited")
        with patch("atlas.text_edits.MAX_TOKENS", 2):
            self.assertEqual(self.edits(old, new)["status"], "limited")
        too_large = dict(new, source="a" * (MAX_FUNCTION_BYTES + 1))
        with patch("atlas.text_edits._tokens", side_effect=AssertionError("Over-limit parser pass")):
            self.assertEqual(self.edits(old, too_large)["status"], "limited")
        with patch("atlas.text_edits.MAX_FUNCTION_PAIRS", 0):
            self.assertEqual(self.edits(old, new)["status"], "limited")
        with patch("atlas.text_edits.MAX_REVIEW_BYTES", 1):
            self.assertEqual(self.edits(old, new)["status"], "limited")
