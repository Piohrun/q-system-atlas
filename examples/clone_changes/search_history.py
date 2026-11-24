"""Search a specified slice of immutable first-parent TorQ transitions for a retained sibling."""

import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.clone_changes import compare
from atlas.workspace import iter_snapshots


def search(repo, cache, skip, count):
    tip = "e901a32e044f14b7d3b3a6a117119ed8c6b36f99"
    refs = subprocess.check_output(
        ["git", "-C", repo, "rev-list", "--first-parent", f"--skip={skip}", f"--max-count={count + 1}", tip],
        text=True,
    ).splitlines()
    prev = None
    results = []
    for snap in iter_snapshots(repo, refs, cache):
        if prev:
            d = compare(snap, prev, {})
            hits = [
                g
                for g in (d or {}).get("groups", [])
                if any(m["disposition"] == "no longer matches" for m in g["members"])
                and any(m["disposition"] == "sibling source unchanged" for m in g["members"])
            ]
            results.append(dict(base=snap.revision, head=prev.revision, matching_groups=len(hits)))
            if hits:
                break
        prev = snap
    return results


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--cache", type=Path)
    p.add_argument("--skip", type=int, default=0)
    p.add_argument("--count", type=int, default=100)
    args = p.parse_args()
    if args.skip < 0 or not 1 <= args.count <= 530:
        p.error("Use a nonnegative offset and 1–530 transitions")
    print(json.dumps(search(args.repo, args.cache, args.skip, args.count), indent=2))
