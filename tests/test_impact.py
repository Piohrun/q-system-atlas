import copy
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from atlas.impact import impact_summary, render_impact_html, render_impact_text
from atlas.workspace import snapshots


class ImpactTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        repo = Path(tmp.name)
        def write(path, source):
            p = repo / path
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(source + "\n")
        def git(*args):
            subprocess.run(["git", "-C", repo, "-c", "user.name=Atlas", "-c", "user.email=atlas@example.invalid",
                            "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args], check=True)
        git("init", "-q")
        write(".qatlas.json", json.dumps(dict(schema_version=1, processes={"rdb": ["rdb/*", "shared/*"], "hdb": ["hdb/*", "shared/*"]})))
        write("rdb/writer.q", ".desk.mark:{[] update legacy:1 from `trade}")
        write("shared/call.q", ".desk.direct:{[] .desk.second[];.desk.mark[]}")
        write("rdb/call.q", ".desk.second:{[] .desk.direct[]}\n.desk.outer:{[] .desk.second[]}")
        write("hdb/cross.q", ".hdb.outer:{[] .desk.direct[]}\n.hdb.read:{[] select amt:px from trade}")
        write("rdb/<reads>.q", """.v.project:{[] select amt:px from trade}
.v.filter:{[] select sym from trade where px>0}
.v.group:{[] select n:count i by desk:px from trade}
.v.other:{[] select sym from trade}
.v.qualified:{[] select v:px from .desk.trade}
.v.unknown:{[] select from trade}
.v.legacy:{[] select legacy from trade}
.v.store:{[] select px from .cache}
""")
        git("add", ".")
        git("commit", "-qm", "base")
        write("rdb/writer.q", ".desk.mark:{[] .cache:input;update px:1 from `trade}")
        write("rdb/flow.q", ".summary:select amt:px from trade")
        git("add", ".")
        git("commit", "-qm", "head")
        cls.base, cls.head = snapshots(repo, ["HEAD~1", "HEAD"])
        key = "rdb/writer.q", ".desk.mark"
        cls.changes = [dict(path=key[0], name=key[1], status="modified", base=cls.base.definitions[key], head=cls.head.definitions[key])]
        cls.result = impact_summary(cls.changes, cls.base, cls.head)

    def group(self, side, result=None):
        return next(g for g in (result or self.result)["groups"] if g["side"] == side and g["name"] == ".desk.mark")

    def test_cycle_and_process_boundaries_and_provenance(self):
        rows = self.group("head")["indirect_callers"]
        self.assertEqual([(r["depth"], r["name"]) for r in rows], [(2, ".desk.second"), (3, ".desk.outer")])
        self.assertEqual(rows[-1]["scope"], "rdb")
        chain = rows[-1]["chain"]
        self.assertEqual([step["caller"] for step in chain], [".desk.direct", ".desk.second", ".desk.outer"])
        self.assertTrue(all(s["line"] > 0 and s["column"] > 0 for s in chain))
        self.assertEqual(chain[0]["callee_path"], "rdb/writer.q")

    def test_added_removed_and_qualified_column_roles(self):
        self.assertEqual({(w["dataset"], w["field"]) for w in self.group("head")["writes"]}, {("trade", "px"), (".cache", None)})
        hits = {(r["name"], r["role"]) for r in self.group("head")["consumers"]}
        self.assertTrue({(".v.project", "value"), (".v.filter", "filter"), (".v.group", "group"),
                         (".v.unknown", "fields-unresolved"), (".v.store", "table")}.issubset(hits))
        self.assertFalse({".v.other", ".hdb.read"} & {n for n, _ in hits})
        qualified, = [r for r in self.group("head")["consumers"] if r["name"] == ".v.qualified"]
        self.assertTrue(qualified["invocation_namespace"])
        self.assertEqual(qualified["reader_dataset"], ".desk.trade")
        self.assertEqual([(w["dataset"], w["field"]) for w in self.group("base")["writes"]], [("trade", "legacy")])
        self.assertIn((".v.legacy", "value"), [(r["name"], r["role"]) for r in self.group("base")["consumers"]])
        startup = next(g for g in self.result["groups"] if g["name"] == "<top level>")
        self.assertEqual(startup["writes"][0]["dataset"], ".summary")

    def test_bounds_incomplete_deltas_and_escaping(self):
        limited = impact_summary(self.changes, self.base, self.head, max_depth=1, max_results=1)
        head = self.group("head", limited)
        self.assertFalse(head["indirect_callers"])
        self.assertTrue(any("depth bound" in s for s in head["limitations"]))
        self.assertLessEqual(len(head["consumers"]), 1)
        unknown = [dict(self.changes[0], status="uncertain", head=None)]
        uncertain = self.group("comparison", impact_summary(unknown, self.base, self.head))
        self.assertFalse(uncertain["writes"])
        self.assertFalse(uncertain["indirect_callers"])
        ambiguous = copy.deepcopy(self.changes)
        ambiguous[0]["base"]["ambiguous"] = True
        self.assertTrue(self.group("comparison", impact_summary(ambiguous, self.base, self.head))["limitations"])
        self.assertIn("&lt;reads&gt;", render_impact_html(self.result))
        self.assertIn(".desk.second", render_impact_text(self.result))
        self.assertEqual(self.result, impact_summary(self.changes, self.base, self.head))
