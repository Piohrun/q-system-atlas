#!/usr/bin/env python3
"""Score two isolated Git snapshots via the public explorer CLI. Never load the public q code."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


HERE = Path(__file__).resolve().parent
ATLAS = HERE.parents[1] / "qatlas"
FREEZE_SHA256 = "0d75dc1432cdb1003d48913fd30ab23057ce1a65bfc49fd95e02ad907e93c3a0"
FOLLOWUP_SHA256 = "d6dfad646f5b465f1671ddf3b3db950a38444674b3eb26c572e6f2510db4792f"
STATUSES = ("correct", "wrong", "explicitly_unresolved", "missed")
NAMED = {"replace-binding-by-name", "modify-binding-by-name", "write-table-by-name"}
CALLS = {"call-candidate", "application-candidate", "iterator-application-candidate"}
# These are the complete, directly named table/global writes inside the synthetic
# callable bodies. File writes and dynamic destinations carry no in-memory target name.
SYNTHETIC_WRITES = {
    (".accfeed.revise", 3): {".accfeed.rows"},
    (".accfeed.audit", 10): {".accfeed.rows"},
    (".accgate.rel", 8): {"localbook"},
    (".accbook.seed", 6): {".accbook.reference"},
}
UNKNOWN = {
    "get": "unresolved-get", "eval": "unresolved-eval", "value": "unresolved-value", "system": "unresolved-system",
    "apply": "unresolved-apply-or-index", "peer": "unresolved-peer",
    "destination": "unresolved-update-target", "indirect": "unresolved-indirect-operation",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def git(repo, *args, env=None):
    return subprocess.check_output(["git", "-C", repo, *args], env=env)


def synthetic_repository(repo):
    shutil.copytree(HERE / "project", repo)
    git(repo, "init", "-q", "--object-format=sha1")
    git(repo, "-c", "core.autocrlf=false", "add", ".")
    env = dict(os.environ, GIT_AUTHOR_DATE="2000-01-01T00:00:00Z", GIT_COMMITTER_DATE="2000-01-01T00:00:00Z",
               GIT_AUTHOR_NAME="Atlas fixtures", GIT_COMMITTER_NAME="Atlas fixtures",
               GIT_AUTHOR_EMAIL="fixtures@invalid", GIT_COMMITTER_EMAIL="fixtures@invalid")
    git(repo, "-c", "commit.gpgSign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "Static acceptance fixture", env=env)
    return git(repo, "rev-parse", "HEAD").decode().strip()


def verify_inputs(public, manifest, digest):
    frozen_bytes = (HERE / manifest).read_bytes()
    if sha(frozen_bytes) != digest:
        raise ValueError("The pre-run freeze manifest changed")
    frozen = json.loads(frozen_bytes)
    for path, digest in frozen["local_files_sha256"].items():
        if sha((HERE / path).read_bytes()) != digest:
            raise ValueError("Frozen local input differs: " + path)
    if public:
        for path, digest in frozen["public_files_sha256"].items():
            if sha(git(public, "show", frozen["public_commit"] + ":" + path)) != digest:
                raise ValueError("Frozen public Git blob differs: " + path)
    return frozen


def native_oracle(executable, directory):
    directory.mkdir()
    for path in ("book.q", "feed.q", "gateway.q"):
        shutil.copy(HERE / "project" / path, directory)
    result = subprocess.run([executable, str(HERE / "oracle.q"), "-q"], cwd=directory,
                            input="", text=True, capture_output=True, timeout=30)
    if result.returncode or "Atlas native acceptance oracle passed" not in result.stdout.splitlines():
        raise RuntimeError("Native fixture oracle did not pass:\n" + result.stdout + result.stderr)
    return "18 assertions passed"


def named_writes(facts, ops):
    names = {f["target"] for f in facts if f["kind"] in NAMED}
    names.update(op["destination"]["name"] for op in ops if op["effect"] == "named-write")
    return names


def score(question, report, definitions):
    path, owner, n = question["path"], question["owner"], question["line"]
    probe, expected = question["probe"], question["answer"]
    function = definitions.get((path, owner))
    if not function or not function["line"] <= n <= function["end_line"]:
        function = next((row for row in report.get("guarded_bindings", []) if row["path"] == path and
                         row["name"] == owner and row["kind"] == "function" and row["guards"] and
                         row["line"] <= n <= row["end_line"]), function)
    if probe == "withheld":
        withheld = [d["message"] for d in report["diagnostics"] if d["path"] == path and "withheld" in d["message"].lower()]
        if function:
            return "wrong", "the valid prefix was presented as indexed"
        return ("correct", withheld) if withheld else ("missed", "no withholding diagnostic")
    if probe == "duplicate":
        repeated = [d["message"] for d in report["diagnostics"] if d["path"] == path and
                    d["message"].startswith(owner + " is defined repeatedly")]
        if repeated:
            return "correct", repeated
        if function:
            return ("correct" if function["ambiguous"] else "wrong"), function["ambiguous"]
        return "missed", "no repeated-binding diagnostic"
    if not function or not function["line"] <= n <= function["end_line"]:
        exclusion = [d["message"] for d in report["diagnostics"] if d["path"] == path and "withheld" in d["message"].lower()]
        return ("explicitly_unresolved", exclusion) if exclusion else ("missed", "no callable at the anchor")
    facts = [f for f in function["facts"] if f["line"] == n]
    ops = [op for op in function["lineage"] if op["line"] <= n <= op["end_line"]]
    columns = [c for op in ops for c in op["columns"]]
    names = sorted(named_writes(facts, ops))
    pairs = [(f["kind"], f["target"]) for f in facts]
    if probe == "process":
        found = function["processes"]
        return ("correct" if expected in found else "wrong" if found else "missed"), found
    if probe in {"write-set", "no-named-write"}:
        if names == expected:
            return "correct", names
        if set(names) - set(expected):
            return "wrong", names
        reasons = [f for f in pairs if f[0] in {"unresolved-update-target", "unresolved-indirect-operation"}]
        return ("explicitly_unresolved", reasons) if reasons else ("missed", names)
    if probe == "effect":
        observed = sorted({op["effect"] for op in ops})
        if expected in observed:
            return "correct", observed
        if "binding-dependent" in observed:
            return "explicitly_unresolved", observed
        return ("wrong" if observed else "missed"), observed
    if probe == "columns":
        role, output, *inputs = expected
        # P05 asks which source field a bare exec projects. Its q result is a value.
        relevant = [sorted(c["inputs"]) for c in columns if c["role"] == role and
                    (c["output"] == output or c.get("result_kind") == "exec-value" and c["expression"] == output)]
        if sorted(inputs) in relevant:
            return "correct", relevant
        if any(set(r) - set(inputs) for r in relevant):
            return "wrong", relevant
        reasons = [msg for op in ops for msg in op["unknown"] if "unresolved" in msg.lower() or "schema" in msg.lower()]
        return ("explicitly_unresolved", reasons) if reasons else ("missed", relevant)
    if probe in {"call", "no-call"}:
        matches = [f for f in pairs if f[0] in CALLS and f[1] == expected]
        if probe == "no-call":
            return ("wrong" if matches else "correct"), matches
        return ("correct" if matches else "missed"), matches
    if probe in {"file-read", "file-write"}:
        matches = [f for f in pairs if f[0] in {probe, probe + "-by-name", probe + "-literal"} and
                   f[1].lstrip("`:") == expected]
        if matches:
            return "correct", matches
        if names:
            return "wrong", names
        reasons = [f for f in pairs if f[0] in {"unresolved-update-target", "unresolved-get"}]
        return ("explicitly_unresolved", reasons) if reasons else ("missed", [])
    if probe == "unknown":
        kind, _, target = expected.partition(":")
        matches = [f for f in pairs if f[0] == UNKNOWN[kind] and (not target or f[1] == target)]
        if matches:
            return "correct", matches
        return ("wrong" if kind == "destination" and names else "missed"), (names or pairs)
    if probe == "relative":
        matches = [f["target"] for f in facts if f["target"] == expected and f.get("resolution") == "invocation-namespace"]
        if matches:
            return "correct", sorted(set(matches))
        return ("wrong" if names else "missed"), names
    if probe == "method":
        followed = [t for k, t in pairs if k == "possible-async-ipc"]
        return ("correct" if expected in followed else "wrong" if followed else "missed"), followed
    if probe == "local-input":
        found = [i for op in ops for i in op["inputs"] if i["name"] == expected]
        if any(i["kind"] == "argument-or-local" for i in found):
            return "correct", found
        return ("wrong" if found else "missed"), found
    if probe == "join-keys":
        keys = sorted({i.rsplit(".", 1)[-1] for c in columns if c["role"] == "join-key" for i in c["inputs"]})
        if keys == sorted(expected):
            return "correct", keys
        reasons = [msg for op in ops for msg in op["unknown"] if "keys are computed" in msg]
        return ("explicitly_unresolved", reasons) if reasons else ("wrong" if keys else "missed", keys)
    if probe == "project":
        projection = function.get("projection") or {}
        if projection.get("target") == expected and len(projection.get("remaining", [])) == 1:
            return "correct", projection
        return ("explicitly_unresolved" if projection else "missed"), projection
    if probe == "table-index":
        if any(f in {("index-table-binding", expected), ("table-index", expected)} for f in pairs):
            return "correct", pairs
        if ("call-candidate", expected) in pairs:
            return "wrong", pairs
        if any(f[1] == expected and (f[0].startswith("unresolved") or f[0] == "application-candidate") for f in pairs):
            return "explicitly_unresolved", pairs
        return "missed", pairs
    if probe == "virtual-index":
        relevant = [c for c in columns if c["output"] == expected]
        if any(c["inputs"] for c in relevant):
            return "wrong", [c["inputs"] for c in relevant]
        notes = [msg for op in ops for msg in op["unknown"] if "virtual" in msg]
        return ("correct" if relevant and notes else "missed"), notes
    raise ValueError("Unimplemented question type: " + probe)


def survey(atlas, repo, revision, name, questions):
    report = json.loads(subprocess.check_output([atlas, "explore", "--repo", repo, "--ref", revision]))
    functions = {(f["path"], f["name"]): f for f in report["functions"]}
    records = []
    for q in questions:
        status, observed = score(q, report, functions)
        records.append(dict(id=q["id"], status=status, evidence=observed))
    family = {}
    totals = Counter()
    expected_unknowns = Counter()
    for q, row in zip(questions, records):
        status = row["status"]
        counts = family.setdefault(q["family"], dict.fromkeys(STATUSES, 0))
        counts[status] += 1
        totals[status] += 1
        if q["expected_uncertainty"]:
            expected_unknowns[status] += 1
    unexpected_writes = []
    if name == "synthetic":
        for (path, owner), fn in functions.items():
            lines = {f["line"] for f in fn["facts"]} | {op["line"] for op in fn["lineage"]}
            for n in sorted(lines):
                actual = named_writes([f for f in fn["facts"] if f["line"] == n],
                                      [op for op in fn["lineage"] if op["line"] == n])
                for extra in sorted(actual - SYNTHETIC_WRITES.get((owner, n), set())):
                    unexpected_writes.append(dict(path=path, owner=owner, line=n, target=extra))
    else:
        for q, row in zip(questions, records):
            if q["probe"] in {"write-set", "no-named-write", "relative"} and row["status"] == "wrong":
                expected = q["answer"] if isinstance(q["answer"], list) else [q["answer"]]
                for extra in set(row["evidence"]) - set(expected):
                    unexpected_writes.append(dict(path=q["path"], owner=q["owner"], line=q["line"], target=extra))
    return dict(corpus=name, revision=report["revision"], analyzer=report["analyzer"],
                q_files=report["file_count"], excluded_files=[s["path"] for s in report["scripts"] if not s["indexed"]],
                **({"source_coverage": report["source_coverage"]} if report.get("source_coverage", {}).get("prefix_indexed") else {}),
                by_construct=family, totals={k: totals[k] for k in STATUSES},
                expected_uncertainty={k: expected_unknowns[k] for k in STATUSES},
                false_named_writes=unexpected_writes, answers=records)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    scope = p.add_mutually_exclusive_group(required=True)
    scope.add_argument("--finance", type=Path, help="Local Git repository containing the frozen public commit")
    scope.add_argument("--kx-samples", type=Path, help="Local Git repository for the later, independent public cases")
    scope.add_argument("--synthetic-only", action="store_true")
    p.add_argument("--atlas", type=Path, default=ATLAS)
    p.add_argument("--native-q", help="Optional q executable to run the 18 native synthetic assertions")
    p.add_argument("--strict", action="store_true", help="Also fail for any wrong, unresolved or missed known answer")
    p.add_argument("--output", type=Path)
    args = p.parse_args()
    if args.kx_samples and args.native_q:
        p.error("--native-q applies to the synthetic fixtures; the independent public batch is always source-only")
    prefix = "followup-" if args.kx_samples else ""
    digest = FOLLOWUP_SHA256 if args.kx_samples else FREEZE_SHA256
    frozen = verify_inputs(args.kx_samples or args.finance, prefix + "freeze.json", digest)
    question_file = prefix + "expectations.json"
    questions = json.loads((HERE / question_file).read_bytes())
    with TemporaryDirectory(prefix="atlas-acceptance-") as tmp:
        stage = Path(tmp)
        if args.kx_samples:
            sources = [("kx-samples", args.kx_samples.resolve(), frozen["public_commit"])]
        else:
            repo = stage / "project"
            sources = [("synthetic", repo, synthetic_repository(repo))]
            if args.finance:
                sources.append(("finance", args.finance.resolve(), frozen["public_commit"]))
        runs = [survey(args.atlas.resolve(), source, revision, name, [q for q in questions if q["corpus"] == name])
                for name, source, revision in sources]
        native = native_oracle(args.native_q, stage / "native") if args.native_q else "not requested"
    output = dict(freeze_sha256=digest, expectations_sha256=frozen["local_files_sha256"][question_file],
                  native_oracle=native, results=runs)
    encoded = json.dumps(output, sort_keys=True, indent=2) + "\n"
    if args.output:
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded, end="")
    return int(any(r["false_named_writes"] or args.strict and any(r["totals"][k] for k in STATUSES[1:]) for r in runs))


if __name__ == "__main__":
    raise SystemExit(main())
