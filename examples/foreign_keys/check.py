"""Check the frozen foreign-key conditions through the offline lineage CLI."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from replay import HERE, ROOT, project

FROZEN = "e605975ee342ac463926e547170b629d1a169b42efe515740fcd9b5e4088212e"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas",type=Path,default=ROOT/"qatlas")
    parser.add_argument("--recorded",type=Path,default=HERE/"recorded")
    args = parser.parse_args()
    assert sha256((HERE/"conditions.json").read_bytes()).hexdigest() == FROZEN
    paths = [args.recorded / (name+".json") for name in ("synthetic-intraday","synthetic-restart")]
    control = json.loads((args.recorded / "control.json").read_bytes())
    assert control == [["fx","credit"],["SE","NE"],["rates","equity"],["NW","SW"]]
    with TemporaryDirectory(prefix="atlas-lookup-check-") as tmp:
        work = Path(tmp)
        repository = work / "application"
        revision = project(repository)
        command = [args.atlas.resolve(), "--cache",work/"cache","lineage","--format","json","--repo",repository]
        def invoke(inputs, *, target=None, fail=None):
            call = command + ([target] if target else [])
            for path in inputs:
                call.extend(["--lookup-observation",path])
            answer = subprocess.run(call, capture_output=True, text=True)
            if fail is not None:
                assert answer.returncode and fail in answer.stderr and not answer.stdout, answer.stderr or answer.stdout
                return True
            answer.check_returncode()
            return json.loads(answer.stdout)
        data = invoke(paths)
        first, restarted = data["lookup_observations"]
        w = {r["window"]:r for r in first["windows"]}
        restarted_rows = restarted["windows"]
        cases = {}
        def verify(key, valid, kind):
            if not valid:
                raise ValueError("Lookup condition failed: " + key)
            cases[key] = kind
        def confirmed(row, domains, field):
            return (row["status"]=="observed agreement" and [h["target"] for h in row["hops"]]==domains
                    and row["terminal"]["field"]==field and row["comparison"]["matching"]==row["comparison"]["sampled"]==2)
        original, fresh = ("fkPeopleA","fkAreaEast"), ("fkPeopleB","fkAreaWest")
        verify("K01",confirmed(w[1],[original[0]],"desk"),"native")
        verify("K02",confirmed(w[2],list(original),"region"),"native")
        verify("K03",confirmed(w[6],[fresh[0]],"desk"),"native")
        verify("K04",confirmed(w[7],list(fresh),"region"),"native")
        verify("K05",first["instance"]!=restarted["instance"] and confirmed(restarted_rows[0],[original[0]],"desk"),"native")
        verify("K06",w[3]["status"]=="no remote field" and "terminal" not in w[3],"native")
        verify("K07",w[4]["status"]=="no remote field" and "terminal" not in w[4],"native")
        verify("K08",w[5]["status"]=="withheld" and w[5]["comparison"]["returned"]!="ok","native")
        verify("K09",w[8]["status"]=="withheld" and w[8]["before_schema"]!=w[8]["after_schema"],"native")
        orig = json.loads(paths[0].read_bytes())
        def altered(phase, key, value):
            doc=deepcopy(orig)
            (doc if phase=="document" else doc["windows"][0][phase])[key]=value
            scratch=work/"changed.json"
            scratch.write_text(json.dumps(doc))
            return [scratch]
        verify("K10",invoke(altered("after","instance",restarted["instance"]),fail="process, run or window mismatch"),"altered artifact")
        verify("K11",all(invoke(altered(phase,key,value),fail=reason) for phase,key,value,reason in
                         [("document","revision","a"*40,"revision mismatch"),("before","body_sha256","a"*64,"loaded q function digest"),
                          ("site","source_sha256","a"*64,"source bytes differ")]),"altered artifact")
        verify("K12",all(w[i]["status"]=="withheld" and "terminal" not in w[i] for i in (9,10,11))
               and w[9]["comparison"]["matching"]==1 and w[10]["comparison"]["sampled"]==0
               and w[11]["comparison"]["lookup"]=="null input key","native")
        verify("K13",all(invoke(altered(phase,key,value),fail=reason) for phase,key,value,reason in
                         [("site","column",1,"selector location"),("document","process","other","outside the recorded process scope"),
                          ("after","window",2,"process, run or window mismatch")]),"altered artifact")
        wrong = deepcopy(orig)
        row = wrong["windows"][0]
        schema = wrong["schemas"][row["before"]["schema_sha256"]]
        next(table for table in schema if table["name"]=="fkPeopleA")["keys"]=[]
        digest = sha256(json.dumps(schema,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
        wrong["schemas"]={digest:schema}
        row["before"]["schema_sha256"]=row["after"]["schema_sha256"]=digest
        wrong["windows"]=[row]
        scratch=work/"changed.json"
        scratch.write_text(json.dumps(wrong))
        withheld, = invoke([scratch])["lookup_observations"][0]["windows"]
        verify("K14",withheld["status"]=="withheld" and "terminal" not in withheld,"altered artifact")
        assert [r["window"] for r in invoke(paths,target="fkPeopleB.desk")["lookup_observations"][0]["windows"]]==[6]
        assert "lookup_observations" not in invoke([])
        totals=Counter(r["status"] for report in (first,restarted) for r in report["windows"])
        result=dict(conditions_sha256=FROZEN, revision=revision, analyzer=data["analyzer"], cases=cases,
                    capture_receipts=[p["receipt"] for p in (first,restarted)], q_windows=totals, native_control_rows=control)
        print(json.dumps(result,sort_keys=True,indent=2))


if __name__ == "__main__":
    main()
