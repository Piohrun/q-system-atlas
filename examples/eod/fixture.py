"""Create the synthetic EOD repository used by the offline qualifier and native capture."""
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from atlas.demo import fixture_git


def fixture(path):
    git=fixture_git(path)
    (path/"src").mkdir()
    (path/".qatlas.json").write_text(json.dumps({"schema_version":1,"processes":{"EOD writer":["src/*.q"]}})+"\n")
    refs={}
    for side in ("base","head"):
        (path/"src/eod.q").write_bytes((HERE/(side+".q")).read_bytes())
        git("add",".")
        git("commit","-qm",side+" EOD storage contract")
        refs[side]=git("rev-parse","HEAD")
    return refs
