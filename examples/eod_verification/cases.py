"""Build source receipts and independent before/after captures from native q and filesystem measurements."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from atlas.demo import fixture_git

DATE="2040.01.02"


def project(repo):
    git=fixture_git(repo)
    source=(HERE/"sites.q").read_bytes()
    literal=b".Q.dpft[`:db;2040.01.02;`sym;`trades]"
    assert source.count(literal)==1
    (repo/"sites.q").write_bytes(source.replace(literal,literal.replace(b"01.02",b"01.01")))
    (repo/".qatlas.json").write_text(json.dumps(dict(schema_version=1,processes={"rdb":["sites.q"]})))
    git("add",".")
    git("commit","-qm","Declare independent synthetic EOD helper shapes")
    base=git("rev-parse","HEAD")
    (repo/"sites.q").write_bytes(source)
    git("add","sites.q")
    git("commit","-qm","Move the literal save to the next test partition")
    return base,git("rev-parse","HEAD")


def anchor(repo,name,helper,rev="HEAD"):
    raw=subprocess.check_output(["git","-C",repo,"show",rev+":sites.q"])
    rows=raw.splitlines()
    chosen=[(n,l) for n,l in enumerate(rows,1) if l.startswith((name+":").encode())]
    (line,source),=chosen
    return dict(path="sites.q",line=line,column=source.index(helper.encode())+1,helper=helper,
                blob=subprocess.check_output(["git","-C",repo,"rev-parse",rev+":sites.q"],text=True).strip(),source_sha256=sha256(raw).hexdigest())


def checkpoint(state):
    files=state["files"]
    raw=state["reader"]
    table=dict(partition=DATE,table="trades")
    if "ok" in raw["raw"] and "ok" in raw["directory_columns"] and "ok" in raw["physical"]:
        physical=raw["physical"]["ok"]
        schema=raw["directory_columns"]["ok"]
        assert [p["name"] for p in physical]==schema
        rows=raw["raw"]["ok"]["rows"]
        hdb=state.get("hdb",{}).get("ok",{})
        virtual=[f for f in hdb.get("cols",[]) if f not in schema]
        table.update(status="readable",physical_columns=[dict(name=p["name"],q_type=p["qtype"],attribute=p["attribute"],
                     enum_domain=p["domain"] or None) for p in physical],virtual_columns=virtual,row_count=len(rows),samples=rows)
    else:
        status="unavailable" if any(k.startswith(DATE+"/trades/") for k in files) else "absent"
        table.update(status=status,reason=raw["directory_columns"].get("error") or raw["raw"].get("error") or "Independent reader unavailable")
    return dict(tables=[table],files=files)


def observation(repo,rev,name,helper,instance,root_id,before,after,outcome):
    error="error" in outcome
    return dict(schema_version=1,kind="qatlas-eod-observation",revision=rev,run_id="end-of-day",
                process="rdb",instance=instance,root=dict(id=root_id,directory="db",basis="Independent temporary working directory"),
                windows=[dict(id="1",site=anchor(repo,name,helper,rev),watch=[dict(partition=DATE,table="trades")],domains=["sym"],
                outcome=dict(status="error" if error else "returned",detail=outcome["error"] if error else outcome["ok"]["text"]),
                before=checkpoint(before),after=checkpoint(after))])


def make_inputs(repo,rev,fresh):
    cases=fresh["cases"]
    write=cases["overwrite"]
    result=dict(replace=observation(repo,rev,".ev.dynamic",".Q.dpt","writer-1","first",write["before"],write["after"],write["second"]))
    err=cases["blocked-column"]
    result["error"]=observation(repo,rev,".ev.literal",".Q.dpft","writer-2","blocked",err["before"],err["after"],err["outcome"])
    inert=cases["inert"]
    result["sorted"]=observation(repo,rev,".ev.literal",".Q.dpft","writer-5","sorted",inert["written"],inert["sorted_after"],inert["sorted_result"])
    for k,identity,root in (("root-a","writer-3","desk-A"),("root-b","writer-3","desk-B"),("root-a-restarted","writer-4","desk-A")):
        c=cases[k]
        result[k]=observation(repo,rev,".ev.dynamic",".Q.dpt",identity,root,c["before"],c,c["outcome"])
    return result
