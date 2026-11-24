import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.schema_analysis import compare_shapes, inventory
from atlas.workspace import snapshots

BASE = """\\d .desk
book:([sym:`symbol$()] amount:`long$();mark:`float$();when:`timestamp$();tag:`s#`symbol$();aux:extra);
fallback:{[flag] $[flag;([]price:`float$());([]price:`int$())]};
"""
HEAD = """\\d .desk
book:([sym:`symbol$();when:`timestamp$()] mark:`float$();amount:`int$();tag:`symbol$();aux:0#0n);
fallback:{[flag] $[flag;([]price:`float$());([]price:`long$())]};
"""


class SchemaTests(unittest.TestCase):
    def fixture(self, tmp, base, head):
        repo = Path(tmp) / "repo"
        git = fixture_git(repo)
        for label, code in (("base", base), ("head", head)):
            (repo / "schema.q").write_text(code)
            git("add", ".")
            git("commit", "-qm", label)
        return repo

    def test_declared_types_key_order_attribute_and_unknown(self):
        with TemporaryDirectory() as tmp:
            repo = self.fixture(tmp, BASE, HEAD)
            before, after = [inventory(snap) for snap in snapshots(repo, ("HEAD~", "HEAD"))]
            base = next(t for t in before["declarations"] if t["table"] == ".desk.book")
            self.assertTrue(base["complete_columns"])
            self.assertEqual([(c["name"], c["q_type"], c["attribute"]) for c in base["columns"]], [
                ("sym", "symbol", None), ("amount", "long", None), ("mark", "float", None),
                ("when", "timestamp", None), ("tag", "symbol", "`s"), ("aux", None, None)])
            changed = compare_shapes(before, after)
            row = next(t for t in changed if t["table"] == ".desk.book")
            kinds = {f["name"]: f["effects"] for f in row["fields"]}
            self.assertEqual(kinds["amount"], ["type changed", "ordinal changed"])
            self.assertEqual(kinds["when"], ["role changed", "ordinal changed"])
            self.assertEqual(kinds["tag"], ["attribute changed"])
            self.assertEqual(kinds["aux"], ["type unresolved on one side"])
            self.assertNotIn("sym", kinds)
            fallback = next(t for t in changed if t["function"] == ".desk.fallback")
            self.assertEqual([t["guards"][0]["branch"] for t in fallback["head"]], ["true", "false"])
            self.assertEqual(fallback["status"], "multiple literal sites")
            self.assertFalse(fallback["fields"])
            raw = subprocess.check_output([Path(__file__).resolve().parents[1] / "qatlas", "review", "--repo", repo,
                                           "--base", "HEAD~", "--format", "json"])
            self.assertEqual(json.loads(raw)["schema_changes"], changed)

    def test_missing_syntax_does_not_remove_column_and_domains_stay_unknown(self):
        with TemporaryDirectory() as tmp:
            repo = self.fixture(tmp, 'trade:([]ticker:`enumName$();local:`$();letter:"";u:enlist x);\n',
                                'trade:([]price:\n')
            before, after = [inventory(snap) for snap in snapshots(repo, ("HEAD~", "HEAD"))]
            item, = before["declarations"]
            self.assertEqual([c["q_type"] for c in item["columns"]], [None, "symbol", "char", None])
            change, = compare_shapes(before, after)
            self.assertEqual(change["status"], "source withheld")
            self.assertFalse(change["fields"])

    def test_constant_trap_fallback_remains_conditional(self):
        with TemporaryDirectory() as tmp:
            old = '\\d .desk\nbook:@[value;`book;([]amount:`long$();px:`float$())];\n'
            repo = self.fixture(tmp, old, old.replace("amount:`long", "amount:`int"))
            before, after = [inventory(snap) for snap in snapshots(repo, ("HEAD~", "HEAD"))]
            row, = compare_shapes(before, after)
            self.assertEqual(row["table"], ".desk.book")
            self.assertEqual(row["fields"][0]["name"], "amount")
            entry, = row["head"]
            self.assertEqual([(g["form"], g["branch"]) for g in entry["guards"]], [("@", "error")])
            self.assertEqual(entry["columns"][1]["q_type"], "float")
