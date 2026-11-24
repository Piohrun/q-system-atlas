"""Recreate the second-revision bundle fixture and optionally repeat its native capture."""
import argparse
import json
from pathlib import Path
import subprocess

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.demo import fixture_git
from examples.foreign_keys.replay import PROBES, SOURCE, capture, project


def revisions(repo):
    git = fixture_git(repo)
    base = project(repo,git=git)
    app = repo / SOURCE
    app.write_bytes(app.read_bytes().replace(b".fk.desk:{[]select v:trader.desk", b".fk.desk:{[]select v:trader.area.region")
                    + b".fk.unmeasured:{[]select v:trader.desk from .fk.rows}\n")
    git("add",SOURCE)
    git("commit","-qm","Compare region attribution with an unchanged query")
    head = git("rev-parse","HEAD")
    return base,head


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True,help="New directory for the two-commit project.")
    parser.add_argument("--native-q",type=Path)
    parser.add_argument("--out",type=Path,help="New directory for the optional head recording.")
    args=parser.parse_args()
    if bool(args.native_q)!=bool(args.out):
        parser.error("Supply both --native-q and --out for a fresh head recording.")
    base,head=revisions(args.repo)
    if args.native_q:
        probes=dict(PROBES, desk="trader.area.region")
        recorded=capture(args.native_q.resolve(),args.repo.resolve(),head,"synthetic-new-selector",False,probes=probes)
        proc=subprocess.run([args.native_q.resolve(),"-q"],cwd=args.repo,input="\\l src/app.q\n-1 .j.j (.fk.desk[])`v;\nexit 0\n",
                            text=True,capture_output=True,check=True)
        if proc.stderr or json.loads(proc.stdout)!=["SE","NE"]:
            raise ValueError("Uninstrumented head returned a different region.")
        args.out.mkdir()
        (args.out/"synthetic-new-selector.json").write_text(json.dumps(recorded,sort_keys=True,indent=2)+"\n")
    print(base,head)
