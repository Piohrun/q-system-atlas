import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git
from examples.change_navigator.generator import generate

ROOT=Path(__file__).resolve().parents[1]


class ChangeInventoryTests(unittest.TestCase):
    @staticmethod
    def bundle(repo, base, head, dest):
        subprocess.run([ROOT/"qatlas","bundle","--repo",repo,"--base",base,"--head",head,"--out",dest],
                       check=True,capture_output=True)
        return json.loads((dest/"data/system.json").read_bytes())["change_inventory"],json.loads((dest/"data/review.json").read_bytes())

    def test_every_q_change_repr_handles_actual_removal_and_withheld_source(self):
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)/"app"
            refs=generate(repo,shards=2)
            model,review=self.bundle(repo,refs["base"],refs["head"],Path(tmp)/"output")
        rows=model["rows"]
        self.assertEqual({x["path"] for x in review["changed_files"]} - {r["path"] for r in rows},set())
        self.assertEqual(len([r for r in rows if r["symbol"]]), len(review["changes"]))
        self.assertEqual(set(r["id"] for r in rows), {str(i+1) for i in range(len(rows))})
        removed, = [r for r in rows if r["status"]=="removed"]
        self.assertEqual((removed["symbol"],removed["head"],removed["base"]["column"]),(".old.retire",None,1))
        self.assertEqual(removed["base"]["capabilities"],["Retired curves"])
        uncertain, = [r for r in rows if r["symbol"]==".triage.unverified"]
        self.assertEqual(uncertain["status"],"uncertain")
        raw, = [r for r in rows if r["path"]==uncertain["path"] and not r["symbol"]]
        self.assertEqual(raw["head"]["coverage"],"analysis withheld")
        clock, = [r for r in rows if r["path"]=="startup/clock.q"]
        self.assertEqual([clock[s]["column"] for s in ("base","head")],[4,4])
        self.assertTrue(clock["review"].startswith("timer-change-"))
        change, = [r for r in rows if r["symbol"]==".desk.context"]
        self.assertEqual((change["kind"],change["base"]["processes"],change["head"]["processes"]),
                         ("context",["Archive pricing"],["Live pricing"]))
        self.assertEqual({r["kind"] for r in rows if r["path"]=="ops/guard.q"},{"syntax","top-level"})
        self.assertEqual(model["counts"]["layout"],2)

    def test_multiple_hunks_unicode_and_unreadable_bytes_preserve_truthful_anchors(self):
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)/"app"
            git=fixture_git(repo)
            for label, rate, value, footer in (("base",100,11,b""),("head",250,12,b"\0")):
                (repo/"main.q").write_text(f'.cfg:"€{value}"\n.keep:1\n\\t {rate}\n')
                (repo/"opaque.q").write_bytes(b'f:{[x]x}\n'+footer)
                git("add",".")
                git("commit","-qm",label)
            model,_=self.bundle(repo,"HEAD~","HEAD",Path(tmp)/"out")
        rows=[r for r in model["rows"] if r["path"]=="main.q"]
        self.assertEqual([r["review"] for r in rows],["startup-change-0","timer-change-0"])
        self.assertEqual([r["head"]["column"] for r in rows],[11,4])
        opaque,=[r for r in model["rows"] if r["kind"]=="file" and r["path"]=="opaque.q"]
        self.assertEqual(opaque["status"],"uncertain")
        self.assertNotIn("line",opaque["head"])


    def test_large_script_omissions_keep_exact_old_and_new_source_locations(self):
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)/"app"
            git=fixture_git(repo)
            for val in (1,2):
                code=[f'.cfg.n{i}:{val}' for i in range(125)]
                code.append('.cfg.stable:10')
                code.append(f'.cfg.last:{val}')
                (repo/"config.q").write_text("\n".join(code)+"\n")
                git("add",".")
                git("commit","-qm",str(val))
            model,_=self.bundle(repo,"HEAD~","HEAD",Path(tmp)/"out")
        first,final=model["rows"]
        self.assertEqual(first["statements"]["head"],dict(total=125,omitted=5))
        self.assertEqual(final["statements"]["base"],dict(total=1,omitted=1))
        self.assertEqual([final[s]["line"] for s in ("base","head")],[127,127])


    def test_possible_path_move_keeps_both_actual_statuses_and_source_identities(self):
        with TemporaryDirectory() as tmp:
            repo=Path(tmp)/"app"
            git=fixture_git(repo)
            before,after=(repo/name for name in ("desk.q","archive.q"))
            before.write_text(".desk.curve:{[n]10*n}\n")
            git("add",".")
            git("commit","-qm","Old path")
            before.rename(after)
            git("add","--all")
            git("commit","-qm","Move unchanged q definition")
            model,_=self.bundle(repo,"HEAD~","HEAD",Path(tmp)/"out")
        rows={r["status"]:r for r in model["rows"]}
        self.assertEqual(set(rows),{"added","removed"})
        for lhs,other,side in (("removed","added","head"),("added","removed","base")):
            move=rows[lhs]["possible_move"]
            self.assertEqual((move["side"],move["path"],move["line"],move["column"],move["blob"]),
                             (side,rows[other]["path"],1,1,rows[other][side]["blob"]))
