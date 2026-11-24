import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.load_context import context_diff, context_lines, validate_contexts
from atlas.repository import AtlasError
from atlas.workspace import snapshots
from examples.load_context.check import create_fixture


class ContextTests(unittest.TestCase):
    def test_changed_nested_load_order_pins_two_different_targets(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "history"
            base, head = create_fixture(repo)
            before, after = snapshots(repo, [base, head])
            row, = context_diff(before.load_contexts, after.load_contexts)
            self.assertEqual(row["process"], "Night")
            change, = row["bindings"]
            self.assertEqual((change["name"], change["base"]["path"], change["head"]["path"]),
                             (".night.price", "rules/override.q", "rules/common.q"))
            for snap in before, after:
                day = {b["name"]: b for b in snap.load_contexts["Day"]["bindings"]}
                self.assertEqual(day[".day.quote"]["applications"][0]["declared_target"]["path"], "rules/common.q")
                self.assertIn(".local.marker", day)
            output = subprocess.check_output([Path(__file__).resolve().parents[1] / "qatlas", "review", "--repo", repo,
                                              "--base", base, "--head", head, "--format", "html"], text=True)
            self.assertIn("Process startup changes", output)
            self.assertIn(".night.price", output)

    def test_computed_or_incomplete_launch_withholds_all_final_bindings(self):
        for ending in ('system "l ",getenv "SCRIPT"', '\\l boot.q', '\\l missing.q', '\\l ../outside.q'):
            with self.subTest(ending=ending), TemporaryDirectory() as tmp:
                repo = Path(tmp) / "repo"
                git = fixture_git(repo)
                config = {"schema_version": 1, "processes": {"P": ["*.q"]}, "load_contexts": {"P": {"entrypoint": "boot.q"}}}
                (repo / ".qatlas.json").write_text(json.dumps(config))
                (repo / "boot.q").write_text("price:{x+1};\n" + ending + "\nlate:{x};\n")
                git("add", ".")
                git("commit", "-qm", "partial launch")
                snap, = snapshots(repo, ["HEAD"])
                ctx = snap.load_contexts["P"]
                self.assertFalse(ctx["complete"])
                self.assertEqual(len(ctx["gaps"]), 1)
                self.assertEqual([(b["name"], b["selected"]) for b in ctx["bindings"]], [("price", None)])

    def test_bare_qsql_operator_can_select_a_table_column_after_startup(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            git = fixture_git(repo)
            (repo / ".qatlas.json").write_text(json.dumps(dict(schema_version=1, processes={"P": ["*.q"]},
                                                                load_contexts={"P": {"entrypoint": "boot.q"}})))
            (repo / "boot.q").write_text("\\d .desk\ncalc:{[x]x+100};\n"
                                        "inspect:{[t]exec calc[v] from t};\nexplicit:{[t]exec .desk.calc[v] from t};\n")
            git("add", ".")
            git("commit", "-qm", "qSQL input can shadow an operator")
            snap, = snapshots(repo, ["HEAD"])
            ctx = snap.load_contexts["P"]
            self.assertTrue(ctx["complete"])
            bindings = {b["name"]: b for b in ctx["bindings"]}
            bare, = bindings[".desk.inspect"]["applications"]
            qualified, = bindings[".desk.explicit"]["applications"]
            self.assertIsNone(bare["declared_target"])
            self.assertEqual(bare["candidate_binding"], qualified["declared_target"])
            self.assertIn("table column or .desk.calc at boot.q:2", "\n".join(context_lines(snap.load_contexts)))

    def test_rejects_invalid_declaration_paths(self):
        for config in ({"entrypoint": "../a.q"}, {"entrypoint": "x.q", "cwd": "/bin"},
                       {"entrypoint": "x.q", "namespace": ".bad name"}, {"entrypoint": "x.q", "preloads": "a.q"}):
            with self.subTest(config=config), self.assertRaises(AtlasError):
                validate_contexts({"process": config}, {"process": ["*.q"]})

    def test_typed_empty_table_selects_data_and_dynamic_initializer_stops(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            git = fixture_git(repo)
            (repo / ".qatlas.json").write_text(json.dumps(dict(schema_version=1, processes={"P": ["*.q"]},
                                                                load_contexts={"P": {"entrypoint": "boot.q"}})))
            for label, px in (("typed", "`float$()"), ("computed", "init[]")):
                (repo / "boot.q").write_text(f"\\d .desk\nbook:([]px:{px});\nfirstRow:{{[] book[0]}};\n")
                git("add", ".")
                git("commit", "-qm", label)
            before, after = snapshots(repo, ("HEAD~", "HEAD"))
            ctx = before.load_contexts["P"]
            self.assertTrue(ctx["complete"])
            reader = next(b for b in ctx["bindings"] if b["name"] == ".desk.firstRow")
            self.assertEqual(reader["applications"][0]["declared_target"]["kind"], "data")
            self.assertFalse(after.load_contexts["P"]["complete"])
