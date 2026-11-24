"""Compare native named dyad witnesses with the normal committed call-path CLI."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(ROOT))
from atlas.demo import fixture_git


def create(repo):
    git=fixture_git(repo)
    (repo/"worker.q").write_bytes((HERE/"worker.q").read_bytes())
    git("add",".")
    git("commit","-qm","Compare named dyadic q source forms")
    return git("rev-parse","HEAD")


def query(atlas,repo,revision,source,target,cache):
    args=[atlas,"call-path",source,target,"--repo",repo,"--ref",revision,"--cache",cache,"--format","json"]
    return json.loads(subprocess.check_output(args))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas",type=Path,required=True)
    parser.add_argument("--work",type=Path,required=True)
    parser.add_argument("--tick",type=Path,required=True)
    args=parser.parse_args()
    work=args.work.resolve()
    work.mkdir()
    repo=work/"project"
    revision=create(repo)
    plan=json.loads((HERE/"protocol.json").read_bytes())
    evaluated={}
    for case in plan["cases"]:
        name=case["source"]
        data=query(args.atlas.resolve(),repo,revision,".pathcheck."+name,plan["target"],work/"cache.sqlite")
        evaluated[name]=data
    actual=plan["public_control"]
    public=query(args.atlas.resolve(),args.tick.resolve(),actual["revision"],actual["source"],actual["target"],work/"cache.sqlite")
    result=dict(fixture_revision=revision,source_sha256=sha256((repo/"worker.q").read_bytes()).hexdigest(),cases=evaluated,public=public)
    print(json.dumps(result,sort_keys=True,indent=2))


if __name__=="__main__":
    main()
