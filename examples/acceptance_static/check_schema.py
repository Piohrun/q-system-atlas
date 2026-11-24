#!/usr/bin/env python3
"""Compare the public schema CLI to source-labeled immutable historical Git blobs, offline."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess


HERE = Path(__file__).resolve().parent
LABEL_SHA256 = "87b732e242af946b915be18bcafa4d77b4bc6080abe45e72b33fa989683f6d5b"
CATEGORIES = ("correct", "wrong", "explicitly_unresolved", "missed")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def pinned_data():
    raw = (HERE / "history-expectations.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != LABEL_SHA256:
        raise ValueError("The frozen historical expectations changed")
    return json.loads(raw)


def verify(case, repo):
    for side in ("base", "head"):
        anchor = case["evidence_blobs"][side]
        key = case[side] + ":" + case["path"]
        if (git(repo, "rev-parse", key).decode().strip() != anchor["oid"] or
                hashlib.sha256(git(repo, "show", key)).hexdigest() != anchor["sha256"]):
            raise ValueError("The source does not match the frozen evidence: " + key)


def answer_side(case, field, expected, inventory, side):
    path, table = case["path"], case["table"]
    if path in inventory["withheld_files"]:
        return "explicitly_unresolved", {"path_withheld": path}
    lines = case["evidence_blobs"][side]["lines"]
    partial = inventory.get("partial_sources", {}).get(path)
    if partial and any(line > partial["terminator_line"] for line in lines):
        return "explicitly_unresolved", {"anchor_in_omitted_footer": lines, "partial_source": partial}
    all_rows = [d for d in inventory["declarations"] if d["path"] == path]
    matches = [d for d in all_rows if d["table"] == table and d["line"] in lines]
    if not matches:
        if expected is None and not any(d["table"] == table for d in all_rows):
            return "absent", None
        if any(d["line"] in lines for d in all_rows):
            return "explicitly_unresolved", {"unattributed_anchor_lines": lines}
        return "missed", None
    if len(matches) != 1:
        return "explicitly_unresolved", {"candidate_count": len(matches)}
    decl = matches[0]
    scope = case["scope"]
    provenance = {k: decl.get(k) for k in ("table", "function", "scope", "line")}
    if scope.startswith("inside ") and decl["function"] != scope.removeprefix("inside "):
        return "wrong", provenance
    if scope == "conditional-fallback":
        guards = [g for g in decl.get("guards", []) if g.get("form") == "@" and g.get("branch") == "error"]
        if not guards:
            return "explicitly_unresolved", provenance
    col = next((c for c in decl["columns"] if c["name"] == field), None)
    if col is None:
        return ("absent" if expected is None and decl["complete_columns"] else "missed"), provenance
    observed = dict(role=col["role"], ordinal=col["ordinal"], type=col.get("q_type"), code=col.get("q_type_code"))
    if expected is None or (expected["role"], expected["ordinal"]) != (observed["role"], observed["ordinal"]):
        return "wrong", observed
    if expected["type"] == "runtime-dependent":
        return ("correct" if observed["type"] is None else "wrong"), observed
    if expected["type"] == "general list" and observed["code"] == 0:
        return "correct", observed
    if observed["type"] is None:
        return "explicitly_unresolved", observed
    return ("correct" if observed["type"] == expected["type"] else "wrong"), observed


def compare_display(case, question, changes):
    """Check what the paired diff exposes, independent of the separate inventories."""
    before, after = question["before"], question["after"]
    candidates = [r for r in changes if r["path"] == case["path"] and r["table"] == case["table"]]
    if len(candidates) != 1:
        # A changed unnamed literal can explain the missing attribution, including a fallback.
        lines = case["evidence_blobs"]["base"]["lines"]
        unresolved = any(r["path"] == case["path"] and not r["table"] and
                         any(d["line"] in lines for d in r["base"]) for r in changes)
        return ("explicitly_unresolved" if unresolved else "missed"), []
    row, = candidates
    fields = [f for f in row["fields"] if f["name"] == question["field"]]
    if row["status"] in {"literal absent at head", "literal introduced"}:
        if row["status"] == "literal absent at head" and after is None:
            return "correct", ["literal absent at head"]
        if row["status"] == "literal introduced" and before is None:
            return "correct", ["literal introduced"]
        return "wrong", [row["status"]]
    if row["status"] != "literal changed":
        return "explicitly_unresolved", [row["status"]]
    if before is None:
        expected = ["declared field added"]
    elif after is None:
        expected = ["declared field removed"]
    else:
        expected = [key + " changed" for key in ("type", "role", "ordinal") if before[key] != after[key]]
    observed = [effect for f in fields for effect in f["effects"]]
    return ("correct" if expected == observed else "wrong"), observed


def evaluate(repos, atlas, *, reports=None):
    docs, results = {}, []
    with TemporaryDirectory(prefix="qatlas-schema-acceptance-") as tmp:
        for case in pinned_data()["cases"]:
            repo = repos[case["corpus"]]
            verify(case, repo)
            pair = case["corpus"], case["base"], case["head"]
            if pair not in docs:
                if reports:
                    docs[pair] = json.loads((reports / (case["head"] + ".json")).read_bytes())
                else:
                    command = [atlas.resolve(), "schema", "--repo", repo, "--base", case["base"],
                               "--ref", case["head"], "--cache", Path(tmp) / "cache.sqlite", "--format", "json"]
                    docs[pair] = json.loads(subprocess.check_output(command))
                if [docs[pair][key]["revision"] for key in ("base", "head")] != list(pair[1:]):
                    raise ValueError("Schema output refers to different revisions")
            report = docs[pair]
            for question in case["questions"]:
                answers = [answer_side(case, question["field"], question[key], report[side], side)
                           for side, key in (("base", "before"), ("head", "after"))]
                statuses = [s for s, _ in answers]
                display, evidence = compare_display(case, question, report["changes"])
                # Absence alone cannot satisfy a change. A concrete counterpart is required.
                claim = next((s for s in ("wrong", "missed", "explicitly_unresolved") if s in statuses), "correct")
                if statuses == ["absent", "absent"]:
                    claim = "missed"
                outcome = next((s for s in ("wrong", "missed", "explicitly_unresolved") if s in (claim, display)), "correct")
                results.append(dict(id=question["id"], status=outcome, inventory=claim, change=display,
                                    diff_evidence=evidence, before=answers[0][1], after=answers[1][1]))
    counts = Counter(r["status"] for r in results)
    runs = []
    for (corpus, base, head), v in docs.items():
        row = dict(corpus=corpus, analyzer=v["head"]["analyzer"])
        for key, rev in (("base", base), ("head", head)):
            q_files = sum(p.endswith(b".q") for p in git(repos[corpus], "ls-tree", "-rz", "--name-only", rev).split(b"\0"))
            row[key] = dict(revision=rev, q_files=q_files, withheld=v[key]["withheld_files"],
                            declarations=len(v[key]["declarations"]))
        runs.append(row)
    return dict(expectations_sha256=LABEL_SHA256, snapshots=runs,
                totals={s: counts[s] for s in CATEGORIES}, answers=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("torq", "finance", "kx-samples"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--atlas", type=Path, default=HERE.parents[1] / "qatlas")
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    repos = {"torq": args.torq, "finance": args.finance, "kx-samples": args.kx_samples}
    data = evaluate(repos, args.atlas)
    encoded = json.dumps(data, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    counts = data["totals"]
    return int(bool(counts["wrong"] or args.strict and any(counts[s] for s in CATEGORIES[1:])))


if __name__ == "__main__":
    raise SystemExit(main())
