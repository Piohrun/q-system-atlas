"""Generate a wide q change over the independently defined eight-module scale fixture."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.cli import canonical
from atlas.demo import fixture_git
from examples.scale_corpus.generator import STAGES, project_guide, stage_source

EXTRAS={
    "retired/curve.q": (".old.retire:{[x]x+1}\n",None),
    "startup/clock.q": ("\\t 1000\n","\\t 250\n"),
    "ops/notes.q": ("/ Local runbook v1\n","/ Local runbook v2\n"),
    "ops/guard.q": (".triage.limit:12\n.triage.guard:{[x]x>.triage.limit}\n",
                    ".triage.limit:13\n.triage.guard:{[x]x>=.triage.limit}\n"),
    "ops/unchecked.q": (".triage.unverified:{[x]x+100}\n",".triage.unverified:{[x]x+100\n"),
    "roles/ownership.q": (".desk.context:{[value]value}\n",".desk.context:{[value]value}\n"),
    "startup/new.q": (None,".triage.queueSize:75\n"),
}


def generate(repo,shards=128):
    if not 1<=shards<=625:
        raise ValueError("Use 1–625 synthetic service shards.")
    git=fixture_git(repo)
    commits=[]
    for side in (0,1):
        guide=project_guide()
        guide["processes"].update({"Clock service":["startup/*.q"],"Operations":["ops/*.q"]})
        if side==0:
            guide["processes"]["Archive pricing"]=["retired/*.q","roles/*.q"]
            guide["capabilities"]["Retired curves"]=[".old.retire",".desk.context"]
        else:
            guide["processes"]["Live pricing"]=["roles/*.q"]
            guide["capabilities"]["Active curves"]=[".desk.context"]
        (repo/".qatlas.json").write_text(canonical(guide))
        for shard in range(shards):
            group=repo/f"services/desk{shard:04d}"
            group.mkdir(parents=True,exist_ok=True)
            for stage in STAGES:
                raw=stage_source(shard,stage,changed=bool(side) and stage=="gate")
                if side and stage=="calc":
                    raw=raw.replace("[p;qty]p*qty","[p;qty] p*qty")
                if side and shard%2==0 and stage=="feed":
                    raw=raw.replace("[row]row`qty}","[row]row`quantity}")
                (group/(stage+".q")).write_text(raw)
        for path,values in EXTRAS.items():
            p=repo/path
            p.parent.mkdir(exist_ok=True)
            if values[side] is None:
                p.unlink(missing_ok=True)
            else:
                p.write_text(values[side])
        git("add","--all")
        git("commit","-qm","Broad review fixture initial" if side==0 else "Review source rules, formatting, retirement and clock configuration")
        commits.append(git("rev-parse","HEAD"))
    return dict(base=commits[0],head=commits[1],shards=shards)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",required=True,type=Path,help="New directory")
    parser.add_argument("--shards",type=int,default=128)
    args=parser.parse_args()
    print(json.dumps(generate(args.repo,args.shards),indent=2,sort_keys=True))
