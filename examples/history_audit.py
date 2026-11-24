"""Check source anchors and revision isolation throughout a staged first-parent q history."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atlas.lineage import collect_lineage
from atlas.repository import git, resolve
from atlas.review import unresolved_sites
from atlas.workspace import iter_snapshots


def checksum(data):
    return sha256(json.dumps(data, separators=(",", ":"), sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def byte_span(lines, row):
    begin, end = row["line"] - 1, row["end_line"] - 1
    left, right = row["column"] - 1, row["end_column"] - 1
    if not (0 <= begin <= end < len(lines) and 0 <= left <= len(lines[begin]) and 0 <= right <= len(lines[end])):
        raise ValueError(f"Source span is outside the Git file: {row['line']}:{row['column']}")
    if end == begin:
        if right < left:
            raise ValueError("Reversed source span")
        return lines[begin][left:right].decode()
    return b"\n".join([lines[begin][left:], *lines[begin+1:end], lines[end][:right]]).decode()


def inspect(snap):
    fields = {}
    counts = dict(files=len(snap.blobs), parse_withheld=len(snap.unavailable), functions=len(snap.definitions),
                  declarations=0, query_sites=0, unresolved=0)
    encoded = {path: [line.encode() for line in values] for path, values in snap.source_lines.items() if path not in snap.unreadable}
    defs = []
    for (path, name), item in sorted(snap.definitions.items()):
        if byte_span(encoded[path], item) != item["source"]:
            raise ValueError(f"{snap.revision}:{path} {name}: definition excerpt differs from its original source range")
        defs.append(item)
    for path, shape_list in snap.table_shapes.items():
        for shape in shape_list:
            if not byte_span(encoded[path], shape):
                raise ValueError(f"{snap.revision}:{path}: empty table literal span")
            counts["declarations"] += 1
            for col in shape["columns"]:
                if not byte_span(encoded[path], col):
                    raise ValueError(f"{snap.revision}:{path}: empty column span")
    queries = collect_lineage(snap)["operations"]
    for op in queries:
        text = byte_span(encoded[op["path"]], op)
        if not text:
            raise ValueError(f"{snap.revision}:{op['path']}: empty query span")
    gaps = unresolved_sites(snap, "head")
    counts.update(query_sites=len(queries), unresolved=len(gaps))
    for label, rows in (("files", snap.blobs), ("definitions", defs), ("startup", snap.top_level),
                        ("load_contexts", snap.load_contexts), ("schemas", snap.table_shapes), ("queries", queries),
                        ("unresolved", gaps), ("diagnostics", snap.diagnostics)):
        fields[label] = checksum(rows)
    from atlas.index import source_coverage
    counts["prefix_indexed"] = source_coverage(snap)["prefix_indexed"]
    if snap.partial_sources:
        fields["partial_sources"] = checksum(snap.partial_sources)
    return dict(digest=checksum(fields), counts=counts, withheld=sorted(snap.unavailable),
                partial_sources=sorted(snap.partial_sources))


def audit(repo, ref, last, progress=False):
    head = resolve(repo, ref)
    limit = ["--max-count=" + str(last)] if last is not None else []
    revisions = list(reversed(git(repo, "rev-list", "--first-parent", *limit, head).decode().splitlines()))
    rows = {}
    spot = sorted({revisions[0], revisions[len(revisions)//2], revisions[-1]})
    with TemporaryDirectory(prefix="atlas-history-audit-") as tmp:
        cache = Path(tmp) / "grammar.sqlite"
        for phase, sequence, disk in (("forward", revisions, cache), ("reverse", list(reversed(revisions)), cache),
                                     ("fresh", spot, None)):
            # Fresh spot checks start a new parser session for each selected revision.
            batches = [[rev] for rev in sequence] if phase == "fresh" else [sequence]
            seen = 0
            for batch in batches:
                for snap in iter_snapshots(repo, batch, disk):
                    row = inspect(snap)
                    before = rows.setdefault(snap.revision, row)
                    if before != row:
                        raise ValueError(f"Revision evidence changed during {phase}: {snap.revision}")
                    seen += 1
                    if progress and (seen == 1 or seen % 50 == 0 or seen == len(sequence)):
                        print(f"{phase}: {seen}/{len(sequence)}", file=sys.stderr, flush=True)
    totals, exclusions = Counter(), Counter()
    for row in rows.values():
        totals.update(row["counts"])
        exclusions.update(row["withheld"])
    return dict(schema_version=1, head=head, first=revisions[0], first_parent_revisions=len(revisions),
                analyzer=snap.analyzer, fresh_rechecks=spot, totals_across_revisions=dict(totals),
                revisions_with_withheld_input=sum(bool(row["withheld"]) for row in rows.values()),
                excluded_paths=dict(sorted(exclusions.items())),
                inventory_digest=checksum([(rev, rows[rev]["digest"]) for rev in revisions]),
                revisions=[dict(revision=rev, **rows[rev]) for rev in revisions])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--last", type=int, help="Check only this many first-parent revisions")
    parser.add_argument("--progress", action="store_true")
    args = parser.parse_args()
    if args.last is not None and args.last < 1:
        parser.error("--last must be positive")
    print(json.dumps(audit(args.repo, args.ref, args.last, args.progress), sort_keys=True, indent=2))
