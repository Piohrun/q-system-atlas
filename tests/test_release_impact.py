import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from atlas.map_delta import compare as map_delta
from atlas.release_impact import compare
from atlas.workspace import snapshots


class ReleaseImpactTests(unittest.TestCase):
    def history(self, revisions, config=None):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = Path(tmp.name, "repo")
        git = fixture_git(repo)
        if config is None:
            config = self.config({"Book": "book.q"})
        (repo / ".qatlas.json").write_text(json.dumps(config))
        refs = []
        for i, files in enumerate(revisions):
            for name, text in files.items():
                path = repo / name
                if text is None:
                    path.unlink()
                else:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(text)
            git("add", ".")
            git("commit", "-qm", str(i))
            refs.append(git("rev-parse", "HEAD"))
        return snapshots(repo, refs)

    def config(self, roles):
        return dict(schema_version=1, processes={name: [path] for name, path in roles.items()},
                    load_contexts={name: {"entrypoint": path} for name, path in roles.items()})

    def inventory(self, **opts):
        return dict(dict(assets={}, launch_flags=[], declared_complete=True, runtime_id="test-q"), **opts)

    def report(self, before, after, **extras):
        inputs = {side: {p: self.inventory() for p in rev.config["processes"]}
                  for side, rev in (("base", before), ("head", after))}
        for side, procs in extras.items():
            for name, items in procs.items():
                inputs[side][name].update(items)
        model = compare(before, after, {}, inputs)
        self.assertIs(model["advisory"], True)
        return {p["process"]: p for p in model["processes"]}

    def test_layout_math_and_removed_function(self):
        versions = [".book.price:{[x]x*2}\n", "/ review\n.book.price:{[x] x*2}\n",
                    ".book.price:{[x]x*3}\n", ".book.other:{[x]x*3}\n"]
        a, b, c, d = self.history([{"book.q": src} for src in versions])
        layout = self.report(a, b)["Book"]
        self.assertEqual(layout["status"], "layout-only")
        self.assertNotEqual(layout["base"]["release_sha256"], layout["head"]["release_sha256"])
        self.assertEqual(layout["base"]["semantic_sha256"], layout["head"]["semantic_sha256"])
        body = self.report(b, c)["Book"]
        self.assertEqual(body["status"], "reload-review")
        self.assertEqual(body["reasons"][0]["head"], {"path": "book.q", "line": 1, "column": 1})
        self.assertNotEqual(body["base"]["semantic_sha256"], body["head"]["semantic_sha256"])
        self.assertEqual(body["base"]["contract_sha256"], body["head"]["contract_sha256"])
        self.assertEqual(self.report(c, d)["Book"]["status"], "restart-review")

    def test_persistent_dynamic_load_and_missing_deployment_inventory(self):
        a, b = self.history([{"book.q": 'system "l ",getenv `RULES\n', "outside.q": "other:{x}\n"},
                             {"outside.q": "other:{x+1}\n"}])
        role = compare(a, b, {})["processes"][0]
        self.assertEqual(role["status"], "uncertain")
        self.assertEqual(role["changed_files"], [])
        self.assertFalse(role["base"]["declared_complete"])
        self.assertEqual(role["base"]["release_sha256"], role["head"]["release_sha256"])
        for side in ("base", "head"):
            self.assertFalse(role[side]["complete"])
            self.assertTrue(any(gap.get("path") == "book.q" and gap.get("line") == 1 for gap in role[side]["gaps"]))

    def test_unchanged_table_initialization_is_a_whole_file_reload_hazard(self):
        a, b = self.history([{"book.q": ".book.trades:([]px:`float$());\n.book.calc:{x+1}\n"},
                             {"book.q": ".book.trades:([]px:`float$());\n.book.calc:{x+2}\n"}])
        row = self.report(a, b)["Book"]
        self.assertEqual(row["status"], "restart-review")
        self.assertIn("reload-side-effects", {r["kind"] for r in row["reasons"]})

    def test_ordered_q_loads_and_flags_are_part_of_raw_closure(self):
        src = {"book.q": "\\l one.q\n\\l two.q\n", "one.q": ".book.price:{x+1}\n", "two.q": ".book.price:{x+2}\n"}
        a,b = self.history([src, {"book.q": "\\l two.q\n\\l one.q\n"}])
        row = self.report(a,b,base={"Book":{"launch_flags":["-s","2"]}},head={"Book":{"launch_flags":["2","-s"]}})["Book"]
        self.assertEqual(row["status"], "restart-review")
        self.assertEqual([r["path"] for r in row["base"]["load_order"]], ["book.q","one.q","two.q"])
        self.assertEqual({r["kind"] for r in row["reasons"]}, {"startup-order","runtime","startup-source"})

    def test_peer_contract_review_for_unchanged_consumer(self):
        config = self.config({"TP":"tp.q","RDB":"rdb.q"})
        config["deployment"] = {"ipc_aliases":{"RDB":{".rdb.tp":"TP"}}}
        a, b = self.history([{"tp.q": ".tp.trade:([]px:`float$();sym:`symbol$());\n", "rdb.q": ".rdb.read:{x}\n"},
                             {"tp.q": ".tp.trade:([]sym:`symbol$();px:`float$());\n"}], config)
        result = self.report(a,b)
        tp, rdb = result["TP"], result["RDB"]
        self.assertNotEqual(tp["base"]["contract_sha256"], tp["head"]["contract_sha256"])
        self.assertEqual(rdb["base"]["release_sha256"], rdb["head"]["release_sha256"])
        self.assertEqual((rdb["status"], rdb["peers"]), ("contract-review", ["TP"]))

    def test_named_wire_contract_changes_dispatch_to_the_declared_consumers(self):
        a,b = self.history([{"tp.q": ".tp.run:{x}\n", "rdb.q": ".rdb.run:{x}\n", "other.q":"other:{x}\n"},
                            {"other.q": "other:{x*2}\n"}], self.config({"TP":"tp.q","RDB":"rdb.q"}))
        def contract(byte):
            asset = dict(sha256=byte*64, mode="100644")
            return dict(assets={"schemas/trade.json":asset}, contracts={"trade.upd":{
                "path":"schemas/trade.json","sha256":byte*64, "consumers":["RDB"]}})
        rows = self.report(a,b,base={"TP":contract("a")},head={"TP":contract("b")})
        self.assertEqual(rows["TP"]["status"], "contract-review")
        rdb = rows["RDB"]
        self.assertEqual((rdb["status"],rdb["changed_files"]), ("contract-review",[]))
        self.assertEqual(rdb["reasons"][0]["head"]["path"],"schemas/trade.json")

    def test_wire_artifact_mode_is_also_a_deployment_input(self):
        config = self.config({"Book": "book.q"})
        a, b = self.history([{"book.q": ".book.f:{x}\n", "unrelated.q": "f:{x}\n"},
                             {"unrelated.q": "f:{2*x}\n"}], config)
        def extra(mode):
            return {"Book": {"assets": {"schema.json": dict(sha256="a"*64, mode=mode)},
                             "contracts": {"wire": dict(path="schema.json", sha256="a"*64, consumers=[])}}}
        row = self.report(a, b, base=extra("100644"), head=extra("100755"))["Book"]
        self.assertNotEqual(row["base"]["release_sha256"], row["head"]["release_sha256"])
        self.assertEqual(row["base"]["contract_sha256"], row["head"]["contract_sha256"])
        self.assertEqual(row["status"], "restart-review")
        self.assertIn("Git mode changed", row["reasons"][0]["message"])

    def test_inherited_ipc_callback_and_named_helper_notify_the_peer(self):
        config = self.config({"Gateway": "main.q", "Risk": "risk.q"})
        config["deployment"] = {"ipc_aliases": {"Risk": {".risk.gateway": "Gateway"}}}
        a, b, c = self.history([
            {"main.q": "\\d .z\n\\l handler.q\n", "handler.q": "pg:{.quote.reply[x]}\n.quote.reply:{x+1}\n",
             "risk.q": ".risk.report:{x}\n"},
            {"handler.q": "pg:{enlist .quote.reply[x]}\n.quote.reply:{x+1}\n"},
            {"handler.q": "pg:{enlist .quote.reply[x]}\n.quote.reply:{x+2}\n"},
        ], config)
        callback, dependency = self.report(a, b), self.report(b, c)
        self.assertEqual(callback["Gateway"]["status"], "restart-review")
        self.assertTrue(any("Callback .z.pg" in r["message"] for r in callback["Gateway"]["reasons"]))
        self.assertEqual(dependency["Gateway"]["status"], "contract-review")
        self.assertTrue(any(".z.pg → .quote.reply" in r["message"] for r in dependency["Gateway"]["reasons"]))
        for result in (callback, dependency):
            row = result["Gateway"]
            self.assertNotEqual(row["base"]["contract_sha256"], row["head"]["contract_sha256"])
            self.assertEqual((result["Risk"]["status"], result["Risk"]["peers"]), ("contract-review", ["Gateway"]))

    def test_asset_modes_and_layout_of_data_initializers(self):
        a, b = self.history([{"book.q":".book.t:([]x:`float$());\n"},
                             {"book.q": "/ layout\n.book.t:([]x: `float$());\n"}])
        row = self.report(a,b)["Book"]
        self.assertEqual(row["status"],"layout-only")
        assets = lambda mode: {"Book":{"assets":{"start.sh":dict(sha256="a"*64,mode=mode)}}}
        changed = self.report(a,b,base=assets("100644"),head=assets("100755"))["Book"]
        self.assertEqual(changed["status"],"restart-review")
        asset = next(r for r in changed["changed_files"] if r["kind"]=="asset")
        self.assertEqual((asset["base_mode"],asset["head_mode"]),("100644","100755"))

    def test_shadowed_binding_and_captured_projection_require_runbook(self):
        a,b = self.history([
            {"book.q": "\\l earlier.q\n\\l later.q\n", "earlier.q":".book.p:{x+1}\n", "later.q":".book.p:{x+2}\n"},
            {"earlier.q":".book.p:{x+3}\n"}])
        row = self.report(a,b)["Book"]
        self.assertEqual(row["status"],"restart-review")
        self.assertIn("redefined-binding", {r["kind"] for r in row["reasons"]})
        a,b = self.history([{"book.q":".book.p:{[x;y]x+y}\n.book.cb:.book.p[3;]\n"},
                            {"book.q":".book.p:{[x;y]x*y}\n.book.cb:.book.p[3;]\n"}])
        row = self.report(a,b)["Book"]
        self.assertEqual(row["status"],"restart-review")
        self.assertTrue(row["incomplete_evidence"])
        self.assertIn("captured-function", {r["kind"] for r in row["reasons"]})

    def test_consumer_exposes_unchanged_missing_artifact(self):
        a,b = self.history([{"tp.q":".tp.go:{x}\n", "rdb.q":".rdb.go:{x}\n", "other.q":"other:{x}\n"},
                            {"other.q":"other:{x*2}\n"}], self.config({"TP":"tp.q","RDB":"rdb.q"}))
        wire = {"TP":{"contracts":{"prices":{"path":"missing.json","consumers":["RDB"],"sha256":None}}}}
        rdb = self.report(a,b,base=wire,head=wire)["RDB"]
        self.assertEqual(rdb["status"],"uncertain")
        for side in ("base","head"):
            self.assertFalse(rdb[side]["complete"])
            self.assertIn("Peer TP",rdb[side]["gaps"][0]["reason"])

    def test_dynamic_dependencies_in_loaded_unowned_script_are_visible(self):
        a,b = self.history([{"book.q":"\\l shared.q\n","shared.q":".calc:{[s;x] (value s) x}\n","notes.q":"note:{x}\n"},
                            {"notes.q":"note:{x+1}\n"}])
        book = self.report(a,b)["Book"]
        self.assertEqual(book["status"], "no-known-change")
        self.assertTrue(book["head"]["complete"])
        self.assertTrue(book["incomplete_evidence"])
        self.assertTrue(book["head"]["startup_complete"])
        self.assertTrue(any(g.get("path")=="shared.q" and g.get("line")==1 for g in book["head"]["analysis_gaps"]))

    def test_cross_file_captured_function_in_dispatch_table(self):
        for registration in (".book.cb:.book.p[3;]",".book.map:(enlist `fee)!enlist .book.p"):
            with self.subTest(registration=registration):
                a,b=self.history([{"book.q":"\\l ops.q\n\\l registration.q\n",
                                   "ops.q":".book.p:{[x;y]x+y}\n","registration.q":registration+"\n"},
                                  {"ops.q":".book.p:{[x;y]x*y}\n"}])
                row=self.report(a,b)["Book"]
                self.assertEqual(row["status"],"restart-review")
                self.assertEqual(row["source_status"],"restart-review")
                self.assertTrue(row["incomplete_evidence"])
                self.assertTrue(any(r["kind"]=="captured-function" and r.get("head",{}).get("path")=="registration.q"
                                    for r in row["reasons"]))

    def test_analysis_gaps_do_not_block_inventory_or_body_review(self):
        source = ".book.dynamic:{[s;x] (value s) x}\n"
        a, b = self.history([{"book.q": source + ".book.f:{x+1}\n"},
                             {"book.q": source + ".book.f:{x+2}\n"}])
        extra = {side: {"Book": self.inventory()} for side in ("base", "head")}
        report = compare(a, b, map_delta(a, b), extra)["processes"][0]
        self.assertEqual(report["status"], "reload-review")
        self.assertTrue(report["incomplete_evidence"])
        for side in ("base", "head"):
            self.assertTrue(report[side]["complete"])
            self.assertEqual(report[side]["gap_count"], 0)
            self.assertGreater(report[side]["analysis_gap_count"], 0)

    def test_startup_gap_cannot_hide_a_restart_or_peer_contract_review(self):
        config = self.config({"Book":"book.q", "Risk":"risk.q"})
        config["deployment"] = {"ipc_aliases":{"Risk":{".risk.book":"Book"}}}
        a, b = self.history([
            {"book.q":".book.t:([]px:`float$());\nsystem \"l \",getenv `RULES\n",
             "risk.q":'system "l ",getenv `RISK_RULES\n'},
            {"book.q":".book.t:([]px:`long$());\nsystem \"l \",getenv `RULES\n"},
        ], config)
        rows = self.report(a, b)
        self.assertEqual(rows["Book"]["status"], "restart-review")
        self.assertEqual(rows["Risk"]["status"], "contract-review")
        for role in rows.values():
            self.assertTrue(role["incomplete_evidence"])
            self.assertFalse(role["head"]["complete"])

    def test_withheld_callback_is_incomplete_evidence_of_an_interface_edit(self):
        config = self.config({"Gateway":"gateway.q", "Risk":"risk.q"})
        config["deployment"] = {"ipc_aliases":{"Risk":{".risk.gateway":"Gateway"}}}
        a, b = self.history([
            {"gateway.q":".z.pg:{x}\n", "risk.q":".risk.f:{x}\n"},
            {"gateway.q":".z.pg:{[x]\n"},
        ], config)
        rows = self.report(a, b)
        self.assertEqual(rows["Gateway"]["status"], "uncertain")
        self.assertTrue(rows["Gateway"]["incomplete_evidence"])
        self.assertEqual(rows["Risk"]["status"], "no-known-change")
        self.assertFalse(any(row["kind"] == "interface" for row in rows["Gateway"]["reasons"]))
