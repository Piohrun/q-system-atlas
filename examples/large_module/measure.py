"""Build and verify a review of two revisions of one large, generated q module."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import socket
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.cli import canonical
from atlas.repository import git, resolve
from examples.bench_review import checked, file_record, measure

HERE = Path(__file__).resolve().parent


def accepted(repo, plan, atlas, scratch):
    cache = scratch / "cache"
    reference = None
    samples = []
    citations = []
    for phase in ("cold","warm"):
        out = scratch/phase
        stats = measure([sys.executable,atlas/"qatlas","bundle","--base",plan["base"],"--head",plan["head"],
                         "--repo",repo,"--cache",cache,"--out",out], scratch/"stdout")
        files = {p.relative_to(out).as_posix():file_record(p) for p in sorted(out.rglob("*")) if p.is_file()}
        checked(reference is None or reference == files, "Bundle changed using the populated parse cache")
        reference = files
        review = json.loads((out/"data/review.json").read_bytes())
        system = json.loads((out/"data/system.json").read_bytes())
        checked(len(system["functions"]) == plan["functions"] and not system["diagnostics"], "Unexpected source coverage")
        checked(sorted(c["name"] for c in review["changes"]) == plan["changed_functions"], "Changed functions differ")
        old, new = (git(repo,"show",plan[side]+":policy.q").decode().splitlines() for side in ("base","head"))
        actual = [line for line, pair in enumerate(zip(old,new),1) if pair[0] != pair[1]]
        checked(actual == plan["edits_at_lines"] and len(old)==len(new)==plan["lines"], "Wrong frozen source range")
        citations = []
        for change, line in zip(sorted(review["changes"],key=lambda c:c["name"]), actual):
            for side, text in (("base",old),("head",new)):
                d=change[side]
                checked(d["path"]=="policy.q" and d["line"] <= line <= d["end_line"], "Wrong changed definition")
                citations.append(dict(side=side, line=line, function=change["name"], text=text[line-1],
                                      blob=git(repo,"rev-parse",plan[side]+":policy.q").decode().strip()))
        samples.append(dict(cache=phase, **stats))
    return samples, reference, citations


def run(args):
    plan = json.loads((HERE/"protocol.json").read_bytes())
    repo, atlas = args.repo.resolve(), args.atlas.resolve()
    checked(not git(atlas,"status","--porcelain").strip(), "Use a clean Atlas checkout")
    checked(socket.if_nameindex() and [n for _,n in socket.if_nameindex()] == ["lo"], "Use an isolated network namespace")
    checked(Path(os.environ["QATLAS_PARSER_DIR"]).is_absolute(),"Provide a prepared parser")
    checked(len(git(repo,"show",plan["head"]+":policy.q"))==plan["head_bytes"],"Unexpected fixture")
    log, files = [], None
    for repetition in range(1,1+plan["minimum_pairs"]):
        with TemporaryDirectory() as temp:
            rows, outputs, citations = accepted(repo,plan,atlas,Path(temp))
        checked(files is None or files==outputs, "Bundle differs between repetitions")
        files=outputs
        log.extend(dict(r,repetition=repetition) for r in rows)
    times={k:median(r["seconds"] for r in log if r["cache"]==k) for k in ("cold","warm")}
    peak=max(s["peak_rss_kib"] for s in log)
    passed=peak<=1024*plan["peak_rss_mib"] and all(t<=plan[k+"_bundle_median_seconds"] for k,t in times.items())
    return dict(atlas=resolve(atlas,"HEAD"), protocol=file_record(HERE/"protocol.json"), peak_rss_kib=peak,
                median_seconds=times, samples=log, citations=citations, files=files, passed=passed,
                machine=platform.machine(), python=platform.python_version())


def native(repo, exe):
    plan=json.loads((HERE/"protocol.json").read_bytes())
    runs={}
    for side in ("base","head"):
        raw=git(repo,"show",plan[side]+":policy.q")
        with TemporaryDirectory() as temp:
            stage=Path(temp)
            (stage/"policy.q").write_bytes(raw)
            (stage/"verify.q").write_bytes((HERE/"verify.q").read_bytes())
            cmd=b'-1 "ATLAS_NATIVE ",string[.z.K]," ",string[.z.k]," ",string .z.o;\n\\l verify.q\n'
            out=subprocess.run([exe,"policy.q","-q"],cwd=stage,input=cmd,capture_output=True,timeout=30)
        lines=out.stdout.decode().splitlines()
        checked(out.returncode==0 and not out.stderr.strip() and len(lines)==2 and lines[0].startswith("ATLAS_NATIVE ") and
                lines[1].startswith("ATLAS_LARGE_MODULE "), "Native workload did not finish both checks")
        values=json.loads(lines[1].split(" ",1)[1])
        checked(values==plan[side+"_results"], "Native workload produced a different value")
        runs[side]=dict(revision=plan[side],runtime=lines[0].split(" ",1)[1],results=values,sha256=sha256(raw).hexdigest())
    return runs


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo",type=Path,required=True)
    cli.add_argument("--atlas",type=Path,default=ROOT)
    cli.add_argument("--native-q",help="Check just the synthetic results using an installed licensed q binary.")
    args=cli.parse_args()
    data=native(args.repo,args.native_q) if args.native_q else run(args)
    print(canonical(data),end="")
    sys.exit(not data.get("passed",True))
