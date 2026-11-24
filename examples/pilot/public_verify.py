"""Independently check comparative packet contents against both pinned public Git trees."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

from grading import read_responses
from public_materials import CASES, blob_reader, git


def check(study, repo):
    plan, _, _ = read_responses(study, study/"returned")
    question_keys = set(plan["questions"])
    if set(plan["questions"].values())!=set(CASES["questions"].values()):
        raise ValueError("Expected the public study prompts")
    rubrics = json.loads((study/"facilitator/rubric.json").read_bytes())
    expected, results = {}, {}
    for case in CASES["cases"]:
        name=case["name"]
        expected[name]={}
        results[name]=dict(packets={"source":0,"atlas":0},source_files={},revision={s:case[s] for s in ("base","head")})
        for side in ("base","head"):
            tree=git(repo,"ls-tree","-rz","--full-tree",case[side]).split(b"\x00")
            with blob_reader(repo) as read:
                for item in tree:
                    if not item: continue
                    fields, filename=item.split(b"\t",1)
                    path=filename.decode("utf-8")
                    if Path(path).suffix==".q" or path in ("LICENSE",".qatlas.json"):
                        expected[name][side+"/"+path]=sha256(read(fields.split()[2].decode("ascii"))).hexdigest()
            results[name]["source_files"][side]=sum(1 for k in expected[name] if k.startswith(side+"/"))
    parity, atlas_content={},{}
    for row in plan["roster"]:
        name,mode=row["case"],row["condition"]
        packet=study/"packets"/row["participant"]/f"period-{row['period']}.zip"
        with ZipFile(packet) as archive:
            names=archive.namelist()
            if len(names)!=len(set(names)):
                raise ValueError("Duplicate ZIP entry")
            if any(p.startswith("facilitator/") or p.endswith("rubric.json") for p in names):
                raise ValueError("Grading materials appear in a packet")
            form,=[p for p in names if p.startswith("response-")]
            raw_form=json.loads(archive.read(form))
            if raw_form["id"]!=row["id"] or raw_form["study"]!=plan["study"] or raw_form["status"] is not None:
                raise ValueError("The packet is not sealed against this roster")
            if set(raw_form["answers"])!=question_keys or any(any(v for v in q.values()) for q in raw_form["answers"].values()):
                raise ValueError("Unexpected prefilled answer")
            raw={}
            overlay={}
            for member in names:
                if member in (form,"START.md"): continue
                data=archive.read(member)
                if any(answer.encode() in data for key in rubrics.values() for answer in key.values()):
                    raise ValueError("An answer key was included in participant materials")
                dest=overlay if member.startswith("atlas/") else raw
                dest[member]=sha256(data).hexdigest()
            if mode=="source" and overlay or mode=="atlas" and "atlas/data/review.json" not in overlay:
                raise ValueError("Condition differs from the roster")
            if overlay:
                if atlas_content.setdefault(name,overlay)!=overlay:
                    raise ValueError("Atlas bundle differs between seats")
                review=json.loads(archive.read("atlas/data/review.json"))
                if (review["base"],review["head"])!=tuple(results[name]["revision"].values()):
                    raise ValueError("Atlas review points to other source commits")
                results[name]["analyzer"]=review["analyzer"]
            source={k:v for k,v in raw.items() if k.startswith(("base/","head/"))}
            if source!=expected[name] or parity.setdefault(name,raw)!=raw:
                raise ValueError("Git source differs, or a condition received different materials")
            results[name]["packets"][mode]+=1
    for name, data in results.items():
        if not all(data["packets"].values()):
            raise ValueError("Provide a cohort with both tool conditions for each case")
        data["raw_materials_sha256"]=sha256(json.dumps(parity[name],sort_keys=True,separators=(",",":")).encode()).hexdigest()
    return dict(study=plan["study"], protocol=plan["protocol"], cases=results, source_parity=True, empty_forms=True)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--torq",type=Path,required=True)
    p.add_argument("--study",type=Path,required=True)
    args=p.parse_args()
    print(json.dumps(check(args.study.resolve(),args.torq.resolve()),sort_keys=True,indent=2))
