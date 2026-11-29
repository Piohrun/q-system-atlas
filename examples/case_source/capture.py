"""Create the frozen two-revision case-source fixture and collect public resQ v2 JSON."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git
from atlas.evidence import artifact_receipt


def public_extract(report,cov):
    result={k:report[k] for k in ("schemaVersion","framework","frameworkVersion","profile","completeness","summary")}
    result["run"]={k:report["run"][k] for k in ("id","vcs","completion","qVersion","qRelease")}
    result["tests"]=[{k:t[k] for k in ("testId","caseId","file","suite","description","status","assertsRun","line","kind")}
                     for t in report["tests"]]
    result["diagnostics"]=[{k:t[k] for k in ("type","phase","severity","message")} for t in report["diagnostics"]]
    coverage={k:cov[k] for k in ("schemaVersion","kind","framework","frameworkVersion","runId","summary","contextMeasurement")}
    return result,coverage


PINS = {"2.3.0": "a3a84159bff04d218b53fcec11b932de42072728",
        "2.4.1": "db6bdf7e6a73554e07a5dd387003438c814f67e2"}
PIN = PINS["2.3.0"]


def fixture(repo):
    git = fixture_git(repo)
    (repo/"src").mkdir()
    (repo/"tests").mkdir()
    refs = {}
    source = (HERE/"test_controls.q").read_bytes()
    for side,body,preamble in (("base","x+0",b""),("head","0+x",b"/ Risk review fixture\n")):
        (repo/"src/pricing.q").write_text(".desk.net:{[x]"+body+"}\n")
        (repo/"tests/test_controls.q").write_bytes(preamble+source)
        git("add",".")
        git("commit","-qm","Case-source fixture "+side)
        refs[side]=git("rev-parse","HEAD")
    return refs


def capture(root, checkout, *, no_lines=False, release="2.3.0"):
    if root.exists():
        raise ValueError("Use a new output directory.")
    if subprocess.check_output(["git","-C",checkout,"rev-parse","HEAD"],text=True).strip()!=PINS[release]:
        raise ValueError(f"Use the staged public resQ {release} release pinned in capture.py.")
    root.mkdir(parents=True)
    project=root/"project"
    refs=fixture(project)
    receipt={}
    for side,revision in refs.items():
        tree=root/("tree-"+side)
        subprocess.run(["git","clone","-q","--no-local",project,tree],check=True)
        subprocess.run(["git","-C",tree,"checkout","-q","--detach",revision],check=True)
        raw=root/("raw-"+side)
        options = ["-no-line-annotations"] if no_lines else []
        with (root/(side+".log")).open("wb") as log:
            subprocess.run([checkout/"bin/resq","cover","tests","--source","src","-cov-contexts","-json",*options,"-outDir",raw],
                           cwd=tree,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=60)
        report=json.loads((raw/"test-results.json").read_bytes())
        cov=json.loads((raw/"coverage.json").read_bytes())
        cleaned,coverage=public_extract(report,cov)
        dest=root/side
        dest.mkdir()
        summary=[]
        for row in report["tests"]:
            summary.append({k:row[k] for k in ("suite","description","line","kind","caseId","status","assertsRun")}
                           | {"runtime_case_count":len(row["parameterCases"])})
        side_receipt={}
        for filename,value in (("test-results.json",cleaned),("coverage.json",coverage)):
            (dest/filename).write_text(json.dumps(value,sort_keys=True,indent=2)+"\n")
            side_receipt[filename]={"raw":artifact_receipt((raw/filename).read_bytes()),
                                    "portable":artifact_receipt((dest/filename).read_bytes())}
        receipt[side]=dict(commit=revision, artifacts=side_receipt, cases=summary)
    (root/"receipt.json").write_text(json.dumps(receipt,sort_keys=True,indent=2)+"\n")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--work",type=Path,required=True)
    p.add_argument("--public-resq",type=Path,required=True)
    p.add_argument("--no-lines",action="store_true",help="Use the public release’s no-line-annotations mode.")
    p.add_argument("--release",choices=sorted(PINS),default="2.3.0",help="Pinned public resQ release of the staged checkout.")
    args=p.parse_args()
    capture(args.work.resolve(),args.public_resq.resolve(),no_lines=args.no_lines,release=args.release)
