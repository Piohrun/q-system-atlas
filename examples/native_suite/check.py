#!/usr/bin/env python3
"""Qualify Atlas's own synthetic q language fixtures on an explicitly supplied q runtime."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
# Each fixture prints this sentinel only after its assertions. It is independent of q's exit status.
CASES = {
    "attributes": "4 synthetic grouped-attribute checks passed",
    "iterator_lineage": "14 iterator lineage and startup checks passed",
    "lineage": "9 q lineage and grammar checks passed",
    "local_lineage": "6 native local SELECT checks passed",
    "named_projection": "4 native named-projection checks passed",
    "projections": "6 projection and iterator checks passed",
    "q_names": "6 native identifier, join and scope checks passed",
    "q_timing": "3 native timing-command checks passed",
    "qsql_labels": "13 native qSQL output label checks passed",
    "qsql_scope": "8 native scope and guard checks passed",
    "startup_sites": "15 native startup, trap, table-value, projection and view checks passed",
}
VERSION = b'-1 "ATLAS_VERSION ",string .z.K;\n-1 "ATLAS_RELEASE ",string .z.k;\n-1 "ATLAS_OS ",string .z.o;\nexit 0\n'


def worker(exe, args, stdin):
    with TemporaryDirectory(prefix="atlas-native-case-") as cwd:
        return subprocess.run([exe, *args, "-q"], cwd=cwd, input=stdin, capture_output=True, timeout=30)


def completed(result, sentinel):
    lines = [s for s in result.stdout.splitlines() if s.strip()]
    return (result.returncode == 0 and not result.stderr.strip() and bool(lines)
            and lines[-1] == sentinel and lines.count(sentinel) == 1)


def qualify(command):
    found = shutil.which(command)
    if not found:
        raise ValueError(f"Cannot locate q executable {command!r}")
    exe = Path(found).absolute()
    capture = worker(exe, [], VERSION)
    metadata = {}
    for line in capture.stdout.splitlines():
        k, _, value = line.partition(b" ")
        if k in (b"ATLAS_VERSION", b"ATLAS_RELEASE", b"ATLAS_OS") and value:
            metadata[k[6:].decode().lower()] = value.decode()
    if capture.returncode or capture.stderr.strip() or metadata.keys() != {"version", "release", "os"}:
        raise ValueError("The supplied runtime did not complete the .z.K, .z.k and .z.o identity probe")
    cases = []
    for name, message in CASES.items():
        path = ROOT / "tests/fixtures" / (name + ".q")
        result = worker(exe, [str(path)], b"")
        passed = completed(result, message.encode())
        row = dict(fixture=str(path.relative_to(ROOT)), source_sha256=sha256(path.read_bytes()).hexdigest(),
                   checks=int(message.split()[0]), expected_final_line=message, passed=passed, exit_code=result.returncode)
        if not passed:
            row["diagnostics"] = (result.stderr + result.stdout)[-2000:].decode(errors="replace")
        cases.append(row)
    return dict(runtime=metadata, cases=cases, passed=all(c["passed"] for c in cases),
                verified_checks=sum(c["checks"] for c in cases if c["passed"]))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--q", action="append", metavar="EXE", help="Installed q runtime. Repeat to check different builds.")
    args = cli.parse_args()
    try:
        runs = [qualify(command) for command in args.q or ["q"]]
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        cli.exit(2, str(error) + "\n")
    print(json.dumps(dict(schema_version=1, runs=runs), indent=2, sort_keys=True))
    return 0 if all(r["passed"] for r in runs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
