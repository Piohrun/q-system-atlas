"""Check historical parser exclusions against immutable Git bytes and original synthetic q controls."""
import argparse
from collections import defaultdict
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.analyze import analyze_file
from atlas.repository import decode_q_source, git
from atlas.script_text import read_q_text
from atlas.workspace import grammar, rule_key


# Only these locally authored snippets are passed to the optional q process.
# Defining the synthetic lambdas checks the native script loader without calling their bodies.
CONTROLS = {
    "timer missing closing brace": (False, "repeat:{[enabled]\n if[enabled;1];\n\n// another definition\nother:{x+2}"),
    "timer complete before comment": (True, "repeat:{[enabled]\n if[enabled;1];\n 3}\n\n// another definition\nother:{x+2}"),
    "loader mixed indentation": (False, "loadrow:{[flag]\n n:1;\n\n// choose a value\nif[flag;n:2]\n\n// finish\n n:n+1\n n}"),
    "loader indented commands": (True, "loadrow:{[flag]\n n:1;\n\n // choose a value\n if[flag;n:2];\n\n // finish\n n:n+1;\n n}"),
    "flush-left comment, indented live command": (True, "collect:{[flag]\n n:1;\n// comment\n if[flag;n:2];\n n}"),
    "indented comment, flush-left live command": (False, "collect:{[flag]\n n:1;\n // comment\nif[flag;n:2];\n n}"),
    "indented source without explicit separators": (True, "collect:{[flag]\n n:1;\n if[flag;n:2]\n n:n+1\n n}"),
    "EOF before closing brace": (False, "check:{[a;b]\n ok:a~b;\n (ok;a)"),
    "complete at EOF": (True, "check:{[a;b]\n ok:a~b;\n (ok;a)}"),
    "appended partial expression": (False, "convert:{[x]count x}\nmode:1;\nl(a;b)]}[x;y]];\n count t}"),
    "clean expression ending": (True, "convert:{[x]count x}\nmode:1;"),
    "appended partial string": (False, 'labels:("one";"two")\nprinter:{labels}\nwords demo(+)" ;\n "again";\n )'),
    "clean string list ending": (True, 'labels:("one";"two")\nprinter:{labels}'),
}


def native(code, executable, cwd):
    script = Path(cwd, "synthetic.q")
    script.write_text(code + '\n-1 "ATLAS-PARSE-OK ",string[.z.K]," ",string .z.k;\nexit 0\n', encoding="utf-8")
    proc = subprocess.run([executable, script, "-q"], cwd=cwd, input=b"", capture_output=True, timeout=12)
    marker = re.search(rb"^ATLAS-PARSE-OK ([0-9.]+) ([0-9.]+)$", proc.stdout, re.M)
    if proc.returncode == 0 and not marker:
        raise RuntimeError("Native q did not emit the acceptance marker")
    if proc.returncode and not re.search(rb"(?m)^'[0-9.]+T[0-9:.]+ ", proc.stderr):
        raise RuntimeError("Native q failed before providing a q error: " + proc.stderr.decode(errors="replace")[:260])
    return (marker is not None), marker[0].decode().split(" ", 1)[1] if marker else None


def public_rows(corpus, repo, library):
    archive = Path(__file__).with_name(corpus + "-first-parent.json.gz")
    revisions = json.loads(gzip.decompress(archive.read_bytes()))["revisions"]
    blobs = defaultdict(list)
    for index, revision in enumerate(revisions):
        for path in revision["withheld"]:
            oid = git(repo, "rev-parse", revision["revision"] + ":" + path).decode().strip()
            blobs[path, oid].append(index)
    rows = []
    for (path, oid), indices in sorted(blobs.items()):
        raw = git(repo, "cat-file", "blob", oid)
        row = dict(corpus=corpus, path=path, blob=oid, sha256=hashlib.sha256(raw).hexdigest(),
                   file_revisions=len(indices), first=revisions[indices[0]]["revision"], last=revisions[indices[-1]]["revision"])
        if decode_q_source(raw) is None:
            try:
                raw.decode("utf-8")
                invalid_utf8 = False
            except UnicodeDecodeError:
                invalid_utf8 = True
            _, partial = read_q_text(raw)
            row.update(outcome="indexed script prefix" if partial else "outside text contract",
                       invalid_utf8=invalid_utf8, contains_nul=b"\x00" in raw)
            if partial:
                result = analyze_file(raw, library)
                row.update(partial_source=partial, prefix_indexed=not result["withheld"],
                           definitions=len(result["definitions"]))
        else:
            result = analyze_file(raw, library)
            row.update(outcome="grammar recovery" if result["withheld"] else "indexed", diagnostics=result["diagnostics"])
            # The same path can stay withheld with another blob before the repair.
            next_revision = next((r["revision"] for r in revisions[indices[-1] + 1:] if path not in r["withheld"]), None)
            if next_revision:
                after = git(repo, "show", next_revision + ":" + path)
                row.update(next_indexed_revision=next_revision,
                           next_indexed_sha256=hashlib.sha256(after).hexdigest(),
                           next_indexes_now=not analyze_file(after, library)["withheld"])
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--torq", required=True, type=Path)
    parser.add_argument("--kx-samples", required=True, type=Path)
    parser.add_argument("--native-q", type=Path, help="Optional native q executable for the 13 synthetic files")
    args = parser.parse_args()
    controls, versions = [], set()
    with TemporaryDirectory(prefix="qatlas-syntax-") as tmp, grammar() as library:
        for name, (expected, code) in CONTROLS.items():
            result = analyze_file((code + "\n").encode(), library)
            row = dict(name=name, expected_accepted=expected, atlas_accepted=not result["withheld"])
            if args.native_q:
                accepted, version = native(code, args.native_q.resolve(), tmp)
                row["native_accepted"] = accepted
                if version:
                    versions.add(version)
            controls.append(row)
        public = public_rows("torq", args.torq, library) + public_rows("kx", args.kx_samples, library)
    print(json.dumps(dict(rules_sha256=rule_key(), native_versions=sorted(versions), controls=controls,
                          historical_blobs=public), sort_keys=True, indent=2))
    controls_match = all(r["expected_accepted"] == r["atlas_accepted"] == r.get("native_accepted", r["atlas_accepted"])
                         for r in controls)
    historical_match = all(r["outcome"] != "indexed" and r.get("next_indexes_now", True) and r.get("prefix_indexed", True)
                           for r in public)
    return int(not (controls_match and historical_match))


if __name__ == "__main__":
    raise SystemExit(main())
