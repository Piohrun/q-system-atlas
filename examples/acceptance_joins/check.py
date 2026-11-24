"""Score the frozen q join and predicate questions via the public Atlas CLI."""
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

EXPECTED_DIGEST = "86bb19f82052afdecb1e0d3c0e4379dba2c8e4b410bb8d5b67c92a604cfce8d7"


def digest(raw):
    return sha256(raw).hexdigest()


def grade(q, facts, ops):
    probe, answer = q["probe"], q["answer"]
    join = next((op for op in ops if op["operation"] in {"aj","aj0","ej","lj","ljf"}), {})
    sel = next((op for op in ops if op["operation"]=="select"), {})
    inputs = join.get("inputs", [])
    names = [i["name"] for i in inputs]
    named_write = join.get("destination", {}).get("kind") in {"named-table","named-binding"}
    keys = [c for c in join.get("columns",[]) if c["role"]=="join-key"]
    unknown = " ".join(join.get("unknown",[]) + sel.get("unknown",[]))
    notes = [dict(kind=f["kind"], target=f["target"]) for f in facts]
    passed = False
    if probe == "operands":
        passed = names==answer[1:] and not named_write
    elif probe == "named-write":
        passed = join.get("effect")=="version-dependent-write" and join["destination"]["name"]==answer[1]
    elif probe in {"symbol-or-value","dynamic-keys"}:
        expected = answer[-2:]
        passed = (names==expected and inputs[0]["kind"]=="argument-or-local" and not named_write
                  and "runtime type" in unknown and (probe=="symbol-or-value" or "computed" in unknown))
    elif probe in {"joined-column","unique-column"}:
        field = "px" if probe=="joined-column" else "lots"
        roles = ["value","filter"] if field=="px" else ["value"]
        cols = [c for c in sel.get("columns",[]) if c["role"] in roles]
        orig = [[o for f in c.get("join_field_candidates",[]) if f["field"]==field for o in f["origins"]] for c in cols]
        if field=="px":
            passed = len(cols)==2 and all({(o["table"],o["when"]) for o in entries} ==
                       {(".j.left","no matching right row"),(".j.keyed","matching right row")} for entries in orig)
        else:
            passed = bool(cols) and cols[0]["output"]=="cost" and [o["table"] for o in orig[0]]==[".j.left"]
    elif probe == "literal-keys":
        expected_keys = answer[1:-2]
        passed = names==answer[-2:] and [k["expression"].lstrip("`") for k in keys]==expected_keys and not named_write
        if q["corpus"]=="torq":
            passed = passed and [k.get("comparison") for k in keys]==["equality","as-of"]
    elif probe == "invalid-symbol":
        if (join.get("effect")=="read" and keys) or named_write:
            return "wrong", "A literal symbol rejected by native ej was given successful-looking field or write lineage."
        passed = join.get("effect")=="invalid-join-input" and not keys and join["destination"]["kind"]=="invalid-result"
    elif probe in {"boundary-time","matched-time"}:
        text = keys[-1].get("result_time","") if keys else ""
        passed = ((text=="boundary time from the left") if probe=="boundary-time" else
                  "matched time from the right" in text and "left time without a match" in text)
    elif probe == "projection":
        passed = not join and {"kind":"projection-candidate","target":"aj"} in notes and {"kind":"binding-reference","target":".j.asof"} in notes
    elif probe == "filter-local":
        col = next((c for c in sel.get("columns",[]) if c["role"]=="filter"), {})
        passed = (sel.get("inputs",[])==[dict(kind="binding",name=".j.left")] and
                  answer[1] + " may resolve to an input column or the local binding" in unknown and
                  (answer[0]==answer[1] or ".j.left.px" in col.get("inputs",[])))
    elif probe == "null-fill":
        fields = join.get("declared_join_fields",{}).get("fields",[])
        origins = [o for f in fields if f["field"]=="px" for o in f["origins"]]
        passed = {(o["table"],o["when"]) for o in origins}=={(".j.keyed","matching non-null right value"),
                                                              (".j.left","no match or null right value")}
    elif probe == "nested-operands":
        filters = [f for c in sel.get("columns",[]) if c["role"]=="filter" for f in c["inputs"]]
        passed = (len(inputs)==2 and ".gw.servers" in names[0] and ".servers.SERVERS" in names[1] and "xcol" in names[1]
                  and "xkey" in names[1] and filters==[".gw.servers.active"])
    elif probe == "renamed-locals":
        sources = [s.get("reshape",{}).get("input",{}) for s in inputs]
        passed = (keys and keys[0]["expression"]=="`a" and [s.get("name") for s in sources]==["x","y"]
                  and all(s.get("kind")=="argument-or-local" for s in sources))
    else:
        raise ValueError(probe)
    if named_write and probe!="named-write":
        return "wrong","Unexpected named destination."
    if passed:
        return "correct",None
    return ("explicitly_unresolved",unknown) if unknown else ("missed","No matching source answer.")


