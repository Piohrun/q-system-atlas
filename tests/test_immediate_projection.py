"""q may immediately apply a named bracket projection or use the returned value."""
import unittest

from atlas.analyze import analyze_file
from atlas.workspace import grammar


class ImmediateProjectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parser = grammar()
        cls.lib = parser.__enter__()
        cls.addClassCleanup(parser.__exit__, None, None, None)

    def facts(self, body, *, prefix="", params="a;b;c"):
        source = ("\\d .desk\n"
                  "combine:{[left;right]left+right}\n"
                  "tri:{[x;y;z]x+y+z}\n"
                  "maker:{[x]{[y]y+1}}\n"
                  "note:{[x]x}\n" + prefix + "caller:{[" + params + "]" + body + "}\n")
        out = analyze_file(source.encode(), self.lib)
        self.assertFalse(out["withheld"], out["diagnostics"])
        facts = next(d["facts"] for d in out["definitions"] if d["name"] == ".desk.caller")
        return source.encode().splitlines(), facts

    def test_fills_single_and_multiple_open_slots_at_the_named_token(self):
        cases = [("combine[a] b", "combine"), ("combine[a][b]", "combine"),
                 ("(combine[a;]) b", "combine"), ("combine[;b] a", "combine"),
                 ("combine[;][a;b]", "combine"), ("tri[a][b;c]", "tri"),
                 ("tri[a;;c] b", "tri"), ("tri[a;b] c", "tri"),
                 ('memo:"€";.desk.combine[a] b', ".desk.combine")]
        for body, token in cases:
            with self.subTest(body=body):
                lines, (f,) = self.facts(body)
                self.assertEqual((f["kind"], f["basis"]), ("call-candidate", "immediately supplied projection"))
                self.assertEqual(f["end_line"], f["line"])
                self.assertEqual(lines[f["line"]-1][f["column"]-1:f["end_column"]-1], token.encode())

    def test_bound_and_supplied_expressions_keep_their_own_call_facts(self):
        _, facts = self.facts("combine[note[a]] note[b]")
        self.assertEqual([(f["kind"], f["target"]) for f in facts],
                         [("call-candidate", ".desk.combine"), ("call-candidate", ".desk.note"),
                          ("call-candidate", ".desk.note")])
        self.assertNotEqual(facts[1]["column"], facts[2]["column"])

    def test_unfilled_slots_oversupply_and_stored_projection_stay_separate(self):
        for body in ("combine[a]", "p:combine[a;];p", "p:combine[a;];p[b]", "tri[a;;] b",
                     "combine[;] a", "tri[a][b;]", "combine[a][b;c]", "combine[a;;;] b"):
            with self.subTest(body=body):
                _, facts = self.facts(body)
                self.assertFalse(any(f["kind"] == "call-candidate" for f in facts))
                self.assertTrue(any(f["kind"] == "projection-candidate" for f in facts))
        _, empty = self.facts("combine[] b")
        self.assertFalse(any(f.get("basis") == "immediately supplied projection" for f in empty))

    def test_callable_results_locals_and_conditional_rebindings(self):
        _, factory = self.facts("maker[a] b")
        self.assertEqual({(f["kind"], f["target"]) for f in factory},
                         {("call-candidate", ".desk.maker"), ("unresolved-computed-application", "maker[a]")})
        for body, params in (("combine[a] b", "a;b;combine"), ("combine:{x+y};combine[a] b", "a;b")):
            with self.subTest(body=body):
                _, facts = self.facts(body, params=params)
                self.assertIn("unresolved-apply-or-index", [f["kind"] for f in facts])
                self.assertFalse(any(f["target"] == ".desk.combine" for f in facts))
        for prefix in ("combine:{[x]x}\n", "if[0b;combine:{[x]x}]\n", "combine:42\n"):
            with self.subTest(prefix=prefix):
                _, facts = self.facts("combine[a] b", prefix=prefix)
                self.assertFalse(any(f.get("basis") == "immediately supplied projection" for f in facts))
                self.assertIn("unresolved-computed-application", [f["kind"] for f in facts])

    def test_guards_survive_and_a_partial_used_as_an_argument_is_not_called(self):
        _, guarded = self.facts("if[a>0;combine[a] b]")
        route, = [f for f in guarded if f["kind"] == "call-candidate"]
        self.assertEqual(route["guards"][0]["expression"], "a>0")
        _, inactive = self.facts("if[0b;combine[a] b]")
        self.assertTrue(next(f for f in inactive if f["kind"] == "call-candidate")["inactive_branch"])
        _, bare = self.facts("a combine b")
        self.assertFalse(any(f["kind"] == "call-candidate" and f["target"] == ".desk.combine" for f in bare))
