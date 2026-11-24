"""Rescore the frozen dotted qSQL questions using source-level Atlas output."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0,str(ROOT))
from atlas.demo import fixture_git

EXPECTED = "6eeb84da234d60b688944588b9c0c73331a4b77ef32dcfae12658a6bfe1bfe92"


def verdict(q, ops, facts, timing_gap):
    cols = [col for op in ops for col in op["columns"]]
    refs = [(col["role"],ref) for col in cols for ref in col.get("qsql_references", ())]
    fields = {name for col in cols for name in col["inputs"]}
    notes = [note for op in ops for note in op["unknown"]]
    probe, targets = q["probe"], q["targets"]
    if probe == "literal":
        field,literal,table = targets
        ok = table+"."+field in fields and table+"."+literal not in fields and not refs
    elif probe in {"namespace-value","namespace-call"}:
        symbol,field,table = targets
        if table+"."+symbol in fields:
            return "wrong"
        if probe == "namespace-value":
            ok = any(ref["kind"]=="namespace-value" and ref["name"]==symbol for _,ref in refs) and table+"."+field in fields
        else:
            ok = (any(ref["kind"]=="namespace-application" and ref["name"]==symbol and field in ref.get("argument_fields",[])
                      for _,ref in refs) or (("application-candidate",symbol) in facts and ("read-column-name",table+"."+field) in facts))
    else:
        ok = True
        for role, dotted, table, base in targets:
            if table+"."+dotted in fields or ("read-column-name", table+"."+dotted) in facts:
                return "wrong"
            match = next((ref for r,ref in refs if r==role and ref["kind"]=="dotted-selector" and
                          ref["base"]==base and ref["name"]==dotted and ref["operand"]==table and
                          ref["suffix"]==dotted.split(".")[1:]),None)
            if not match:
                ok=False
            if probe=="scope-fallback" and (not match or not match.get("same_named_local") or table+"."+base in fields):
                ok=False
        if q["path"]=="taq/adj.q" and not any(op.get("phase")=="timed-expression" and
                                               op["destination"]["kind"]=="timed-expression" for op in ops):
            ok=False
    return "correct" if ok else "explicitly_unresolved" if notes or timing_gap else "missed"


def survey(atlas, repo, rev, name, cases, cache):
    def view(command, args=()):
        return json.loads(subprocess.check_output([atlas,"--cache",cache,command,"--repo",repo,"--ref",rev,*args]))
    lineage = view("lineage",["--format","json"])
    project = view("explore")
    rows = []
    for case in cases:
        path,owner,line = case["path"],case["owner"],case["line"]
        ops=[op for op in lineage["operations"] if op["path"]==path and op["function"]==owner and op["line"]==line]
        found=next((f for f in project["functions"] if f["name"]==owner and f["path"]==path),{})
        facts={(f["kind"],f["target"]) for f in found.get("facts",[]) if f["line"]==line}
        script = next((s for s in project["scripts"] if s["path"]==path), {})
        timing_gap=any(f["kind"]=="unresolved-timed-expression" and f["line"]==line for f in script.get("startup_facts",[]))
        status=verdict(case,ops,facts,timing_gap)
        rows.append(dict(id=case["id"],status=status))
    return dict(corpus=name,revision=lineage["revision"],analyzer=lineage["analyzer"],rows=rows)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--atlas",type=Path,default=ROOT/"qatlas")
    cli.add_argument("--kx-samples",required=True,type=Path)
    cli.add_argument("--native-q",type=Path)
    cli.add_argument("--require-correct",action="store_true")
    args=cli.parse_args()
    frozen=(HERE/"expected.json").read_bytes()
    if sha256(frozen).hexdigest()!=EXPECTED:
        raise ValueError("Frozen dotted-column questions have changed")
    rules=json.loads(frozen)
    source=(HERE/"queries.q").read_bytes()
    if (sha256(source).hexdigest()!=rules["synthetic_sha256"] or
        sha256((HERE/"native.q").read_bytes()).hexdigest()!=rules["native_harness_sha256"]):
        raise ValueError("Synthetic source changed")
    native, edges = None, None
    if args.native_q:
        native=subprocess.check_output([args.native_q.resolve(),"native.q","-q"],cwd=HERE,input=b"").decode().splitlines()
        if native[1:]!=rules["native_output"][1:]:
            raise ValueError("Native dotted qSQL results changed: "+str(native))
        lines = subprocess.check_output([args.native_q.resolve(),"native_edges.q","-q"],cwd=HERE,input=b"").decode().splitlines()
        edges = [line for line in lines if line.startswith("ATLAS-DOTTED ")]
        if len(edges) != 9 or not any(line.startswith("ATLAS-DOTTED-VERSION ") for line in lines):
            raise ValueError("Additional synthetic controls failed: " + str(lines))
    for path,anchor in rules["public_sources"].items():
        raw=subprocess.check_output(["git","-C",args.kx_samples,"show",rules["public_revision"]+":"+path])
        if sha256(raw).hexdigest()!=anchor["sha256"]:
            raise ValueError("Public source changed: " + path)
    with TemporaryDirectory(prefix="atlas-dotted-") as tmp:
        repo = Path(tmp, "synthetic")
        git = fixture_git(repo)
        (repo/"queries.q").write_bytes(source)
        git("add", ".")
        git("commit", "-qm", "Frozen dotted qSQL input")
        data=[("synthetic",repo,"HEAD"),("kx",args.kx_samples,rules["public_revision"])]
        runs=[survey(args.atlas.resolve(),path,rev,name,[c for c in rules["questions"] if c["corpus"]==name],
                     Path(tmp,"cache.sqlite")) for name,path,rev in data]
    counts=Counter(c["status"] for run in runs for c in run["rows"])
    print(json.dumps(dict(expectations_sha256=EXPECTED,runs=runs,totals=counts,native_output=native,native_edge_controls=edges),sort_keys=True,indent=2))
    return int(args.require_correct and counts["correct"]!=len(rules["questions"]))


if __name__=="__main__":
    raise SystemExit(main())
