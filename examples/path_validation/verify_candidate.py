"""Independently score a frozen implementation against the original seven and follow-up cases."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from check import create, fixture_git, HERE, query


def score(report, expected, body, token):
    found=report["status"]=="source path found"
    site=report["hops"][0]["site"] if found else None
    if found:
        assert len(report["hops"])==1
        assert report["origin"]["name"]==report["hops"][0]["caller"]["name"]
        assert report["destination"]["name"]==report["hops"][0]["callee"]["name"]
        assert body.splitlines()[site["line"]-1][site["column"]-1:site["end_column"]-1]==token.encode()
    return dict(found=found,expected=expected,correct=found==expected,site=site,
                kind=report["hops"][0]["kind"] if found else None,gaps=[g["reason"] for g in report["gaps"]])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--atlas",type=Path,required=True)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--tick",type=Path,required=True)
    p.add_argument("--require-correct",action="store_true")
    args=p.parse_args()
    atlas,work=args.atlas.resolve(),args.work.resolve()
    work.mkdir()
    primary=work/"project"
    rev=create(primary)
    boundaries=work/"boundary"
    git=fixture_git(boundaries)
    (boundaries/"boundaries.q").write_bytes((HERE/"boundaries.q").read_bytes())
    git("add",".")
    git("commit","-qm","Distinguish the code entered after a q projection")
    b_rev=git("rev-parse","HEAD")
    native=json.loads((HERE/"recorded/native.json").read_bytes())
    followup=json.loads((HERE/"recorded/boundary.json").read_bytes())
    cache=work/"cache.sqlite"
    rows={}
    for n in native:
        name=n["name"]
        report=query(atlas,primary,rev,".pathcheck."+name,".pathcheck.combine",cache)
        rows[name]=score(report,n["hits"]>0,(primary/"worker.q").read_bytes(),"combine")
    for n in followup:
        name=n["function"]
        docs=[("combine","target")]
        if name=="returnedFunction":
            docs.append(("maker","maker"))
        for token,entry in docs:
            report=query(atlas,boundaries,b_rev,".bound."+name,".bound."+token,cache)
            rows[name+"->"+token]=score(report,n[entry]>0,(boundaries/"boundaries.q").read_bytes(),token)
    old=json.loads((HERE/"baseline.json").read_bytes())["public"]
    ctrl=json.loads((HERE/"protocol.json").read_bytes())["public_control"]
    current=query(atlas,args.tick.resolve(),ctrl["revision"],ctrl["source"],ctrl["target"],cache)
    route=[dict(callee=h["callee"]["name"],site=h["site"]) for h in current["hops"]]
    assert route==old
    doc=dict(primary_revision=rev,followup_revision=b_rev,analyzer=current["analyzer"],public_route=route,
             original_conditions_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),checks=rows,
             correct=sum(r["correct"] for r in rows.values()),total=len(rows))
    print(json.dumps(doc,sort_keys=True,indent=2))
    if args.require_correct and doc["correct"]!=doc["total"]:
        raise SystemExit(1)


if __name__=="__main__":
    main()
