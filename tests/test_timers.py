import unittest

from atlas.analyze import analyze_file
from atlas.index import Snapshot
from atlas.startup_facts import sites
from atlas.timers import changes, render_html, text_lines
from atlas.workspace import grammar


class TimerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parser = grammar()
        cls.lib = cls.parser.__enter__()
        cls.addClassCleanup(cls.parser.__exit__, None, None, None)

    def snapshot(self, source):
        data = analyze_file(source.encode(), self.lib)
        self.assertFalse(data["withheld"], data["diagnostics"])
        return Snapshot("ref", top_level={"feed.q": data["top_level"]}, timer_sites={"feed.q": data["timer_sites"]})

    def test_complete_script_syntax_and_finite_range(self):
        code = ("\\t\n\\t 0000250  \r\n\\t 250i\n\\t  100\n\\t 1 / comment\r\n"
                "\\t 2147483646\n\\t 2147483647\n\\t 2147483648\n\\ts 1\n\\t:2 1\n\\t\t5\n\\t 0\n")
        snap = self.snapshot(code)
        actual = [(f["line"], f["kind"], f.get("milliseconds")) for _, f in sites(snap)]
        for row in [(1,"timer-interval-query",None), (2,"timer-interval",250), (3,"unresolved-timed-expression",None),
                    (4,"unresolved-timed-expression",None), (5,"unresolved-timed-expression",None),
                    (6,"timer-interval",2147483646), (7,"timer-interval-infinity",None),
                    (8,"unresolved-timed-expression",None), (9,"unresolved-timed-expression",None),
                    (10,"unresolved-timed-expression",None), (11,"unresolved-timer-command",None), (12,"timer-interval",0)]:
            self.assertIn(row, actual)
        self.assertEqual(len(actual), 12)
        self.assertEqual(snap.top_level["feed.q"][4]["text"], r"\t 1 / comment")

    def test_reference_capture_lambda_and_computed_forms(self):
        base = self.snapshot('\\d .fx\n.z.ts:tick;\n\\t 250\n')
        head = self.snapshot('\\d .fx\n.z.ts:tick;\n\\t 1\n')
        output, = changes(base, head)
        for side in ("base", "head"):
            self.assertEqual(output[side][0]["target"], ".fx.tick")
            self.assertEqual(output[side][0]["column"], 7)
        self.assertIn("Configure timer · 250 ms", render_html([output]))
        self.assertIn("Head · Configure timer · 1 ms · feed.q:3:1", "\n".join(text_lines([output])))
        self.assertFalse(changes(base, self.snapshot('/ comment\n\\d .fx\n.z.ts:tick;\n\\t 0250\n')))
        kinds = [f["kind"] for _,f in sites(self.snapshot('.z.ts:{x};\n.z.ts:value `other;\nif[0b;.z.ts:worker];\n'))]
        self.assertIn("timer-handler-lambda", kinds)
        self.assertIn("unresolved-timer-handler", kinds)
        self.assertNotIn("timer-handler-reference", kinds)
        self.assertEqual(len(changes(self.snapshot('.z.ts:{x+1}\n'), self.snapshot('.z.ts:{x+2}\n'))), 1)
        self.assertEqual(changes(self.snapshot('.z.ts:{x+1}\n'), self.snapshot('.z.ts:{ x + 1 }\n')), [])
        head.unavailable.add("feed.q")
        self.assertFalse(changes(base, head))
