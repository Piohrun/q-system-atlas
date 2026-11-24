"""Independently check blank changed-writer packets against their exported Git history and native exhibits."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from grading import file_receipt, packet_verification
from writer_materials import HERE, PLAN


def check(study):
    plan = json.loads((study/"facilitator/plan.json").read_bytes())
    if plan.get("materials", {}).get("kind") != "synthetic changed writers" or plan["questions"] != PLAN["questions"]:
        raise ValueError("Expected the registered two-case changed-writer study")
    verified = packet_verification(study, plan)
    if verified["verified"] != verified["planned"]:
        raise ValueError("Provide all prepared packet archives")
    cases = {}
    rubric = json.loads((HERE/"rubric.json").read_bytes())
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for row in plan["roster"]:
            case, mode = row["case"], row["condition"]
            packet = study/"packets"/row["participant"]/f"period-{row['period']}.zip"
            with ZipFile(packet) as z:
                names = z.namelist()
                form = f"response-{row['id']}.json"
                if len(names) != len(set(names)) or form not in names:
                    raise ValueError("Duplicated ZIP entry or missing expected form")
                answer = json.loads(z.read(form))
                if answer != dict(study=plan["study"],id=row["id"],status=None,elapsed_seconds=None,
                                  answers={q:dict(answer="",evidence="",confidence=None) for q in plan["questions"]}):
                    raise ValueError("Unexpected contents in assigned response template")
                if any(q not in z.read("START.md").decode() for q in plan["questions"].values()):
                    raise ValueError("Participant instructions differ from the registered prompts")
                items = {k:z.read(k) for k in names if k not in (form,"START.md")}
                if any(k.startswith("facilitator/") or "rubric" in k for k in items) or any(
                        a.encode() in b for b in items.values() for a in rubric[case].values()):
                    raise ValueError("A facilitator rubric or answer entered a packet")
                raw = {k:v for k,v in items.items() if not k.startswith("atlas/")}
                atlas = {k:v for k,v in items.items() if k.startswith("atlas/")}
                info = cases.setdefault(case,dict(raw=raw, overlay=None, counts=Counter()))
                if raw != info["raw"] or bool(atlas) != (mode == "atlas"):
                    raise ValueError("Underlying exhibits or assigned tool differ between conditions")
                if atlas:
                    if info["overlay"] is not None and atlas != info["overlay"]:
                        raise ValueError("Atlas tools differ between seats for a case")
                    info["overlay"] = atlas
                info["counts"][mode] += 1
        report = {}
        for case, info in cases.items():
            if not all(info["counts"][arm] for arm in ("atlas","source")):
                raise ValueError("Both conditions must contain this case to check parity")
            raw=info["raw"]
            bundle=root/(case+".bundle")
            bundle.write_bytes(raw["project.bundle"])
            repo=root/case
            subprocess.run(["git","clone","-q","--bare",bundle,repo],check=True)
            refs=json.loads(raw["revisions.json"])
            review=json.loads(info["overlay"]["atlas/data/review.json"])
            if refs != plan["materials"]["cases"][case] or refs != {s:review[s] for s in ("base","head")}:
                raise ValueError("Case revision differs between plan, source and Atlas")
            spec = PLAN["cases"][case]
            bindings = [b for b in review["test_plan"]["bindings"] if (b["path"],b["name"]) == (spec["source"],spec["writer"])]
            if len(bindings) != 1:
                raise ValueError("The Atlas test plan omits the changed writer")
            system = json.loads(info["overlay"]["atlas/data/system.json"])
            publishers = [f for f in system["functions"] if f["name"].endswith(".publish")]
            if (len(publishers) != 1 or system["runtime"] is not None or
                    not any(f["kind"] == "unresolved-peer" and f["target"] == "h" for f in publishers[0]["facts"])):
                raise ValueError("The packet must expose the subscriber gap without claiming a recorded delivery")
            for side, revision in refs.items():
                native = json.loads(raw[f"evidence/{side}/test-results.json"])
                tests = [r["testId"] for r in native["tests"] if r["file"] == spec["test"]]
                if len(tests) != 1 or bindings[0][side]["state"] != "reported-hit" or bindings[0][side]["direct"] != tests:
                    raise ValueError("The Atlas test plan differs from the captured writer attribution")
                names = subprocess.check_output(["git","-C",repo,"ls-tree","-rz","--name-only",revision]).decode().split("\0")[:-1]
                from_git={name:subprocess.check_output(["git","-C",repo,"cat-file","blob",f"{revision}:{name}"]) for name in names}
                if from_git != {k[len(side)+1:]:v for k,v in raw.items() if k.startswith(side+"/")}:
                    raise ValueError("Raw source differs from the exported Git tree")
                exhibits=HERE/"recorded"/case/side
                for name in ("coverage.json","test-results.json","state.json","receipts.json"):
                    if raw[f"evidence/{side}/{name}"] != (exhibits/name).read_bytes():
                        raise ValueError("Native exhibit differs from the captured file")
            report[case] = dict(revisions=refs, packets=info["counts"], git_bundle=file_receipt(bundle))
    return dict(study=plan["study"], verified_packets=verified["verified"], cases=report,
                identical_raw_exhibits=True, blank_forms=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--study",type=Path,required=True)
    print(json.dumps(check(cli.parse_args().study),sort_keys=True,indent=2))
