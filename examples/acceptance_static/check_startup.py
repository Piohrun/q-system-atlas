#!/usr/bin/env python3
"""Score source-located public startup cases in an offline Atlas explorer JSON document."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent
FROZEN = "a01a138cb262a84827d710e00ff03d75a6e75e2d7aa85366bb9c4d135e88ff1a"


def assess(case, records, functions):
    at = [f for f in records if f["line"] == case["line"]]
    target, check = case["target"], case["check"]
    if check == "no named table write":
        # Require positive evidence of the containing assignment and its protected operation.
        kinds = {f["kind"] for f in at}
        if not {"assign-result-binding", "unresolved-indirect-operation"} <= kinds:
            return "missed"
        return "wrong" if "write-table-by-name" in kinds else "correct"
    if check == "not a startup read":
        if any(f["target"] == target for f in at):
            return "wrong"
        deferred = [f for d in functions if d["path"] == case["path"] and d["line"] == case["line"] for f in d["facts"]]
        return "correct" if any(f["kind"] == "binding-reference" and f["target"] == target for f in deferred) else "missed"
    if check == "guarded assignment":
        for f in at:
            if f["target"] == target and f["kind"] == "assign-result-binding":
                guards = [(g["form"], g["expression"], g["branch"]) for g in f.get("guards", [])]
                return "correct" if guards == [("if", ".stplg.multilog in `singular`tabular", "true")] else "wrong"
        return "missed"
    if check == "possible application":
        matches = [f for f in at if f["target"] == target and f["kind"] in {"call-candidate", "application-candidate"}]
        return "correct" if any(f.get("candidates") for f in matches) else "missed"
    return "correct" if any(f["kind"] == check and f["target"] == target for f in at) else "missed"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--torq", type=Path, required=True)
    parser.add_argument("--explorer", type=Path, required=True)
    args = parser.parse_args()
    raw = (HERE / "startup-expectations.json").read_bytes()
    if sha256(raw).hexdigest() != FROZEN:
        raise ValueError("The frozen labels changed")
    spec = json.loads(raw)
    explorer = json.loads(args.explorer.read_bytes())
    if explorer["revision"] != spec["revision"]:
        raise ValueError("The explorer was generated for a different revision")
    scripts = {s["path"]: s for s in explorer["scripts"]}
    results = []
    for case in spec["cases"]:
        content = subprocess.check_output(["git", "-C", args.torq, "show", spec["revision"] + ":" + case["path"]])
        if sha256(content).hexdigest() != case["sha256"]:
            raise ValueError("The pinned source bytes differ from the labels")
        script = scripts.get(case["path"])
        if not script or not script["indexed"]:
            status = "explicitly_unresolved"
        else:
            status = assess(case, script.get("startup_facts", ()), explorer["functions"])
        results.append(dict(id=case["id"], path=case["path"], line=case["line"], status=status))
    totals = Counter(r["status"] for r in results)
    print(json.dumps(dict(expectations_sha256=FROZEN, revision=spec["revision"], analyzer=explorer["analyzer"],
                          answers=results, totals={s: totals[s] for s in ("correct", "wrong", "explicitly_unresolved", "missed")}),
                     indent=2, sort_keys=True))
    return int(totals["correct"] != len(results))


if __name__ == "__main__":
    raise SystemExit(main())
