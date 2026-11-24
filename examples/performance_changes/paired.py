"""Measure alternating complete CLI processes on frozen input commits. Linux, local Git only."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
from time import perf_counter_ns

HERE=Path(__file__).resolve().parent
PLAN=json.loads((HERE/"protocol.json").read_bytes())


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest(path):
    raw=path.read_bytes()
    return dict(bytes=len(raw),sha256=sha256(raw).hexdigest())


def run(cmd, **options):
    return subprocess.run(cmd,check=True,**options)


def tree(root):
    return {p.relative_to(root).as_posix():digest(p) for p in sorted(root.rglob("*")) if p.is_file()}


def measured(cmd, env, log):
    start=utc()
    with log.open("wb") as output:
        begin=perf_counter_ns()
        with subprocess.Popen(cmd,env=env,stdout=output) as proc:
            _,status,usage=os.wait4(proc.pid,0)
            proc.returncode=os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode,cmd)
        elapsed=perf_counter_ns()-begin
    return dict(start_utc=start,end_utc=utc(),seconds=elapsed/1e9,user_seconds=usage.ru_utime,
                system_seconds=usage.ru_stime,peak_rss_kib=usage.ru_maxrss,
                voluntary_switches=usage.ru_nvcsw,involuntary_switches=usage.ru_nivcsw)


def cache_info(path):
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
        return dict(receipt=digest(path),rule_rows=db.execute("select rules,count(*),sum(length(result)) from qatlas_parse group by rules").fetchall())


def args_for(task, project, refs, cache, folder):
    args=[task,"--repo",project,"--base",refs["base"],"--head",refs["head"],"--cache",cache]
    if task=="bundle":
        args.extend(["--out",folder/"bundle"])
    else:
        args.extend(["--format","json","--html",folder/"review.html"])
    return args


def prepare(root, atlas, variants, projects):
    for name,revision in variants.items():
        app=root/name
        app.mkdir()
        # BASE!PATCH permits recreating a trial commit after its temporary worktree expires.
        base, sep, patch = revision.partition("!")
        data=subprocess.check_output(["git","-C",atlas,"archive",base])
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            archive.extractall(app,filter="data")
        if sep:
            change=subprocess.check_output(["git","-C",atlas,"diff",patch+"^",patch])
            run(["git","apply","--check","-"],cwd=app,input=change)
            run(["git","apply","-"],cwd=app,input=change)
        env=dict(os.environ,PYTHONHASHSEED="0",LC_ALL="C")
        env.pop("QATLAS_PARSER_DIR",None)
        parser=root/(name+"-parser")
        run([app/"qatlas","prepare-parser","--out",parser],env=env,stdout=subprocess.DEVNULL)
        env["QATLAS_PARSER_DIR"]=str(parser)
        for workload,repo in projects.items():
            refs=PLAN["inputs"][workload]
            actual=[subprocess.check_output(["git","-C",repo,"rev-parse",refs[k]+"^{commit}"],text=True).strip() for k in ("base","head")]
            assert actual==[refs["base"],refs["head"]]
            cache=root/f"{name}-{workload}.sqlite"
            cold=root/f"first-{name}-{workload}"
            cold.mkdir()
            result=measured([app/"qatlas",*args_for("bundle",repo,refs,cache,cold)],env,cold/"log")
            (cold/"cold.json").write_text(json.dumps(dict(result=result,files=tree(cold/"bundle"),cache=cache_info(cache)),sort_keys=True))


def series(root, projects, variants, names, repeats):
    results=[]
    known={}
    before=utc()
    load=os.getloadavg()
    for pair in range(1,repeats+1):
        order=names if pair%2 else names[::-1]
        for workload in (list(projects) if pair%2 else list(projects)[::-1]):
            for task in (("review","bundle") if pair%2 else ("bundle","review")):
                for name in order:
                    app=root/name
                    env=dict(os.environ,PYTHONHASHSEED="0",LC_ALL="C",QATLAS_PARSER_DIR=str(root/(name+"-parser")))
                    cache_src=root/f"{name}-{workload}.sqlite"
                    folder=root/"active"
                    folder.mkdir()
                    cache=folder/"cache.sqlite"
                    shutil.copyfile(cache_src,cache)
                    cli=args_for(task,projects[workload],PLAN["inputs"][workload],cache,folder)
                    log=folder/("review.json" if task=="review" else "stdout")
                    row=measured([app/"qatlas",*cli],env,log)
                    if digest(cache_src)!=digest(cache):
                        raise ValueError("Warm CLI modified the prepopulated cache.")
                    files=tree(folder/"bundle") if task=="bundle" else {p:digest(folder/p) for p in ("review.json","review.html")}
                    key=name+"-"+workload+"-"+task
                    if key in known and known[key]!=files:
                        raise AssertionError("Outputs drifted between repetitions for "+key)
                    known[key]=files
                    results.append(dict(pair=pair,implementation=name,task=task,workload=workload,**row))
                    shutil.rmtree(folder)
    caches={f"{n}-{w}":cache_info(root/f"{n}-{w}.sqlite") for n in names for w in projects}
    return dict(start=before,end=utc(),load_start=load,load_end=os.getloadavg(),python=platform.python_version(),
                host=dict(kernel=platform.release(),architecture=platform.machine(),affinity=sorted(os.sched_getaffinity(0)),
                          governor=(Path("/sys/devices/system/cpu")/f"cpu{min(os.sched_getaffinity(0))}/cpufreq/scaling_governor").read_text().strip()),
                git=subprocess.check_output(["git","--version"],text=True).strip(),sqlite=sqlite3.sqlite_version,
                interfaces=[n for _,n in socket.if_nameindex()],protocol_sha256=digest(HERE/"protocol.json")["sha256"],
                implementations={n:variants[n] for n in names},inputs=PLAN["inputs"],samples=results,outputs=known,caches=caches,
                parsers={n:digest(root/(n+"-parser")/"manifest.json") for n in names})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--atlas",type=Path,required=True)
    parser.add_argument("--torq",type=Path,required=True)
    parser.add_argument("--large",type=Path,required=True)
    parser.add_argument("--arm",nargs=2,action="append",metavar=("NAME","COMMIT"),required=True)
    parser.add_argument("--repeats",type=int,default=6)
    parser.add_argument("--prepared",action="store_true")
    args=parser.parse_args()
    if [n for _,n in socket.if_nameindex()]!=["lo"] or len(os.sched_getaffinity(0))!=1:
        parser.error("Run the paired study with private network namespace and one fixed Linux CPU.")
    variants=dict(args.arm)
    if len(variants)!=2 or args.repeats<1:
        parser.error("Supply two distinct arms and at least one repetition.")
    root=args.root.resolve()
    projects=dict(torq=args.torq.resolve(),large=args.large.resolve())
    if not args.prepared:
        root.mkdir()
        prepare(root,args.atlas.resolve(),variants,projects)
    data=series(root,projects,variants,list(variants),args.repeats)
    (root/"pairs.json").write_text(json.dumps(data,sort_keys=True,indent=2)+"\n")
    print(root/"pairs.json")


if __name__=="__main__":
    main()
