"""Compare every ordered in-scope endpoint pair in one saved explorer with its browser search."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.call_path import search
from examples.browser_scale.firefox import launch


def check(html, model):
    if [name for _,name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Use a private loopback-only network namespace")
    project=json.loads(model.read_bytes())
    inputs, expected = [], []
    for scope_id, scope in enumerate(project["call_path_index"]["scopes"]):
        for start in scope["nodes"]:
            for end in scope["nodes"]:
                for depth,visits in ((6,2000),(1,2000),(2,1)):
                    inputs.append([start,end,scope_id,depth,visits])
                    result=search(project,start,end,process=scope["name"] if scope["kind"]=="process" else None,
                                  depth=depth,visits=visits)
                    expected.append([result["status"],result["visited"],result["examined_sites"],result["alternative_shortest"],
                                     result["gap_count"],result["limits"],
                                     [[h["callee"]["name"],h["callee"]["path"],h["site"]["line"],h["site"]["column"],h["basis"]]
                                      for h in result["hops"]],
                                     [[g["subject"],g["site"]["line"],g["site"]["column"],g["reason"]] for g in result["gaps"]]])
    with launch() as browser:
        browser.command("Navigate",{"url":html.resolve().as_uri()})
        browser.wait("typeof window.atlasCallPath==='function'")
        actual=[]
        for i in range(0,len(inputs),100):
            actual.extend(browser.js("""
              const db=JSON.parse(document.querySelector('#project').textContent);
              return arguments[0].map(args=>{
                const result=window.atlasCallPath(db,...args);
                return [result.status,result.visited,result.examined,result.ties,result.gapCount,result.limits,
                  result.hops.map(h=>[db.functions[h.target].name,db.functions[h.target].path,h.fact.line,h.fact.column,h.reason]),
                  result.gaps.map(g=>[g.fact.target,g.fact.line,g.fact.column,g.reason])];
              });
            """,inputs[i:i+100]))
    if actual != expected:
        first=next((i for i,v in enumerate(actual) if v!=expected[i]),None)
        raise ValueError(f"Browser and CLI answers differ for {inputs[first] if first is not None else 'row count'}")
    payload=json.dumps(expected,separators=(",",":"),ensure_ascii=True).encode()
    return dict(revision=project["revision"],analyzer=project["analyzer"],compared_queries=len(expected),
                compared_fields=["status","visited","examined","alternative_shortest","gap_count","limits","directed_citations","gap_citations"],
                exact_matches=len(actual),answers_sha256=sha256(payload).hexdigest(),
                budgets=[dict(depth=6,visits=2000),dict(depth=1,visits=2000),dict(depth=2,visits=1)])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--html",required=True,type=Path)
    parser.add_argument("--model",required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(check(args.html,args.model),indent=2,sort_keys=True))
