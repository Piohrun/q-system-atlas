from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout

from atlas.cli import main
from atlas.deployment import build_deployment, deployment_changes, render_deployment_document, validate_deployment
from atlas.index import Snapshot
from atlas.repository import AtlasError
from atlas.workspace import snapshots

FIXTURE = Path(__file__).resolve().parents[1] / "examples/deployment"


class DeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        def git(*args):
            return subprocess.check_output(["git", "-C", cls.repo, *args], text=True).strip()
        git("init", "-q")
        for path in FIXTURE.iterdir():
            if path.is_file():
                (cls.repo / path.name).write_bytes(path.read_bytes())
        manifest = cls.repo / ".qatlas.json"
        obj = json.loads(manifest.read_bytes())
        obj["processes"]["tp"].append("shared.q")
        obj["processes"]["rdb"].append("shared.q")
        obj["deployment"]["tables"]["rdb"][".feed.unused"] = {"service": "aux"}
        obj["deployment"]["ipc_aliases"]["tp"][".ns.dest"] = "rdb"
        manifest.write_text(json.dumps(obj))
        (cls.repo / "shared.q").write_text('\\d .ns\nsend:{[x] neg[dest] (`upd;x)}\n')
        (cls.repo / "other.q").write_text('f:{[rows] neg[.wire.dest] (`upd;rows)}\n')
        git("add", ".")
        def commit(message):
            git("-c", "user.name=Atlas", "-c", "user.email=atlas@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-qm", message)
            return git("rev-parse", "HEAD")
        before = commit("base fixture")
        modified = obj["deployment"]["tables"]["hdb"][".feed.trade"]
        modified["storage"] = "store/archived"
        del obj["deployment"]["tables"]["rdb"][".feed.unused"]
        obj["deployment"]["ipc_aliases"]["tp"][".wire.dest"] = "hdb"
        obj["deployment"]["ipc_aliases"]["tp"][".wire.unused"] = "rdb"
        manifest.write_text(json.dumps(obj))
        git("add", manifest.name)
        after = commit("relocate declarations")
        cls.base, cls.head = snapshots(cls.repo, [before, after])
        manifest.write_text("{}")

    def test_tables_are_scoped_by_process_and_cited_to_source(self):
        result = build_deployment(self.base, binding=".feed.trade")
        self.assertEqual([r["process"] for r in result["declarations"]], ["hdb", "rdb"])
        hdb, rdb = result["declarations"]
        self.assertEqual(hdb["storage"], "store/history")
        self.assertEqual(rdb["storage"], "memory/rdb")
        self.assertEqual(hdb["pointer"], "/deployment/tables/hdb/.feed.trade")
        self.assertEqual({s["path"] for s in rdb["source_sites"]}, {"rdb.q"})
        self.assertEqual({s["role"] for s in rdb["source_sites"]},
                         {"literal table declaration", "query input", "named mutation target"})
        self.assertEqual([s["role"] for s in hdb["source_sites"]], ["query input"])
        self.assertTrue(all(s["source"] for r in result["declarations"] for s in r["source_sites"]))
        unused, = build_deployment(self.base, service="aux")["declarations"]
        self.assertEqual(unused["source_sites"], [])

    def test_handle_candidates_do_not_cross_process_or_shadowed_scopes(self):
        result = build_deployment(self.base)
        aliases = {(r["process"], r["binding"]):r for r in result["declarations"] if r["kind"] == "ipc_aliases"}
        for key, peer, name, role in [(("tp", ".wire.dest"), "rdb", ".pub.send", "possible asynchronous send"),
                                       (("hdb", ".wire.dest"), "tp", ".hist.ask", "application or lookup"),
                                       (("tp", ".ns.dest"), "rdb", ".ns.send", "possible asynchronous send")]:
            with self.subTest(key=key):
                row = aliases[key]
                self.assertEqual(row["peer"], peer)
                self.assertEqual([(s["function"], s["role"]) for s in row["source_sites"]], [(name, role)])
        gaps = [(r["process"],r["expression"],r["reason"]) for r in result["unresolved_peers"]]
        self.assertEqual(len(gaps), 3)
        self.assertIn(("tp","dest","The handle expression is local or computed."), gaps)
        self.assertIn((None,".wire.dest","The file has no declared process."), gaps)
        self.assertIn(("rdb","dest","The process has no matching IPC alias."), gaps)

    def test_change_filter_searches_either_side_and_ignores_worktree(self):
        changes = deployment_changes(self.base, self.head)
        self.assertEqual(len(changes), 4)
        self.assertEqual(sorted(r["change"] for r in changes), ["added", "modified", "modified", "removed"])
        removed, = build_deployment(self.head, base=self.base, service="aux")["declaration_changes"]
        self.assertEqual(removed["before"], {"service":"aux"})
        self.assertIsNone(removed["after"])
        moved, = build_deployment(self.head, base=self.base, storage="store/history")["declaration_changes"]
        self.assertEqual([moved[key]["storage"] for key in ("before", "after")], ["store/history", "store/archived"])
        result = build_deployment(self.head, base=self.base, process="tp", binding=".wire.dest", peer="rdb")
        self.assertEqual(result["declarations"], [])
        self.assertEqual(result["declaration_changes"][0]["after"], {"peer":"hdb"})
        html = render_deployment_document(build_deployment(self.head, base=self.base, process="tp"))
        self.assertIn("Declaration changes since", html)
        self.assertIn("possible asynchronous send", html)
        self.assertIn("local or computed", html)

    def test_invalid_and_absent_declarations(self):
        procs = {"tp": ["*.q"]}
        for data in (None, [], {"peers": {}}, {"tables": []}, {"tables":{"missing": {}}},
                     {"tables":{"tp":{".a..b":{"service":"a"}}}}, {"tables":{"tp":{"n":{}}}},
                     {"tables":{"tp":{"n":{"schema":"s"}}}}, {"tables":{"tp":{"n":{"service":["s"]}}}},
                     {"tables":{"tp":{"n":{"storage":"a\nb"}}}}, {"ipc_aliases":{"tp":{"h":"missing"}}},
                     {"ipc_aliases":{"tp":{"h":123}}}):
            with self.subTest(data=data), self.assertRaises(AtlasError):
                validate_deployment(data, procs)
        empty = Snapshot("a" * 40, config={"processes":{}})
        rows = build_deployment(empty, base=empty)
        self.assertEqual((rows["declarations"], rows["declaration_changes"]), ([], []))
        xss = deepcopy(self.base)
        xss.config["deployment"]["tables"]["rdb"][".feed.trade"]["service"] = "<script>evil()</script>"
        rendered = render_deployment_document(build_deployment(xss, binding=".feed.trade"))
        self.assertNotIn("<script>", rendered)
        self.assertIn("&lt;script&gt;", rendered)

    def test_manifest_only_change_is_visible_in_every_review_format(self):
        for fmt in ("brief", "text", "html", "json"):
            with self.subTest(fmt=fmt):
                output = StringIO()
                with redirect_stdout(output):
                    status = main(["review", "--repo", str(self.repo), "--base", self.base.revision,
                                   "--head", self.head.revision, "--format", fmt])
                self.assertEqual(status, 0)
                rendered = output.getvalue()
                self.assertIn("store/archived", rendered)
                if fmt == "json":
                    self.assertEqual(json.loads(rendered)["changed_files"], [])
                else:
                    self.assertIn("Deployment declaration changes", rendered)

    def test_cli_json_filters_and_pins(self):
        output = StringIO()
        with redirect_stdout(output):
            status = main(["deployment", "--repo", str(self.repo), "--base", self.base.revision,
                           "--ref", self.head.revision, "--process", "tp", "--binding", ".wire.dest", "--format", "json"])
        self.assertEqual(status, 0)
        doc = json.loads(output.getvalue())
        self.assertEqual(doc["revision"], self.head.revision)
        self.assertEqual(doc["declarations"][0]["peer"], "hdb")
        self.assertEqual(doc["declaration_changes"][0]["before"], {"peer": "rdb"})
