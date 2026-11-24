"""Two named q processes have distinct instances of the same table symbol."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest

from atlas.demo import fixture_git

ROOT = Path(__file__).resolve().parents[1]


def project(repo):
    git=fixture_git(repo)
    config = dict(schema_version=1,processes={"live":["live.q","shared.q"],"archive":["past.q","shared.q"]},
                  deployment={"tables":{"live":{".feed.book":{"storage":"memory/live"}},
                                        "archive":{".feed.book":{"storage":"disk/archive"}}}})
    (repo/".qatlas.json").write_text(json.dumps(config))
    (repo/"shared.q").write_text(".desk.route:{[] select common:mark from .feed.book};\n")
    (repo/"past.q").write_text(".past.quote:{[] select quoted:mark from .feed.book};\n")
    for n in (1,2):
        (repo/"live.q").write_text(f".live.change:{{[] update mark:mark+{n} from `.feed.book}};\n"
                                   ".live.quote:{[]select quoted:mark from .feed.book};\n")
        git("add",".")
        git("commit","-qm","source "+str(n))


class TableScopeTests(unittest.TestCase):
    def test_live_writer_does_not_appear_as_writer_for_same_symbol_in_archived_store(self):
        with TemporaryDirectory() as tmp:
            repo,out = (Path(tmp)/name for name in ("source","output"))
            project(repo)
            subprocess.run([ROOT/"qatlas","bundle","--repo",repo,"--base","HEAD~","--head","HEAD","--out",out],
                           capture_output=True,check=True)
            db=json.loads((out/"data/system.json").read_bytes())
            index,table=next((i,t) for i,t in enumerate(db["tables"]) if t["name"]==".feed.book")
            groups={s["name"]:(i,s) for i,s in enumerate(table["scopes"])}
            archive_id,arch=groups["archive"]
            live_id,live=groups["live"]
            self.assertEqual(live["declared"]["storage"],"memory/live")
            self.assertEqual(arch["declared"]["storage"],"disk/archive")
            self.assertEqual([c["name"] for c in live["review_changes"]],[".live.change"])
            self.assertNotIn("review_changes",arch)
            owners=lambda scope:{db["functions"][table["sites"][i]["function"]]["name"] for i in scope["sites"]}
            self.assertEqual(owners(arch),{".past.quote",".desk.route"})
            self.assertEqual(owners(live),{".live.quote",".live.change",".desk.route"})
            report=json.loads((out/"data/review.json").read_bytes())
            readers={c["name"] for g in report["impact"]["groups"] for c in g["consumers"]}
            self.assertEqual(readers,{".live.quote",".desk.route"})
            html=(out/"review.html").read_text()
            self.assertIn(f'index.html#table/{index}/{live_id}',html)
            self.assertNotIn(f'index.html#table/{index}/{archive_id}',html)