def survey(atlas,repo,revision,questions):
    data = json.loads(subprocess.check_output([atlas,"explore","--repo",repo,"--ref",revision]))
    records = []
    for q in questions:
        fn = next((f for f in data["functions"] if f["path"]==q["path"] and f["line"]<=q["line"]<=f["end_line"]), None)
        facts = [f for f in fn["facts"] if f["line"]==q["line"]] if fn else []
        ops = [o for o in fn["lineage"] if o["line"]==q["line"]] if fn else []
        status,why = grade(q,facts,ops)
        records.append(dict(id=q["id"],status=status,reason=why))
    return dict(corpus=questions[0]["corpus"],revision=data["revision"],analyzer=data["analyzer"],rows=records)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", type=Path, default=ROOT/"qatlas")
    parser.add_argument("--torq", type=Path, required=True)
    parser.add_argument("--kx-samples", type=Path, required=True)
    parser.add_argument("--native-q", type=Path, help="Optional licensed q executable for the synthetic fixtures")
    parser.add_argument("--require-correct", action="store_true")
    args = parser.parse_args()
    exp = (HERE/"expected.json").read_bytes()
    if digest(exp)!=EXPECTED_DIGEST:
        raise ValueError("Join expectations differ from the frozen batch")
    doc = json.loads(exp); src=(HERE/"queries.q").read_bytes()
    if digest(src)!=doc["synthetic_sha256"] or digest((HERE/"native.q").read_bytes())!=doc["native_harness_sha256"]:
        raise ValueError("Synthetic source changed")
    native = None
    edge_checks = []
    if args.native_q:
        native = subprocess.check_output([args.native_q.resolve(),"native.q","-q"],cwd=HERE,input=b"").decode().splitlines()
        if native[1:]!=doc["native_output"][1:]:
            raise ValueError("Native q outcomes differ from the frozen assertions: " + str(native))
        edges = subprocess.check_output([args.native_q.resolve(),"native_edges.q","-q"],cwd=HERE,input=b"").decode().splitlines()
        edge_checks = [line.removeprefix("ATLAS-JOIN ") for line in edges if line.startswith("ATLAS-JOIN ")]
        if len(edge_checks)!=10 or not any(line.startswith("ATLAS-JOIN-VERSION ") for line in edges):
            raise ValueError("The follow-up native controls did not finish")
    with TemporaryDirectory(prefix="atlas-join-") as tmp:
        repo=Path(tmp,"synthetic"); git=fixture_git(repo)
        (repo/"queries.q").write_bytes(src); git("add","."); git("commit","-qm","Immutable synthetic join probes")
        datasets=[("synthetic",repo,"HEAD")]
        for name,path in [("torq",args.torq),("kx",args.kx_samples)]:
            anchor=doc["public"][name]; blob=subprocess.check_output(["git","-C",path,"show",anchor["revision"]+":"+anchor["path"]])
            if digest(blob)!=anchor["sha256"]:
                raise ValueError("Public object differs from frozen anchor")
            datasets.append((name,path,anchor["revision"]))
        runs=[survey(args.atlas.resolve(),path,rev,[q for q in doc["questions"] if q["corpus"]==name]) for name,path,rev in datasets]
    totals=Counter(row["status"] for run in runs for row in run["rows"])
    print(json.dumps(dict(expectations_sha256=EXPECTED_DIGEST, native_output=native, native_edge_checks=edge_checks, runs=runs, totals=totals),sort_keys=True,indent=2))
    return int(args.require_correct and totals["correct"]!=len(doc["questions"]))


if __name__=="__main__":
    raise SystemExit(main())
