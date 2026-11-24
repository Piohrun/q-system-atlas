"""Verify the actual native segments through ordinary import-trace and trace commands, including tamper controls."""
from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
import subprocess

from fixture import HERE, fixture
from publisher import encoded, receipt


def command(args):
    return subprocess.run(args,capture_output=True,text=True,timeout=35)


def canonical(path):
    return json.loads(path.read_bytes())


def verify(atlas,dest,recorded):
    dest.mkdir()
    repo=dest/"repo"
    revision=fixture(repo)
    native=canonical(recorded/"native.json")
    assert revision==native["revision"]
    runs={}
    for name in ("complete","crashed"):
        manifest=recorded/name/"manifest.json"
        normalized=dest/(name+".json")
        p=command([atlas,"import-trace",manifest,"--repo",repo,"--ref",revision,"--output",normalized])
        p.check_returncode()
        d=canonical(normalized)
        expected=receipt(manifest.read_bytes())
        assert d["probe_manifest"]==expected
        ctrls=native[name]["raw"]["streams"]
        for s in d["processes"]:
            pid=s["id"]
            exp=ctrls[pid]
            for out,original in zip(s["segments"],exp["segments"]):
                assert out["artifact"]=={k:original["raw"][k] for k in ("bytes","sha256")}
                assert all(out[k]==original[k] for k in ("segment","first_seq","last_seq","dropped"))
                assert out["complete"]==(original["record"]=="finish-v2")
            assert len(s["segments"])==len(exp["segments"])
            assert s["dropped"]==sum(p["dropped"] for p in exp["segments"])
            assert [e["seq"] for e in d["events"] if e["process"]==pid]==[e["seq"] for e in exp["events"]]
        cli=command([atlas,"trace",normalized,"--repo",repo,"--ref",revision,"--format","json"])
        cli.check_returncode()
        model=json.loads(cli.stdout)
        spans=[{k:s[k] for k in ("process","id","enter_seq","end_seq","outcome")} for s in model["spans"]]
        runs[name]=dict(processes=[{k:s[k] for k in ("id","complete","last_seq","dropped")} for s in model["processes"]],
                        manifest=expected,normalized=receipt(normalized.read_bytes()),spans=spans,limitations=model["limitations"])
    assert [(s["process"],s["enter_seq"],s["end_seq"]) for s in runs["complete"]["spans"]]==[("book@1",1,3)]
    assert [(s["process"],s["enter_seq"],s["end_seq"]) for s in runs["crashed"]["spans"]]==[("book@1",1,None),("book@2",1,3)]
    warning,=[s for s in runs["crashed"]["limitations"] if "later attempts and losses are unknown" in s.lower()]
    assert ("checkpoint 1 " in warning or "checkpoint #1 " in warning) and "last attempted sequence 2" in warning,warning
    prefix=recorded/"crashed/at-crash.json"
    prefix_out=dest/"at-crash.json"
    command([atlas,"import-trace",prefix,"--repo",repo,"--ref",revision,"--output",prefix_out]).check_returncode()
    first=canonical(prefix_out)
    prefix_process,=first["processes"]
    assert prefix_process["id"]=="book@1" and not prefix_process["complete"] and prefix_process["last_seq"]==2
    assert first["probe_manifest"]==native["crashed"]["recorded_prefix"]==receipt(prefix.read_bytes())
    comparison=native["checks"]["retention_control"]
    assert comparison["without_rotation"]["artifact"]==receipt((recorded/"single-segment-control.jsonl").read_bytes())
    negatives={}
    for case in ("bytes","missing","reordered","wrong-run","wrong-process","wrong-first","impossible-loss"):
        src=dest/("control-"+case)
        shutil.copytree(recorded/"complete",src)
        m=canonical(src/"manifest.json")
        parts=m["streams"][0]["segments"]
        entry=parts[1]
        path=src/entry["log"]
        if case=="bytes":
            path.write_bytes(path.read_bytes()+b"\n")
        elif case=="missing":
            path.unlink()
        elif case=="reordered":
            parts[1],parts[2]=parts[2],parts[1]
        else:
            lines=path.read_bytes().splitlines()
            footer=json.loads(lines[-1])
            key,value={"wrong-run":("run_id","another"),"wrong-process":("process","book@2"),
                       "wrong-first":("first_seq",2),"impossible-loss":("dropped",2)}[case]
            footer[key]=value
            lines[-1]=json.dumps(footer,separators=(",",":")).encode()
            data=b"\n".join(lines)+b"\n"
            path.write_bytes(data)
            entry.update(receipt(data))
        (src/"manifest.json").write_bytes(encoded(m))
        out=src/"out.json"
        result=command([atlas,"import-trace",src/"manifest.json","--repo",repo,"--ref",revision,"--output",out])
        assert result.returncode and not out.exists() and "Traceback" not in result.stderr,(case,result.stderr)
        # Host paths in a diagnostic add no evidence; retain just the failure and the action tested.
        negatives[case]={"exit_code":result.returncode,"output_created":out.exists()}
    commit=command(["git","-C",atlas.parent,"rev-parse","HEAD"])
    return dict(executable_checkout=commit.stdout.strip() if commit.returncode==0 else None,revision=revision,prefix_manifest=first["probe_manifest"],retention_control=comparison,native=receipt((recorded/"native.json").read_bytes()),runs=runs,rejections=negatives)


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--atlas",type=Path,required=True)
    cli.add_argument("--dest",type=Path,required=True)
    cli.add_argument("--recorded",type=Path,default=HERE/"recorded")
    opts=cli.parse_args()
    print(json.dumps(verify(opts.atlas.resolve(),opts.dest.resolve(),opts.recorded.resolve()),indent=2,sort_keys=True))
