"""Compare profiler identities, business results and native group counts separately from elapsed-time variation."""
from argparse import ArgumentParser
import json
from pathlib import Path


def read(path):
    return json.loads(path.read_bytes())


def compare(a,b):
    first,second = (read(f/"receipt.json") for f in (a,b))
    assert tuple(first[k] for k in ("protocol_sha256","profiler_sha256","profiler_blob")) == tuple(
        second[k] for k in ("protocol_sha256","profiler_sha256","profiler_blob"))
    assert first["runs"].keys()==second["runs"].keys()
    cases={}
    for run,one in first["runs"].items():
        two=second["runs"][run]
        assert {k:v for k,v in one.items() if k!="raw_sha256"}=={k:v for k,v in two.items() if k!="raw_sha256"}
        old,new=(read(p/run/"rows.json") for p in (a,b))
        signature=lambda group: [(row["Name"],row["Line"],row["Stmt"],row["Count"]) for row in group]
        assert signature(old)==signature(new)
        c,d=(read(p/run/"native.json") for p in (a,b))
        assert c["functions"]==d["functions"] and c["units"]==d["units"]
        changed=sum(x["Total"]!=y["Total"] or x["Own"]!=y["Own"] for x,y in zip(old,new))
        cases[run]=dict(groups=len(old),changed_elapsed_pairs=changed,first_raw_sha256=one["raw_sha256"],
                        second_raw_sha256=two["raw_sha256"])
    return dict(profiler_sha256=first["profiler_sha256"],protocol_sha256=first["protocol_sha256"],runs=cases,
                matched=["input revision and bytes","native pre-instrumentation identities","before/during/after outputs",
                         "restored definitions","raw group identities, display and counts","native q column types"])


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("first",type=Path)
    cli.add_argument("second",type=Path)
    opts=cli.parse_args()
    print(json.dumps(compare(opts.first,opts.second),indent=2,sort_keys=True))
