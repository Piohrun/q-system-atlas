from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.analyze import analyze_file
from atlas.lineage import collect_lineage, render_lineage_document
from atlas.render import render_html, render_text
from atlas.review import compare
from atlas.workspace import grammar, snapshots


EXAMPLE = Path(__file__).resolve().parents[1] / "examples/amend_sites"
LABELS = json.loads((EXAMPLE / "labels.json").read_text())["cases"]
FOLLOWUP = json.loads((EXAMPLE / "followup.json").read_text())["cases"] + json.loads((EXAMPLE / "index_controls.json").read_text())["cases"]
SOURCE = ('.am.tbl:([]sym:`a`b;qty:10 20)\n.am.map:`sym`qty!(`a`b;10 20)\n'
          + ''.join('.am.' + i + ':' + expr + '\n' for i, _, expr, *_ in LABELS + FOLLOWUP)).encode()


class AmendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        context = grammar()
        cls.lib = context.__enter__()
        cls.addClassCleanup(context.__exit__, None, None, None)
        rows = analyze_file(SOURCE, cls.lib)
        assert not rows["diagnostics"]
        cls.sites = {d["name"][4:]: d["amend_sites"][0] for d in rows["definitions"]}
        assert len(cls.sites) == len(LABELS + FOLLOWUP)

    def test_native_state_errors_and_independent_file_readers(self):
        report = json.loads((EXAMPLE / "native.json").read_text())
        for name, key in (("labels", "protocol_sha256"), ("followup", "followup_sha256"), ("index_controls", "index_sha256")):
            self.assertEqual(report[key], sha256((EXAMPLE / (name + ".json")).read_bytes()).hexdigest())
        for key in ("states", "file_states"):
            for digest, state in report[key].items():
                self.assertEqual(digest, sha256(json.dumps(state, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
        expected_changes = dict(A02="table", A04="table", A06="map", A07="table", A09="table", A10="rootFlag",
                                A11="nsFlag", A12="rootRel", A13="nsRel", A21="table", A23="table", A25="map",
                                A27="table", A31="vector", A32="table", A36="map", A37="rootRel",
                                A38="vector", A40="table", A48="table", A49="map")
        errors = dict(A05="type", A14="type", A15="type", A22="type", A33="nyi", A35="type", A41="reject", A42="mismatch", A50="type")
        disk_keys = dict(A43="flat", A44="vec", A45="splay", A46="missing")
        all_ids = []
        cases = LABELS + FOLLOWUP
        self.assertEqual(len(cases), len(report["cases"]))
        for (ident, _, body, *_), row in zip(cases, report["cases"]):
            all_ids.append(ident)
            self.assertEqual(row["id"], ident)
            self.assertEqual(row["body_sha256"], sha256(body.encode()).hexdigest())
            before, after = (report["states"][row[k]] for k in ("before", "after"))
            self.assertEqual([k for k in before if before[k] != after[k]], [expected_changes[ident]] if ident in expected_changes else [], ident)
            self.assertEqual(row["returned"].get("error"), errors.get(ident), ident)
            self.assertEqual(row["compiled"], {"error":"nyi"} if ident == "A33" else True)
            a,b = (report["file_states"][row[k]] for k in ("file_before", "file_after"))
            self.assertEqual(a["bytes"] != b["bytes"], ident in disk_keys, ident)
            self.assertEqual([k for k in a["values"] if a["values"][k] != b["values"][k]],
                             [disk_keys[ident]] if ident in disk_keys else [], ident)
        self.assertEqual(len(set(all_ids)), 50)
        out = {r["id"]:r["returned"] for r in report["cases"]}
        self.assertEqual([out[k]["type"] for k in ["A08","A09","A18","A19","A20","A29","A30","A39","A40"]],
                         [98,-11,104,98,-7,98,99,98,-11])
        self.assertEqual([r["qty"] for r in out["A01"]["value"]], [-10,-20])

    def test_operands_fields_and_limits(self):
        s = self.sites
        for ident in ("A01","A02","A03","A04","A21","A23","A26","A27","A28","A41","A47","A48"):
            self.assertEqual(s[ident]["field_candidate"]["field"], "qty")
            self.assertEqual(s[ident]["field_candidate"]["declaration"]["line"], 1)
        self.assertEqual(s["A01"]["field_candidate"]["effect"], "returned table value")
        self.assertEqual(s["A02"]["field_candidate"]["effect"], "possible named table change")
        self.assertEqual(s["A29"]["field_candidate"]["scope"], "inline table value")
        for ident in ("A05","A06","A07","A08","A09","A10","A11","A12","A14","A15","A18","A19",
                      "A22","A24","A25","A30","A31","A32","A33","A34","A35","A36","A39","A40","A42","A49","A50"):
            self.assertNotIn("field_candidate", s[ident], ident)
        for ident in ("A16","A17"):
            self.assertEqual(s[ident]["form"], "protected application")
        self.assertEqual(s["A18"]["holes"], [1])
        self.assertEqual(s["A33"]["form"], "unsupported chained indexed assignment")
        self.assertEqual(s["A37"]["operand"]["kind"], "unqualified indexed binding")
        self.assertEqual(s["A12"]["operand"]["kind"], "relative symbol handle")
        self.assertNotIn("binding", s["A12"]["operand"])
        self.assertEqual(s["A24"]["operand"]["local"], "t")
        self.assertEqual(s["A26"]["guards"][0]["expression"], "flag")
        self.assertEqual([k for k,v in s.items() if "file_operation" in v], ["A43","A44","A45","A46"])
        self.assertEqual(s["A43"]["file_operation"], dict(kind="possible append", payload="table literal", layout="unverified"))
        self.assertEqual(s["A44"]["file_operation"]["payload"], "expression")
        self.assertEqual(s["A43"]["operand"]["address"], "relative")

    def test_schema_guard_scope_and_utf8(self):
        src = """.q.tbl:([id:1 2] qty:1 2)
.q.keyed:{[] @[`.q.tbl;`qty;+;1]}
.q.valid:([]qty:1 2)
.q.dead:{[] if[0b;@[`.q.valid;`qty;+;1]]}
.q.f:{[qty] "£";.q.valid[0;`qty]+:qty}
.q.outer:{[] {[] @[`.q.valid;`qty;neg]}}
.q.later:{[] @[`.q.late;`qty;+;1]}
.q.late:([]qty:1 2)
.q.old:([]qty:1 2)
.q.old:10 20
.q.amb:{[] @[`.q.old;`qty;+;1]}
.q.valid[0;`qty]+:1
\\
.q.ignored:{[] @[`.q.valid;`qty;+;1]}
""".encode()
        parsed = analyze_file(src, self.lib)
        self.assertFalse(parsed["diagnostics"])
        rows = {d["name"]:d.get("amend_sites",[]) for d in parsed["definitions"]}
        self.assertFalse(rows[".q.outer"])
        self.assertNotIn(".q.ignored", rows)
        for key in ("keyed","dead","later","amb"):
            self.assertNotIn("field_candidate", rows[".q."+key][0], key)
        site = rows[".q.f"][0]
        self.assertEqual(site["field_candidate"]["binding"], ".q.valid")
        line = src.splitlines()[site["line"]-1]
        for k, expected in (("selector",b"`qty"),("operand",b".q.valid"),("supplied_value",b"qty")):
            p = site[k]
            self.assertEqual(line[p["column"]-1:p["end_column"]-1], expected)
        self.assertTrue(any(s.get("amend_sites") for s in parsed["top_level"]))

    def test_git_lineage_and_ordinary_change_review(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            def git(*args):
                subprocess.run(["git","-C",str(repo),"-c","core.hooksPath=/dev/null","-c","commit.gpgsign=false",
                                "-c","user.name=Atlas","-c","user.email=test@example.invalid",*args],
                               check=True,capture_output=True)
            git("init","-q","--template=")
            f = repo / "main.q"
            f.write_bytes(SOURCE)
            (repo / "other.q").write_text(".other:{[] @[`.am.tbl;`qty;+;1]}\n")
            git("add",".")
            git("commit","-qm","base")
            f.write_bytes(SOURCE.replace(b".am.A02:{[] @[`.am.tbl;`qty;+;1]}",b".am.A02:{[] @[`.am.tbl;`qty;+;7]}"))
            git("add","main.q")
            git("commit","-qm","head")
            base,head = snapshots(repo,["HEAD~","HEAD"],library=self.lib)
            data = collect_lineage(head, ".am.tbl.qty", "downstream")
            self.assertFalse(data["operations"])
            self.assertFalse(data["trace"]["hops"])
            self.assertFalse(any(r["path"] == "other.q" for r in data["amend_sites"]))
            self.assertIn("possible named table change", render_lineage_document(data))
            row = next(s for s in data["amend_sites"] if s["function"] == ".am.A02")
            self.assertEqual(row["supplied_value"]["expression"], "7")
            self.assertEqual(row["blob"], head.blobs["main.q"])
            self.assertTrue(collect_lineage(head, "`:flat")["amend_sites"])
            review = compare(base,head,{"base":None,"head":None},({},{}))
            html = render_html(review)
            for txt in (html,render_text(review)):
                self.assertIn("possible field .am.tbl.qty", txt)
                self.assertIn("with 7", txt)
            self.assertIn('column declaration <a class="loc"',html)
            f.write_bytes(b"/ shifted byte positions\n" + f.read_bytes().replace(b"sym:`a`b;qty:10 20", b"sym:`a`b;size:10 20"))
            git("add","main.q")
            git("commit","-qm","schema only")
            removed = snapshots(repo,["HEAD"],library=self.lib)[0]
            for old,new,status,decl_side in ((head,removed,"lost","base"),(removed,head,"gained","head")):
                reviewed = compare(old,new,{"base":None,"head":None},({},{}))
                self.assertEqual([],reviewed["changes"])
                changes = reviewed["amend_declaration_changes"]
                chosen = next(c for c in changes if c["function"] == ".am.A02")
                self.assertEqual(status,chosen["status"])
                self.assertIsNotNone(chosen[decl_side]["declaration"])
                self.assertTrue(all(c["path"] == "main.q" for c in changes))
                self.assertNotIn(".am.A30", [c["function"] for c in changes])
                self.assertIn('site <a class="loc" href="#site-',render_html(reviewed))
                self.assertIn("Field evidence in unchanged amend sites",render_text(reviewed))
            from atlas.amend import declaration_changes
            for snap in (head, removed):
                snap.blobs.clear()
                snap.hashes.clear()
            row = declaration_changes(head,removed)[0]
            self.assertIsNone(row["base"]["blob"])
            self.assertIsNone(row["head"]["source_sha256"])
