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
