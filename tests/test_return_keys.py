import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.explore import build_explorer
from atlas.repository import blob_reader, resolve
from atlas.index import index
from atlas.review import compare
from atlas.return_keys import compare_fields, evidence_lines
from atlas.workspace import grammar


FIXTURE = Path(__file__).resolve().parents[1] / "examples/return_keys"
SOURCE = (FIXTURE / "fixture.q").read_bytes()


class ReturnKeyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = grammar()
        cls.lib = context.__enter__()
        cls.addClassCleanup(context.__exit__, None, None, None)
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.repo = Path(temp.name)

        def git(*args):
            subprocess.run(["git", "-C", cls.repo, "-c", "user.name=Atlas", "-c", "user.email=qa@example.invalid",
                            "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *args],
                           check=True, capture_output=True)

        git("init", "-q", "--template=")
        (cls.repo / "main.q").write_bytes(SOURCE)
        (cls.repo / "shared.q").write_text(".rk.shared:{[x] res:.rk.make[x]; res[`book]}\n")
        (cls.repo / "other.q").write_text(".rk.make:{[x] `other`total!(x;x+1)}\n")
        (cls.repo / ".qatlas.json").write_text(json.dumps(
            {"schema_version": 1, "processes": {"feed": ["main.q"], "rdb": ["other.q"]}}))
        git("add", ".")
        git("commit", "-qm", "base")
        (cls.repo / "main.q").write_bytes(SOURCE.replace(b".rk.make:{[x] `book`total!(x;x+1)}",
                                                          b".rk.make:{[x] `price`total!(x;2*x)}"))
        git("add", "main.q")
        git("commit", "-qm", "change")
        with blob_reader(cls.repo) as read:
            cache = {}
            cls.base, cls.head = (index(cls.repo, resolve(cls.repo, ref), cls.lib, read, cache)
                                  for ref in ("HEAD~", "HEAD"))
        assert not cls.base.unavailable and not cls.head.unavailable

    def fn(self, name, snap=None):
        return (snap or self.base).definitions["main.q", ".rk." + name]

    def test_dictionary_keys_values_and_byte_positions(self):
        fn = self.fn("make")
        site = fn["return_keys"]["sites"][0]
        self.assertEqual((site["path"], site["form"]), ("final expression", "literal dictionary"))
        fields = site["fields"]
        self.assertEqual([(f["name"], f["expression"]) for f in fields], [("book", "x"), ("total", "x+1")])
        for f in fields:
            for site_key, expected in (("key_site", "`" + f["name"]), ("value_site", f["expression"])):
                point = f[site_key]
                row = SOURCE.splitlines()[point["line"] - 1]
                self.assertEqual(row[point["column"]-1:point["end_column"]-1].decode(), expected)
        source = 'f:{[a] "£"; `a`b!(a;3*a)}'
        parsed = analyze_file(source.encode(), self.lib)["definitions"][0]
        self.assertEqual(parsed["return_keys"]["sites"][0]["fields"][0]["key_site"]["column"],
                         1 + source.encode().index(b"`a`b"))

    def test_changed_fields_surface_an_unchanged_callers_possible_missing_key(self):
        review = compare(self.base, self.head, {"base": None, "head": None}, ({}, {}))
        change = next(c for c in review["changes"] if c["name"] == ".rk.make")
        self.assertEqual([c["name"] for c in review["changes"]], [".rk.make"])
        self.assertEqual(change["return_key_changes"], dict(added=["price"], removed=["book"],
                         value_syntax_changed=["total"], base_order=["book", "total"], head_order=["price", "total"]))
        for side, expected in (("base", "listed"), ("head", "absent from literal return")):
            row = next(c for c in change[side]["return_key_consumers"] if c["caller"] == ".rk.caller")
            self.assertEqual((row["path"], row["local"], row["key"], row["processes"]),
                             ("main.q", "res", "book", ["feed"]))
            self.assertEqual(row["matches"][0]["status"], expected)
            self.assertEqual(row["lookup"]["line"], 8)
            self.assertEqual(row["assignment"]["line"], 8)
        rows = self.fn("caller", self.head)["result_lookups"]
        self.assertEqual([(c["path"], c["processes"]) for c in rows[0]["candidates"]], [("main.q", ["feed"])])
        explorer = build_explorer(self.head)
        item = next(f for f in explorer["functions"] if f["name"] == ".rk.caller")
        self.assertTrue(any("absent from literal return" in r["label"] and r["links"] for r in item["return_key_evidence"]))

    def test_same_keys_different_expression_and_alternative_returns(self):
        delta = compare_fields(self.fn("make"), self.fn("revalued"))
        self.assertEqual(delta["value_syntax_changed"], ["book"])
        self.assertEqual(delta["base_order"], delta["head_order"])
        sites = self.fn("guarded")["return_keys"]["sites"]
        self.assertEqual([(s["path"], s["form"]) for s in sites],
                         [("guarded explicit", "other result"), ("final explicit", "literal dictionary")])
        self.assertEqual(sites[0]["guards"][0]["control"], "if")
        branches = self.fn("option")["return_keys"]["sites"]
        self.assertEqual([(s["form"], s["guards"][0]["arm"]) for s in branches],
                         [("literal dictionary", 1), ("other result", "otherwise")])
        self.assertIsNone(compare_fields(self.fn("make"), self.fn("guarded")))

    def test_unresolved_results_numeric_and_computed_indices(self):
        for name in ("computed", "duplicate", "unequal"):
            site = self.fn(name)["return_keys"]["sites"][0]
            self.assertEqual(site["form"], "unresolved dyadic !")
            self.assertTrue(site["reason"])
            self.assertNotIn("fields", site)
        for name, kind in (("numericLookup", "numeric index"), ("computedLookup", "computed index")):
            lookup = self.fn(name)["result_lookups"][0]
            self.assertEqual(lookup["kind"], kind)
            self.assertNotIn("matches", lookup["candidates"][0])
        for name in ("nested", "discard"):
            self.assertNotIn("return_keys", self.fn(name))

    def test_rebinding_projections_local_operators_and_noncallable_names(self):
        for name in ("conditional", "rebound"):
            row = self.fn(name)["result_lookups"][0]
            self.assertTrue(row.get("reason"))
            self.assertNotIn("assignment", row)
        row = self.fn("byProjection")["result_lookups"][0]
        self.assertIn("Projected", row["candidates"][0]["reason"])
        for name in ("byData", "hole", "localOperator"):
            row = self.fn(name)["result_lookups"][0]
            self.assertTrue(row["reason"])
            self.assertFalse(any("matches" in c for c in row.get("candidates", [])))
        self.assertFalse(any(c["caller"] in {".rk.rebound", ".rk.conditional", ".rk.hole"}
                             for c in self.fn("make")["return_key_consumers"]))
        text = list(evidence_lines(self.fn("rebound")))
        self.assertTrue(any("rebound" in line for line, _ in text))

    def test_multiple_scopes_and_source_limits_never_create_a_single_contract(self):
        from unittest.mock import patch
        row = self.base.definitions["shared.q", ".rk.shared"]["result_lookups"][0]
        self.assertEqual([(c["path"], c["processes"], c["matches"][0]["status"]) for c in row["candidates"]],
                         [("main.q", ["feed"], "listed"), ("other.q", ["rdb"], "absent from literal return")])
        with patch("atlas.return_keys.MAX_FIELDS", 1):
            result = analyze_file(b"f:{[a] `a`b!(a;2*a)}", self.lib)["definitions"][0]["return_keys"]
            self.assertIn("1-key limit", result["sites"][0]["reason"])
            self.assertNotIn("fields", result["sites"][0])
        with patch("atlas.return_keys.MAX_SITES", 1):
            parsed = analyze_file(b"f:{[a] if[a;:0]; `a`b!(a;2*a)}", self.lib)["definitions"][0]
            self.assertEqual(parsed["return_keys"]["omitted_sites"], 1)
            self.assertIsNone(compare_fields(parsed, parsed))
