"""Script load edges preserve the runtime path assumptions and Git source anchors."""
from unittest import TestCase

from atlas.analyze import analyze_file
from atlas.dependencies import script_dependencies
from atlas.index import Snapshot
from atlas.workspace import grammar


class ScriptDependencyTests(TestCase):
    def test_literal_load_candidates_and_runtime_limits(self):
        code = r'''/ \l ignored.q
message:"\\l ignored.q"
/
\l ignored.q
system "l ignored.q"
\
\l ./init.q
\l src/lib.q
\l ../another.q
\l /srv/product.q
\l db
\l $QHOME/other.q
loadEnv:{system "l ",getenv[`MYDIR],"/env.q"}
loadFile:{[f]system "l ", f}
loadAny:{system x}
loadKnown:{system["l init.q"]}
printOnly:{system "pwd"}
other:"system \"l ignored.q\""
useLocal:{[system]system "l ignored.q"}
system "l missing.q"
system "l name with spaces.q"
'''
        with grammar() as library:
            result = analyze_file(code.encode(), library)
        self.assertFalse(result["withheld"], result["diagnostics"])
        snap = Snapshot("a" * 40)
        paths = ["deploy/start.q", "init.q", "deploy/init.q", "pkg/src/lib.q", "ignored.q"]
        snap.blobs = dict.fromkeys(paths, "blob")
        snap.load_sites = {"deploy/start.q": result["load_sites"]}
        files = {f["path"]: f for f in script_dependencies(snap)}
        loads = files["deploy/start.q"]["loads"]
        self.assertEqual([s["kind"] for s in loads], [
            "relative-script", "relative-script", "parent-relative", "absolute",
            "directory-or-resource", "environment", "environment", "dynamic-path",
            "dynamic-command", "relative-script", "relative-script", "unsupported-path"
        ])
        self.assertEqual(loads[0]["candidates"], ["deploy/init.q", "init.q"])
        self.assertEqual(loads[1]["candidates"], ["pkg/src/lib.q"])
        self.assertEqual(loads[-2]["candidates"], [])
        self.assertEqual(files["ignored.q"]["referenced_by"], [])
        incoming = files["init.q"]["referenced_by"]
        self.assertEqual([s["line"] for s in incoming], [7, 16])
        self.assertEqual(incoming[0], {"line": 7, "column": 1, "candidate_count": 2, "path": "deploy/start.q"})
        self.assertEqual(loads[0]["source"], r"\l ./init.q")
        self.assertEqual(loads[6]["column"], 10)


    def test_only_complete_commands_before_first_recovery_survive(self):
        raw = (b'\\l src/pricing.q\r\n.tst.desc["suite"]{\r\n'
               b'  should["price"]{x musteq 2;};\r\n}\r\n\\l after.q\r\n')
        with grammar() as library:
            result = analyze_file(raw, library)
        self.assertTrue(result["withheld"])
        self.assertEqual([(s["target"], s["line"], s["basis"]) for s in result["load_sites"]],
                         [("src/pricing.q", 1, "complete-command-before-recovery")])

    def test_crlf_trailing_comments_and_literal_markers(self):
        raw = (b'values:("/";"\\\\")\r\n/ \r\n\\l ignored.q\r\n'
               b' \\t\r\n\\l still-ignored.q\r\n\\\r\n'
               b'f:{[x]\r\n /\r\n x+1}\r\n\\l live.q\r\n\\\r\n\\l trailing.q\r\n')
        with grammar() as library:
            result = analyze_file(raw, library)
        self.assertFalse(result["withheld"], result["diagnostics"])
        self.assertEqual([(s["target"], s["line"]) for s in result["load_sites"]], [("live.q", 10)])
        self.assertEqual([(d["name"], d["line"]) for d in result["definitions"]], [("f", 7)])
