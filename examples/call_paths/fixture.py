"""A small, fictional risk-approval q app with two deployment processes."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.demo import fixture_git

FILES = {
 "risk.q": """.risk.approve:{[order].risk.left[order]+.risk.right[order]}
.risk.left:{[order]if[order<0;:.risk.approve[neg order]];.shared.finish[order]}
.risk.right:{[order].shared.finish[order]}
.risk.gateway:{[order].shared.route[order]}
.risk.amb:{[order].fees.rate[order]}
.risk.choose:{[lookup;order]lookup[order]}
.risk.maybe:{[order]if[order>0;.shared.finish[order]];order}
.risk.never:{[order]if[0b;.shared.finish[order]];order}
.risk.rebound:{[order].limits.amount[order]}
.risk.tableCall:{[order].risk.book[order]}
.risk.dataCall:{[order].shared.factor[order]}
.risk.dynamic:{[text]value text}
.risk.pair:{[x;y]x+y}
.risk.defer:{[x].risk.pair[x;]}
.risk.utf:{[x]note:"€";.shared.finish[x]}
.risk.book:([]sym:`A`B;price:10 20)
\\d .risk
.risk.query:{[quotes]select val:qty[size] from quotes}
.risk.qty:{[x]2*x}
""",
 "shared.q": """.shared.finish:{[x]x+1}
.shared.route:{[x].archive.write[x]}
.shared.factor:42
""",
 "archive.q": """.archive.write:{[x]x*2}
.fees.rate:{[x]x*5}
""",
 "fee-a.q": ".fees.rate:{[x]x+3}\n",
 "fee-b.q": ".fees.rate:{[x]x-3}\n",
 "limits.q": ".limits.amount:{[x]10*x}\nif[useAlternate;.limits.amount:{[x]0*x}]\n",
}
CONFIG = {"schema_version":1, "processes":{"risk":["risk.q","shared.q","fee-*.q","limits.q"],"archive":["archive.q","shared.q"]}}


def create(repo):
    git = fixture_git(repo)
    for name,text in FILES.items():
        (repo/name).write_text(text)
    (repo/".qatlas.json").write_text(json.dumps(CONFIG,sort_keys=True)+"\n")
    git("add","-A")
    git("commit","-qm","Declare fictional risk approval and archive processes")
    return git("rev-parse","HEAD")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("repo",type=Path)
    print(create(p.parse_args().repo))
