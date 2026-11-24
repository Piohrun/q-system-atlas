"""Run the archived deterministic q semantic regressions against an installed Atlas and local public Git objects."""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import subprocess
import sys


EXAMPLES = Path(__file__).resolve().parents[1]
PUBLIC = ("finance", "kx_samples", "torq", "tick", "orderbook")


def commands(paths):
    return [
        ("static-finance", "acceptance_static/check.py", ["--finance",paths["finance"],"--strict"]),
        ("static-kx", "acceptance_static/check.py", ["--kx-samples",paths["kx_samples"],"--strict"]),
        ("schema", "acceptance_static/check_schema.py", ["--finance",paths["finance"],"--kx-samples",paths["kx_samples"],"--torq",paths["torq"],"--strict"]),
        ("mutations", "write_matrix/check.py", []),
        ("qsql-output", "qsql_outputs/check.py", ["--strict"]),
        ("join-fields", "acceptance_joins/check.py", ["--torq",paths["torq"],"--kx-samples",paths["kx_samples"],"--require-correct"]),
        ("dotted-fields", "acceptance_dotted/check.py", ["--kx-samples",paths["kx_samples"],"--require-correct"]),
        ("amendments", "amend_sites/public.py", ["--torq",paths["torq"],"--tick",paths["tick"],"--kdb",paths["kx_samples"],"--orderbook",paths["orderbook"]]),
    ]


def summarize(name, result):
    if name in ("static-finance", "static-kx"):
        totals = Counter()
        for survey in result["results"]:
            totals.update(survey["totals"])
        return dict(totals=totals, false_named_writes=sum(len(s["false_named_writes"]) for s in result["results"]))
    if name == "mutations":
        return {key:result[key] for key in ("frozen_sites","supplementary_controls")}
    if name == "qsql-output":
        return dict(queries=result["queries"], mismatches=result["mismatch_count"])
    if name == "amendments":
        return dict(public_cases=len(result["cases"]), protocol_sha256=result["protocol_sha256"])
    return dict(totals=result["totals"])


def check(paths, out):
    out.mkdir()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("PYTHONOPTIMIZE", None)
    checks = []
    rules = set()
    for name, driver, args in commands(paths):
        print("Checking " + name, file=sys.stderr, flush=True)
        # Keep the original checker output, including partial results for a failing case.
        proc = subprocess.run([sys.executable, EXAMPLES/driver, *args], cwd=EXAMPLES.parent,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
        row = dict(name=name, driver=driver, exit_code=proc.returncode,
                   stdout_sha256=sha256(proc.stdout).hexdigest(), passed=False)
        try:
            report = json.loads(proc.stdout)
            (out/(name+".json")).write_bytes(proc.stdout)
            row["result"] = summarize(name, report)
            analyzers = [result["analyzer"] for result in report.get("results", []) if "analyzer" in result]
            if "analyzer" in report:
                analyzers.append(report["analyzer"])
            rules.update(a["rules_sha256"] for a in analyzers)
            row["passed"] = proc.returncode == 0
        except (KeyError, ValueError, TypeError) as error:
            row["report_error"] = str(error)
            (out/(name+".stdout")).write_bytes(proc.stdout)
        if proc.stderr:
            (out/(name+".stderr")).write_bytes(proc.stderr)
        checks.append(row)
    passed = len(rules) == 1 and all(row["passed"] for row in checks)
    record = dict(kind="atlas-offline-semantic-regression", schema_version=1, passed=passed,
                  python=platform.python_version(), rules_sha256=sorted(rules), checks=checks,
                  coverage="Regression checks using staged public Git objects and previously recorded native labels.")
    payload = json.dumps(record, indent=2, sort_keys=True) + "\n"
    (out/"summary.json").write_text(payload, encoding="utf-8")
    print(payload, end="")
    return 0 if passed else 1


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in PUBLIC:
        cli.add_argument("--"+name.replace("_","-"), type=Path, required=True, help="Local staged Git repository.")
    cli.add_argument("--out", type=Path, required=True, help="New directory for the checkers' full results and summary.")
    args = cli.parse_args()
    try:
        raise SystemExit(check({name:getattr(args,name).resolve() for name in PUBLIC}, args.out.resolve()))
    except OSError as error:
        cli.exit(2, str(error)+"\n")
