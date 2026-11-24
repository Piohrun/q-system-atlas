"""Verify retained historical receipts without access to a parser, Git or either test host."""
import argparse
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path


def digest(obj):
    return sha256(json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def verify(summary, compressed):
    if sha256(compressed).hexdigest() != summary["compressed_rows_sha256"]:
        raise ValueError("Compressed evidence digest differs")
    rows = json.loads(gzip.decompress(compressed))
    checks = summary["checks"]
    if not rows or not len(rows) == summary["matching_per_revision_rows"] == checks["first_parent_revisions"]:
        raise ValueError("Wrong revision count")
    if digest(rows) != summary["revision_rows_sha256"]:
        raise ValueError("Canonical evidence rows differ")
    if rows[0]["revision"] != checks["first"] or rows[-1]["revision"] != checks["head"]:
        raise ValueError("History endpoints differ")
    phases = {}
    totals = Counter()
    for raw in rows:
        evidence = dict(raw)
        rev = evidence.pop("revision")
        if rev in phases:
            raise ValueError("Duplicate revision")
        phases[rev] = digest(evidence)
        totals.update(evidence["counts"])
    if dict(totals) != checks["totals"]:
        raise ValueError("Totals disagree with retained rows")
    if digest([(r["revision"], r["digest"]) for r in rows]) != checks["inventory_digest"]:
        raise ValueError("Ordinary audit digest disagrees with retained rows")
    fresh = {rows[i]["revision"] for i in (0, len(rows)//2, -1)}
    if sorted(fresh) != checks["fresh"]:
        raise ValueError("Fresh check selection differs")
    for phase, keys in (("forward", phases), ("reverse", phases), ("fresh", fresh)):
        expected = dict(count=len(keys), sorted_sha256=digest(sorted((k, phases[k]) for k in keys)))
        if expected != checks["phases"][phase]:
            raise ValueError(f"Traversal digest differs in {phase}")
    return f'{checks["corpus"]}: verified {len(rows)} retained rows and {len(fresh)} fresh checks'


def verify_timers(summary, primary_rows, timer_summary, timer_rows):
    corpus = summary["checks"]["corpus"]
    supplement = timer_summary[corpus]
    if sha256(timer_rows).hexdigest() != supplement["compressed_rows_sha256"]:
        raise ValueError("Compressed startup timer evidence differs")
    pairs = json.loads(gzip.decompress(timer_rows))
    if digest(pairs) != supplement["per_revision_sha256"]:
        raise ValueError("Canonical startup timer evidence differs")
    revisions = [r["revision"] for r in json.loads(gzip.decompress(primary_rows))]
    if [rev for rev, _ in pairs] != revisions or supplement["head"] != revisions[-1]:
        raise ValueError("Startup timer revisions differ from the main history")
    return f"{corpus}: verified {len(pairs)} startup timer revision digests"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--rows", type=Path, required=True)
    parser.add_argument("--startup-summary", type=Path, help="Supplemental startup timer manifest")
    parser.add_argument("--startup-rows", type=Path, help="Compressed startup timer revision digests")
    args = parser.parse_args()
    if bool(args.startup_summary) != bool(args.startup_rows):
        parser.error("Provide both startup timer files")
    summary = json.loads(args.summary.read_text())
    primary_rows = args.rows.read_bytes()
    print(verify(summary, primary_rows))
    if args.startup_rows:
        print(verify_timers(summary, primary_rows, json.loads(args.startup_summary.read_text()),
                            args.startup_rows.read_bytes()))
