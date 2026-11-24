"""Compare every staged historical q blob's complete-text/prefix decision and verify the changed spans."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.analyze import analyze_file
from atlas.index import source_coverage
from atlas.repository import blob_reader, decode_q_source, entries, source_skip_reason
from atlas.script_text import read_q_text
from atlas.workspace import grammar, snapshot


# Each string is an original synthetic script fragment. A controlled q error after
# the fragment would be visible both before and after the footer's undecodable byte.
NATIVE_CONTROLS = [
    ("column-zero terminator", b"\\\n", True, True),
    ("terminator with horizontal whitespace", b"\\ \t\n", True, True),
    ("CRLF terminator", b"\\\r\n", True, True),
    ("block closes then script ends", b"/\n ignored }\n\\\n\\\n", True, True),
    ("quoted delimiters and line comment", b's:"[" / }\n\\\n', True, True),
    ("balanced multiline lambda", b'f:{[x]\n x+1}\n\\\n', True, True),
    ("single-line K assignment then q terminator", b"k)xx:$[0;4;+/1 2 3]\nif[xx<>6;'\"value mismatch\"];\n\\\n", True, True),
    ("K continuation remains withheld", b"k)xs:1 2\n 3\n\\\n", True, False),
    ("unfinished K assignment", b"k)xs:$[1;\n\\\n", False, False),
    ("first backslash closes a block", b"/\nignored\n\\\n", False, False),
    ("indented backslash", b" \\\n", False, False),
    ("terminator inside unfinished lambda", b"f:{[x]\n\\\n", False, False),
    ("undecodable byte before terminator", b"\xb7\n\\\n", False, False),
    ("unsupported system command before delimiter", b"\\p\n\\\n", True, False),
    ("unclosed block comment", b"/\n", True, False),
]


def controls(executable):
    results = []
    with TemporaryDirectory(prefix="atlas-synthetic-prefix-") as tmp:
        for name, fragment, expected_q, expected_atlas in NATIVE_CONTROLS:
            marker = b'-1 "ATLAS-PREFIX ",string[.z.K]," ",string .z.k;\n'
            raw = marker + fragment + b'-1 "FOOTER-EVALUATED";\ninvalid\xb7footer\n'
            text, info = read_q_text(raw)
            row = dict(name=name, expected_script_loaded=expected_q, expected_prefix=expected_atlas,
                       readable_prefix=text is not None and info is not None)
            if executable:
                file = Path(tmp, "control.q")
                file.write_bytes(raw)
                run = subprocess.run([executable, file, "-q"], cwd=tmp, input=b"", capture_output=True, timeout=12)
                version = re.search(rb"(?m)^ATLAS-PREFIX ([0-9.]+ [0-9.]+)$", run.stdout)
                if not version:
                    raise ValueError("Native q did not reach the synthetic marker. Check the optional q executable and its license.")
                row.update(native_version=version[1].decode(), native_script_loaded=run.returncode == 0,
                           footer_reached=b'FOOTER-EVALUATED' in run.stdout)
                if row['native_script_loaded'] != expected_q or (expected_q and row['footer_reached']):
                    raise ValueError(f"Unexpected native q outcome for {name}: {row}")
            if row['readable_prefix'] != expected_atlas:
                raise ValueError(f"Unexpected prefix boundary for {name}: {row}")
            results.append(row)
    return results


def corpus(name, repo, library):
    old = json.loads(gzip.decompress(Path(__file__).with_name(name + "-first-parent.json.gz").read_bytes()))
    rows, counts = {}, Counter()
    with blob_reader(repo) as read:
        for revision in old["revisions"]:
            for e in entries(repo, revision["revision"]):
                if not e.path.endswith(".q"):
                    continue
                if source_skip_reason(e):
                    counts["skipped_by_mode_or_size"] += 1
                    continue
                if e.oid not in rows:
                    raw = read(e.oid)
                    whole = decode_q_source(raw)
                    text, partial = read_q_text(raw)
                    row = dict(classification="whole text" if whole is not None else
                               "terminated prefix" if partial else "unreadable", file_revisions=0)
                    if whole is not None:
                        if text != whole or partial or text.encode() != raw:
                            raise ValueError(f"Previously readable full script changed: {e.oid}")
                    elif partial:
                        result = analyze_file(raw, library)
                        prefix = raw[:partial["parsed_bytes"]]
                        if result["withheld"] or text.encode() != prefix or digest(prefix) != partial["parsed_sha256"]:
                            raise ValueError(f"Incorrect prefix or excluded definition: {e.oid}")
                        lines = prefix.split(b"\n")
                        for d in result["definitions"]:
                            first = sum(len(line)+1 for line in lines[:d["line"]-1]) + d["column"]-1
                            last = sum(len(line)+1 for line in lines[:d["end_line"]-1]) + d["end_column"]-1
                            if raw[first:last] != d["source"].encode() or last > len(prefix):
                                raise ValueError(f"Source span disagrees with raw Git blob: {e.oid}")
                        row.update(blob=e.oid, path=e.path, definitions_verified=len(result["definitions"]), **partial)
                    elif text is not None:
                        raise ValueError(f"Invalid bytes yielded no boundary metadata: {e.oid}")
                    rows[e.oid] = row
                outcome = rows[e.oid]
                if outcome["classification"] == "terminated prefix" and e.path not in revision["withheld"]:
                    raise ValueError(f"Unexpected disagreement with archived coverage: {e.path}")
                outcome["file_revisions"] += 1
                counts[outcome["classification"]] += 1
    snap = snapshot(repo, old["head"])
    return dict(corpus=name, head=old["head"], first_parent_revisions=len(old["revisions"]),
                file_revisions=dict(counts), unique_blobs=dict(Counter(r["classification"] for r in rows.values())),
                head_coverage=source_coverage(snap), head_partial_sources=snap.partial_sources,
                changed_blobs=[r for _,r in sorted(rows.items()) if r["classification"]=="terminated prefix"])


def digest(b):
    return sha256(b).hexdigest()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--torq", type=Path, required=True)
    cli.add_argument("--kx-samples", type=Path, required=True)
    cli.add_argument("--native-q", type=Path, help="Optional q for locally authored controls only")
    args = cli.parse_args()
    results = controls(args.native_q.resolve() if args.native_q else None)
    with grammar() as library:
        reports = [corpus("torq", args.torq, library), corpus("kx", args.kx_samples, library)]
    # The fixture records the reader and grammar used for the acceptance decision.
    # Other unrelated Atlas modules can change the versioned blob-cache rule key.
    files = ["atlas/script_text.py", "atlas/analyze.py", "vendor/q-grammar/src/parser.c", "vendor/q-grammar/src/scanner.c"]
    document = dict(controls=results, corpora=reports,
                    implementation_sha256={f:digest((ROOT/f).read_bytes()) for f in files})
    print(json.dumps(document, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
