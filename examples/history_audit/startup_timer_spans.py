"""Verify extra startup timer facts included by the review's timer source panel."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from qualify_derived import canonical, coords, digest, HEADS, LENGTHS, load_auditor


def checked_span(lines, row, max_line):
    a, x, b, y = coords(row)
    if not (1 <= a <= b <= max_line and 1 <= x <= len(lines[a-1])+1 and
            1 <= y <= len(lines[b-1])+1 and (a,x) < (b,y)):
        raise ValueError(f"Range outside the original script prefix: {a},{x},{b},{y}")
    return (lines[a-1][x-1:y-1] if a == b else b"\n".join([lines[a-1][x-1:], *lines[a:b-1], lines[b-1][:y-1]]))


def facts(raw, parsed):
    from atlas.timers import LABELS
    lines = raw.split(b"\n")
    last = parsed.get("partial_source", {}).get("terminator_line", len(lines))
    found = []
    for stmt in parsed.get("top_level", []):
        for f in stmt.get("startup_facts", []):
            if f["kind"] not in LABELS:
                continue
            excerpt = checked_span(lines, f, last).decode()
            guards = []
            for guard in f.get("guards", []):
                source = checked_span(lines, guard, last).decode()
                # Truncated guard display text is deliberately shorter than its original range.
                if not guard.get("truncated") and source != guard["expression"]:
                    raise ValueError(f"Guard source excerpt differs: {source!r} / {guard['expression']!r}")
                guards.append([*coords(guard), digest(source.encode())])
            found.append(dict(kind=f["kind"], target=f["target"], span=coords(f), text=excerpt, guards=guards))
    return found


def run(args):
    load_auditor(args.atlas.resolve())
    from atlas.analyze import analyze_file
    from atlas.repository import blob_reader, entries, git, source_skip_reason
    from atlas.workspace import grammar
    head = HEADS[args.corpus]
    revisions = list(reversed(git(args.repo, "rev-list", "--first-parent", head).decode().splitlines()))
    if len(revisions) != LENGTHS[args.corpus]:
        raise ValueError("Incomplete corpus")
    cache, first_examples, per_revision, total = {}, {}, [], Counter()
    with grammar() as library, blob_reader(args.repo) as read:
        for rev in revisions:
            rows = []
            for entry in entries(args.repo, rev):
                if not entry.path.endswith(".q") or source_skip_reason(entry):
                    continue
                oid = entry.oid
                if oid not in cache:
                    raw = read(oid)
                    parsed = analyze_file(raw, library)
                    cache[oid] = facts(raw, parsed)
                seen = cache[oid]
                if seen:
                    rows.append([entry.path, oid, digest(canonical(seen))])
                    for f in seen:
                        total["startup_sites"] += 1
                        total["guarded_startup_sites"] += bool(f["guards"])
                        total["enclosing_guard_occurrences"] += len(f["guards"])
                    if rev == head:
                        first_examples[entry.path] = dict(blob=oid, facts=seen)
            per_revision.append([rev, digest(canonical(sorted(rows)))])
    return dict(corpus=args.corpus, head=head, first_parent_revisions=len(revisions),
                unique_q_blobs_parsed=len(cache), unique_q_blobs_with_startup_timer_sites=sum(map(bool,cache.values())),
                file_revision_totals=dict(total), head_examples=first_examples,
                per_revision=per_revision, per_revision_sha256=digest(canonical(per_revision)),
                driver_sha256=sha256(Path(__file__).read_bytes()).hexdigest())


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--atlas", required=True, type=Path)
    p.add_argument("--repo", required=True, type=Path)
    p.add_argument("--corpus", required=True, choices=HEADS)
    args=p.parse_args()
    print(json.dumps(run(args),sort_keys=True,indent=2))
