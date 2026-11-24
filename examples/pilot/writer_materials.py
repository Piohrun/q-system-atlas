"""Build and verify two counterbalanced changed-writer review packets from local Git and native resQ observations."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from grading import encode, file_receipt

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git
from atlas.evidence import load_evidence

HERE = Path(__file__).resolve().parent / "writers"
PLAN = json.loads((HERE / "protocol.json").read_bytes())
PIN = "a3a84159bff04d218b53fcec11b932de42072728"
READ_ME = """Use changes.diff, the original files under base/ and head/, and the two sets of resQ and state evidence under evidence/.
Each test-results.json includes the original run ID, file, assertion count, verdicts and diagnostic messages.
coverage.json contains the matching per-test measurement contexts. Each state.json records actual table values
observed by the synthetic tests. Deployment is outside the workload. To inspect Git history, clone project.bundle locally.
"""


def files(case, side):
    result = {}
    if case == "pricing":
        pricing = ROOT / "examples/pricing"
        result.update({f.relative_to(pricing / "common").as_posix():f.read_bytes() for f in (pricing / "common").rglob("*") if f.is_file()})
        result["src/pricing.q"] = (pricing / side / "pricing.q").read_bytes()
    elif case == "stock":
        result["src/receipt.q"] = (HERE / case / side / "receipt.q").read_bytes()
    else:
        raise ValueError("Unknown writer case")
    common = HERE / case / "common"
    result.update({f.relative_to(common).as_posix():f.read_bytes() for f in common.rglob("*") if f.is_file()})
    return result


def fixture(repo, case):
    git = fixture_git(repo)
    refs = {}
    for side in ("base","head"):
        for name, raw in files(case,side).items():
            path = repo / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(raw)
        git("add", ".")
        git("commit", "-qm", side)
        refs[side] = git("rev-parse", "HEAD")
    return refs


def checked(case, side, directory, revision):
    spec = PLAN["cases"][case]
    src = files(case,side)[spec["source"]]
    receipts = json.loads((directory/"receipts.json").read_bytes())
    if (receipts.get("framework_commit") != PIN or receipts.get("source_commit") != revision or
            receipts.get("portable_artifacts") != {n:file_receipt(directory/n) for n in ("state.json","coverage.json","test-results.json")}):
        raise ValueError(f"{case}/{side}: portable exhibit differs from its recorded receipt")
    state = json.loads((directory/"state.json").read_bytes())
    expected = dict(function=spec["writer"], path=spec["source"], scenario=spec["scenario"],
                    source_sha256=sha256(src).hexdigest(), values=spec["values"][side])
    if state != dict(schema_version=1, observations=[expected]):
        raise ValueError(f"{case}/{side}: recorded business state differs from the registered source or values")
    run = load_evidence(directory/"test-results.json", directory/"coverage.json", revision)
    report = json.loads((directory/"test-results.json").read_bytes())
    if report["run"]["id"] != receipts.get("run_id"):
        raise ValueError("The retained test report differs from the receipted execution")
    if report["run"]["vcs"].get("dirty") is not False or report["run"]["vcs"]["sha"] != revision:
        raise ValueError("Writer suite was recorded at a different or dirty Git tree")
    if len(run["tests"]) != 2 or any(t["status"] != "pass" for t in run["tests"]):
        raise ValueError("Expected two passing tests, including the independent check")
    coverage = json.loads((directory/"coverage.json").read_bytes())
    ids = {t["testId"] for t in report["tests"] if t["file"] == spec["test"]}
    hits = {c["testId"] for c in coverage["contextMeasurement"]["contexts"] for m in c["metrics"]
            if m["kind"] == "function" and m["function"] == spec["writer"] and m["file"] == spec["source"] and m["hits"] > 0}
    if len(ids) != 1 or hits != ids or coverage["contextMeasurement"]["summary"]["truncated"]:
        raise ValueError("Function hit does not uniquely identify the registered test")
    return run


def public_extract(report, coverage):
    # Preserve the native run IDs, commits, outcomes, warnings and attribution. The portable exhibits omit machine details.
    result = {k:report[k] for k in ("schemaVersion","framework","frameworkVersion","profile","completeness","summary")}
    result["run"] = {k:report["run"][k] for k in ("id","vcs","completion","qVersion","qRelease")}
    result["tests"] = [{k:r[k] for k in ("testId","caseId","file","suite","description","status","assertsRun")} for r in report["tests"]]
    result["diagnostics"] = [{k:r[k] for k in ("type","phase","severity","message")} for r in report["diagnostics"]]
    cov = {k:coverage[k] for k in ("schemaVersion","kind","framework","frameworkVersion","runId","summary","contextMeasurement")}
    return result,cov


def capture(checkout, out, *, keep_originals=False):
    checkout = checkout.resolve()
    if subprocess.check_output(["git","-C",checkout,"rev-parse","HEAD"],text=True).strip() != PIN:
        raise ValueError("Use the pinned public resQ checkout from the writer study documentation.")
    out = out.resolve()
    if out.exists():
        raise ValueError("Use a fresh output directory.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp)
        evidence = root / "evidence"
        for case,spec in PLAN["cases"].items():
            repo = root / case
            refs = fixture(repo, case)
            for side, revision in refs.items():
                tree = root / f"{case}-{side}"
                subprocess.run(["git","clone","--quiet","--no-local",repo,tree],check=True)
                subprocess.run(["git","-C",tree,"checkout","-q","--detach",revision],check=True)
                artifacts = root / f"raw-{case}-{side}"
                proc = subprocess.run([checkout/"bin/resq","cover","tests","--source","src","-cov-statements",
                                       "-cov-contexts","-json","-outDir",artifacts],
                                      cwd=tree, capture_output=True,text=True,timeout=35)
                if proc.returncode:
                    raise ValueError(f"{case} {side} native test failed ({proc.returncode}): {proc.stdout} {proc.stderr}")
                original = {n:json.loads((artifacts/n).read_bytes()) for n in ("test-results.json","coverage.json")}
                report, coverage = public_extract(original["test-results.json"], original["coverage.json"])
                state = json.loads((tree/"state.json").read_bytes())
                dest = evidence/case/side
                dest.mkdir(parents=True)
                (dest/"test-results.json").write_bytes(encode(report))
                (dest/"coverage.json").write_bytes(encode(coverage))
                observed = dict(function=spec["writer"],path=spec["source"],scenario=spec["scenario"],
                                source_sha256=sha256((tree/spec["source"]).read_bytes()).hexdigest(),values=state)
                (dest/"state.json").write_bytes(encode(dict(schema_version=1,observations=[observed])))
                receipts = dict(framework_commit=PIN, source_commit=revision, run_id=report["run"]["id"],
                                original_artifacts={n:file_receipt(artifacts/n) for n in original},
                                original_state=file_receipt(tree/"state.json"),
                                portable_artifacts={n:file_receipt(dest/n) for n in ("state.json","coverage.json","test-results.json")})
                (dest/"receipts.json").write_bytes(encode(receipts))
                checked(case,side,dest,revision)
                if keep_originals:
                    originals = evidence/"originals"/case/side
                    originals.mkdir(parents=True)
                    for name in original:
                        shutil.copyfile(artifacts/name, originals/name)
                    shutil.copyfile(tree/"state.json", originals/"state.json")
        evidence.rename(out)


def materials(case, work):
    repo = work/"repo"
    refs = fixture(repo,case)
    raw = {"MATERIALS.md":READ_ME.encode(), "revisions.json":encode(refs)}
    raw["changes.diff"] = subprocess.check_output(["git","-C",repo,"diff","--no-ext-diff","--no-textconv",refs["base"],refs["head"]])
    bundle = work/"project.bundle"
    subprocess.run(["git","-C",repo,"bundle","create",bundle,"--all"],check=True)
    raw["project.bundle"] = bundle.read_bytes()
    review = work/"atlas"
    command = [ROOT/"qatlas","bundle","--repo",repo,"--base",refs["base"],"--head",refs["head"],"--out",review]
    for side, revision in refs.items():
        src = HERE/"recorded"/case/side
        checked(case,side,src,revision)
        raw.update({side+"/"+p:data for p,data in files(case,side).items()})
        for name in ("test-results.json","coverage.json","state.json","receipts.json"):
            raw[f"evidence/{side}/{name}"] = (src/name).read_bytes()
        for kind, name in (("report","test-results.json"),("coverage","coverage.json"),("state","state.json")):
            command.extend([f"--{side}-{kind}",src/name])
    subprocess.run(command,check=True,stdout=subprocess.DEVNULL)
    return raw, {f"atlas/{p.relative_to(review).as_posix()}":p.read_bytes() for p in review.rglob("*") if p.is_file()}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--public-resq", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--keep-originals",action="store_true",help="Also retain the original native files, including local runner metadata.")
    args=parser.parse_args()
    capture(args.public_resq,args.out,keep_originals=args.keep_originals)
