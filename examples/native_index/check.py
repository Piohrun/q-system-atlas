#!/usr/bin/env python3
"""Compare Atlas's named-function index with q's own parser on one committed revision.

q groups each script into statements, parses them and compiles their lambdas. Nothing
in the reviewed project is evaluated. The comparison answers two questions per file:
does Atlas index the names q binds to a lambda, and does each function carry a fact for
every indexed function that q lists among the lambda's globals.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.index import APPLICATION_KINDS  # noqa: E402
from atlas.repository import blob_reader  # noqa: E402
from atlas.workspace import snapshot  # noqa: E402

# A disagreement of these kinds is a defect in the index or a construct this check should learn.
DEFECTS = ("lambda q binds, absent from the index", "indexed definition q does not bind",
           "indexed function q references, no fact")


def native_rows(q, repo, snap):
    """Run the oracle over the committed bytes of every q file. Return rows and a status per path."""
    rows, status = defaultdict(list), {}
    with TemporaryDirectory(prefix="atlas-native-index-") as tmp, blob_reader(repo) as read:
        tree = Path(tmp) / "tree"
        names = {}
        for number, path in enumerate(sorted(snap.blobs)):
            if path in snap.unreadable:
                continue
            # A flat, numbered copy keeps project paths away from the q command line and loader.
            target = tree / f"{number}.q"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(read(snap.blobs[path]))
            names[str(target)] = path
        listing, out = Path(tmp) / "files.txt", Path(tmp) / "rows.jsonl"
        listing.write_text("".join(name + "\n" for name in names), encoding="utf-8")
        subprocess.run([q, str(HERE / "oracle.q"), str(listing), str(out), "-q"], stdin=subprocess.DEVNULL,
                       check=True, timeout=1800, cwd=tmp)
        for line in out.read_text(encoding="utf-8", errors="replace").splitlines():
            row = json.loads(line)
            path = names[row.pop("file")]
            if "name" in row:
                rows[path].append(row)
            else:
                status[path] = row
    return rows, status


def compare(snap, rows, status):
    """Return counts and examples. `rows` holds the oracle's lambda rows for each path."""
    defined = set(snap.groups)
    totals, samples = Counter(), defaultdict(list)

    def note(kind, text):
        totals[kind] += 1
        samples[kind].append(text)

    for path in sorted(snap.blobs):
        state = status.get(path)
        if path in snap.unavailable or path in snap.partial_sources:
            totals["files the index withheld or read in part"] += 1
            continue
        if state is None or "error" in state or state.get("unparsed"):
            totals["files q did not parse in full"] += 1
            continue
        totals["files compared"] += 1
        counts = Counter(row["name"] for row in rows.get(path, ()))
        single = {row["name"]: row for row in rows.get(path, ()) if counts[row["name"]] == 1}
        indexed = {name: d for (p, name), d in snap.definitions.items() if p == path}
        repeated = {name for (p, name) in snap.duplicates if p == path}
        for name in sorted(single.keys() - indexed.keys() - repeated):
            note(DEFECTS[0], f'{path}:{single[name]["line"]} {name}')
        for name in sorted(indexed.keys() - counts.keys()):
            definition = indexed[name]
            first = definition["source"].splitlines()[0][:80]
            kind = "indexed projection or other callable" if definition.get("projection") else DEFECTS[1]
            note(kind, f'{path}:{definition["line"]} {name} :: {first}')
        for name in sorted(single.keys() & indexed.keys()):
            totals["functions compared"] += 1
            row, definition = single[name], indexed[name]
            if row["line"] != definition["line"]:
                # q reports the first line of the statement. An indented definition continues the one before.
                note("definition inside a longer statement", f'{path} {name} statement {row["line"]}, name {definition["line"]}')
            targets = {fact["target"] for fact in definition["facts"]}
            for item in definition.get("construction_inputs", []):
                targets.update(fact["target"] for fact in item["facts"])
            referenced = (set(row["globals"]) & defined) - {name}
            totals["references to indexed functions"] += len(referenced)
            for missing in sorted(referenced - targets):
                note(DEFECTS[2], f'{path}:{definition["line"]} {name} -> {missing}')
            applied = {fact["target"] for fact in definition["facts"] if fact["kind"] in APPLICATION_KINDS}
            for extra in sorted((applied & defined) - set(row["globals"]) - {name}):
                # q compiles a qSQL template to data, so a function named in one is no global of the lambda.
                note("application q holds as query data", f'{path}:{definition["line"]} {name} -> {extra}')
    return dict(totals), {kind: items for kind, items in samples.items()}


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--repo", type=Path, required=True, help="Local Git repository to index.")
    cli.add_argument("--ref", default="HEAD")
    cli.add_argument("--native-q", required=True, help="q executable. It parses the committed text and evaluates none of it.")
    cli.add_argument("--cache", type=Path)
    cli.add_argument("--examples", type=int, default=20, help="Examples to print for each kind of difference.")
    cli.add_argument("--output", type=Path, help="Write counts and every example as JSON.")
    cli.add_argument("--strict", action="store_true", help="Exit 1 for a missing or unmatched definition or reference.")
    args = cli.parse_args()
    repo = args.repo.resolve()
    snap = snapshot(repo, args.ref, args.cache)
    rows, status = native_rows(args.native_q, repo, snap)
    totals, samples = compare(snap, rows, status)
    result = dict(schema_version=1, revision=snap.revision, analyzer=snap.analyzer, tracked_q_files=len(snap.blobs),
                  counts=totals, differences=samples)
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(dict(revision=snap.revision, tracked_q_files=len(snap.blobs), **totals), indent=2))
    for kind, items in samples.items():
        print(f"\n{kind} ({len(items)})")
        for item in items[:args.examples]:
            print("  " + item)
    return 1 if args.strict and any(totals.get(kind) for kind in DEFECTS) else 0


if __name__ == "__main__":
    raise SystemExit(main())
