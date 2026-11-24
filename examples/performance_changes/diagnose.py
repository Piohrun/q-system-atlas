"""Collect separate timed wrapper and cProfile evidence from already-populated study artifacts."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import pstats
import shutil
import subprocess
import sys

from paired import HERE, PLAN, args_for, measured, tree


def entries(path, app):
    stats=pstats.Stats(str(path))
    result=[]
    for (file,line,name),(primitive,calls,own,total,_) in stats.stats.items():
        if file.startswith(str(app)+"/"):
            file=Path(file).relative_to(app).as_posix()
        elif "/python" in file and file.startswith("/"):
            file="stdlib/"+file.rsplit("/python",1)[-1].split("/",1)[-1]
        result.append(dict(file=file,line=line,name=name,calls=calls,own_s=own,inclusive_s=total))
    own=sorted(result,key=lambda r:-r["own_s"])[:70]
    inclusive=sorted(result,key=lambda r:-r["inclusive_s"])[:100]
    return dict(total_s=stats.total_tt,calls=stats.total_calls,top_self=own,top_inclusive=inclusive)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--torq",type=Path,required=True)
    parser.add_argument("--large",type=Path,required=True)
    parser.add_argument("--names",nargs="+",required=True)
    args=parser.parse_args()
    root=args.root.resolve()
    inputs=dict(torq=args.torq.resolve(),large=args.large.resolve())
    pairs=json.loads((root/"pairs.json").read_bytes())
    measurements=[]
    profiles={}
    for rep in (1,2,3):
        for workload,repo in inputs.items():
            for name in (args.names if rep%2 else args.names[::-1]):
                app=root/name
                work=root/"profile-work"
                work.mkdir()
                cache=work/"cache.sqlite"
                shutil.copyfile(root/f"{name}-{workload}.sqlite",cache)
                env=dict(os.environ,PYTHONHASHSEED="0",LC_ALL="C",QATLAS_PARSER_DIR=str(root/(name+"-parser")))
                cli=args_for("bundle",repo,PLAN["inputs"][workload],cache,work)
                phases=work/"phases.json"
                timing=measured([sys.executable,HERE/"phase.py",app,phases,*cli],env,work/"stdout")
                phase=json.loads(phases.read_bytes())
                assert tree(work/"bundle")==pairs["outputs"][name+"-"+workload+"-bundle"]
                measurements.append(dict(repetition=rep,workload=workload,implementation=name,process=timing,**phase))
                shutil.rmtree(work/"bundle")
                if rep==1:
                    p=root/f"cprofile-{name}-{workload}.pstats"
                    measured([sys.executable,"-m","cProfile","-o",p,app/"qatlas",*cli],env,work/"stdout")
                    profiles[name+"-"+workload]=entries(p,app)
                    assert tree(work/"bundle")==pairs["outputs"][name+"-"+workload+"-bundle"]
                shutil.rmtree(work)
    (root/"diagnostics.json").write_text(json.dumps(dict(phases=measurements,profiles=profiles),indent=2,sort_keys=True)+"\n")


if __name__=="__main__":
    main()
