import unittest

from atlas.analyze import analyze_file
from atlas.workspace import grammar


class StorageSiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parser = grammar()
        cls.lib = parser.__enter__()
        cls.addClassCleanup(parser.__exit__, None, None, None)

    def facts(self, code):
        item = analyze_file(code.encode(), self.lib)
        self.assertFalse(item["withheld"], item["diagnostics"])
        return {d["name"]: d["facts"] for d in item["definitions"]}

    def test_disk_targets_preserve_literal_spelling_and_other_expressions_stay_unresolved(self):
        rows = self.facts("save:{[r] set[`:relative/out;r]};load:{[] get `:/tmp/mapped/};"
                          "also:{[] value[`:one.bin]};var:{[p]get p};dyn:{[p;r]p set r};"
                          "store:{[r]`.cache.saved set r};project:{[]set[`:one.bin;]};"
                          "compressed:{[r](`:one;17;2;6) set r}")
        pairs = {k: {(f["kind"], f["target"]) for f in facts} for k, facts in rows.items()}
        self.assertEqual(pairs["save"], {("file-write", "relative/out")})
        self.assertEqual(pairs["load"], {("file-read", "/tmp/mapped/")})
        self.assertEqual(pairs["also"], {("file-read", "one.bin")})
        self.assertIn(("unresolved-get", "p"), pairs["var"])
        self.assertIn(("unresolved-update-target", "p"), pairs["dyn"])
        self.assertIn(("replace-binding-by-name", ".cache.saved"), pairs["store"])
        self.assertFalse(pairs["project"])
        self.assertFalse(any(k == "file-write" for k, _ in pairs["compressed"]))

    def test_root_dictionary_assignment_differs_from_value_amendment_and_unknown_key(self):
        rows = self.facts("f:{[s]@[`.;`book;:;s]};g:{[d;s]@[d;`book;:;s]};"
                          "h:{[k;s]@[`.;k;:;s]};j:{[s]@[`.;`book;+;s]};"
                          "i:{[s]@[.cache.table;`book;:;s]}")
        fact, = rows["f"]
        self.assertEqual((fact["kind"], fact["target"], fact["basis"]),
                         ("replace-binding-by-name", "book", "root-dictionary-amend"))
        for name in "ghji":
            self.assertTrue(any(f["kind"] == "unresolved-indirect-operation" for f in rows[name]))
            self.assertFalse(any(f["kind"] == "replace-binding-by-name" for f in rows[name]))

    def test_table_index_is_conditional_and_anchored_to_a_unique_local_declaration(self):
        code = "\\d .cache\nbook:([]px:3 7);\nlookup:{[i]book[i]};\nshadow:{[book] book[1]};"
        functions = self.facts(code)
        site, = [f for f in functions[".cache.lookup"] if f["kind"] == "index-table-binding"]
        self.assertEqual((site["line"], site["target"], site["declaration"]["line"]), (3, ".cache.book", 2))
        self.assertIn("remains bound", site["condition"])
        self.assertTrue(any(f["kind"] == "application-candidate" for f in functions[".cache.lookup"]))
        self.assertFalse(any(f["kind"] == "index-table-binding" for f in functions[".cache.shadow"]))
        for extra in ("book:{[v]v*v};", "book:1 2;", "book:([]other:4 9);"):
            self.assertFalse(any(f["kind"] == "index-table-binding"
                                 for f in self.facts(code + "\n" + extra)[".cache.lookup"]))
