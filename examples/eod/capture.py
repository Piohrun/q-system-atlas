"""Capture bounded native writer results and independent cold-open evidence on the synthetic EOD fixture."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from fixture import fixture, HERE
sys.path.insert(0,str(HERE/"research"))
from probe import BASE, files, run
from cold import independent


def encode(data):
    return (json.dumps(data,sort_keys=True,indent=2)+"\n").encode()


def frame(place, watch, domains):
    db=place/"db"
    inventory={p:receipt for p,receipt in files(db).items() if p in domains or
               any(p.startswith(w["partition"]+"/"+w["table"]+"/") for w in watch)}
    metadata={r["table_dir"]:r for r in independent(place)}
    tables=[]
    for w in watch:
        prefix=w["partition"]+"/"+w["table"]
        table_path=db/prefix
        if not table_path.exists():
            tables.append(dict(w,status="absent",reason="The watched partition table directory was absent."))
            continue
        meta=metadata.get(prefix)
        if not meta or not meta["loaded"] or any("error" in c for c in meta["columns"]):
            tables.append(dict(w,status="unavailable",reason="The cold reader could not establish the partition table and .d metadata."))
            continue
        # Read precisely this physical partition in a new process. A virtual table
        # can supply an unrelated prototype through a missing partition.
        script='''p:system "cd";
system "l db";
v:get hsym `$p,"/db/DIR/";
qcols:cols value `TABLE;
out:`rowcount`virtual`samples!(count v;qcols except cols v;3 sublist v);
-1 "ATLAS ",.j.j out;
exit 0
'''.replace("DIR",prefix).replace("TABLE",w["table"])
        read=run(place,script,"cold-selected-partition")
        cols=[dict(name=c["name"],q_type=c["q_type"],attribute=c["attr"],enum_domain=c["enum_domain"] or None) for c in meta["columns"]]
        tables.append(dict(w,status="readable",row_count=read["rowcount"],physical_columns=cols,
                           virtual_columns=read["virtual"],samples=read["samples"]))
    return dict(files=inventory,tables=tables)


def take(root, project, revision, side, scenario):
    place=root/(side+"-"+scenario)
    place.mkdir()
    data=subprocess.check_output(["git","-C",project,"show",revision+":src/eod.q"])
    (place/"source.q").write_bytes(data)
    digits="2025.02.04" if (side,scenario)==("head","close") else "2025.02.03"
    watch=[dict(partition=digits,table="trade")]
    domains=["sym","deskdomain"]
    setup=BASE
    if scenario=="replace":
        run(place,BASE+'\n.Q.dpt[`:db;2025.02.03;`trade];\n-1 "ATLAS true";\nexit 0\n',"seed")
        setup='trade:([]sym:`C`D;px:80 90);'
    if scenario=="partialFailure":
        collision=place/"db/2025.02.03/trade/qty"
        collision.mkdir(parents=True)
        (collision/"marker").write_bytes(b"pre-existing marker")
    if scenario=="all":
        setup+='\nquote:([]sym:`X`Y;bid:11 12);'
        watch.append(dict(partition=digits,table="quote"))
    before=frame(place,watch,domains)
    code='\\l source.q\n'+setup+'''
r:@[{[x](1b;.eod.SCENARIO[])};0;{[e](0b;e)}];
out:`ok`detail!(first r;$[first r;$[-11h=type last r;string last r;""];last r]);
-1 "ATLAS ",.j.j out;
exit 0
'''.replace("SCENARIO",scenario)
    writer=run(place,code,"writer")
    after=frame(place,watch,domains)
    rawline=next((i+1,s) for i,s in enumerate(data.splitlines()) if s.startswith((".eod."+scenario+":").encode()))
    line,text=rawline
    op=text.index(b".Q.")
    helper=text[op:text.index(b"[",op)].decode()
    blob=subprocess.check_output(["git","-C",project,"rev-parse",revision+":src/eod.q"],text=True).strip()
    site=dict(path="src/eod.q",line=line,column=op+1,blob=blob,source_sha256=sha256(data).hexdigest(),helper=helper)
    case=side+"-"+scenario
    result=dict(schema_version=1,kind="qatlas-eod-observation",revision=revision,run_id="synthetic-"+case,
                process="EOD writer",instance="isolated-q-"+case,root=dict(id="desk-hdb",directory="db",
                basis="The harness selected the db directory under this writer’s fresh working directory."),
                windows=[dict(id="bounded-write",site=site,watch=watch,domains=domains,
                              outcome=dict(status="returned" if writer["ok"] else "error",detail=writer["detail"]),before=before,after=after)])
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work",required=True,type=Path)
    args=parser.parse_args()
    root=args.work.resolve()
    root.mkdir()
    project=root/"project"
    refs=fixture(project)
    for side,choices in (("base",["close"]),("head",["close","replace","partialFailure","all"])):
        dest=root/"recorded"/side
        dest.mkdir(parents=True)
        for scenario in choices:
            capture=take(root,project,refs[side],side,scenario)
            (dest/(scenario+".json")).write_bytes(encode(capture))


if __name__=="__main__":
    main()
