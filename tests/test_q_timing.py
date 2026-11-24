from pathlib import Path
import unittest

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.review import unresolved_sites
from atlas.workspace import grammar


class QTiming(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        compiler = grammar()
        cls.lib = compiler.__enter__()
        cls.addClassCleanup(compiler.__exit__, None, None, None)

    def test_repetition_keeps_every_statement_inside_its_command(self):
        source = (Path(__file__).with_name("fixtures") / "q_timing.q").read_bytes()
        r = analyze_file(source, self.lib)
        self.assertFalse(r["withheld"], r["diagnostics"])
        commands = [s for s in r["top_level"] if "startup_gaps" in s]
        self.assertEqual([s["text"] for s in commands], [
            r"\t:n once[];more[]", r"\ts:n once[];more[];", r"\t:n a:90;b:91;"])
        snap = Snapshot("a" * 40)
        snap.top_level["run.q"] = r["top_level"]
        gaps = [g for g in unresolved_sites(snap, "head") if g["kind"] == "unresolved-timed-expression"]
        self.assertEqual([(g["name"], g["phase"], g["kind"], g["line"], g["column"]) for g in gaps],
                         [("<top level>", "startup", "unresolved-timed-expression", s["line"], 1) for s in commands])
        self.assertFalse(set(d["name"] for d in r["definitions"]) & {"a", "b"})

    def test_numeric_interval_invalid_syntax_and_conditionally_replaced_function(self):
        source = b"f:{[]1}\n\\t 1000\n\\t\n\\t:0 f:{[]2};\n"
        parsed = analyze_file(source, self.lib)
        self.assertFalse(parsed["withheld"])
        definition, = parsed["definitions"]
        self.assertTrue(definition["conditionally_reassigned"])
        self.assertEqual(sum("startup_gaps" in s for s in parsed["top_level"]), 1)
        broken = analyze_file(b"before:{x}\n\\t:n bad[;\nafter:{y}\n", self.lib)
        self.assertTrue(broken["withheld"])
        self.assertFalse(broken["definitions"])
        self.assertEqual(broken["diagnostics"][0]["line"], 2)
