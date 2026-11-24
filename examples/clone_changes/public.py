"""Verify an asymmetric TorQ change and the coordinated end-of-day edit against staged Git objects."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.clone_changes import BLOCK, compare
from atlas.duplicate_blocks import find_duplicate_blocks
from atlas.workspace import snapshots

ASYMMETRIC = "a3badfbf3596032eb1d911121f223952327dbdd2"
TOGETHER = "2d09f34aac48ce33f9a9e026ae8e36759902ce98"
OWNERS = {".wdb.merge", ".replay.merge"}


def qualify(repo, cache):
    base, head = snapshots(repo, [ASYMMETRIC + "^1", ASYMMETRIC], cache)
    old, new = (find_duplicate_blocks(s) for s in (base, head))

    def contains(g):
        return OWNERS.issubset({m["name"] for m in g["members"]})

    def relevant(g):
        return contains(g) and any(
            "setting attributes" in m["source"] and "getextrapartitiontype" in m["source"]
            for m in g["members"]
        )

    before = [g for g in old["groups"] if relevant(g)]
    after = [g for g in new["groups"] if relevant(g)]
    if not before or after or any(r["search_limits"] or r["omitted_groups"] for r in (old, new)):
        raise ValueError("Unexpected standalone block coverage at the pinned TorQ revisions")
    found = [
        g
        for g in compare(base, head, {})["groups"]
        if g["method"] == BLOCK
        and set(m["name"] for m in g["members"]) == OWNERS
        and g["change"] == "formerly shared"
    ]
    if len(found) != 2:
        raise ValueError("Expected the two overlapping three-statement windows")

    def witness(g):
        return dict(
            method=g["method"],
            change=g["change"],
            fingerprint=g["fingerprint"],
            head_fingerprint=g["head_fingerprint"],
            members=[
                dict(
                    path=m["path"],
                    name=m["name"],
                    disposition=m["disposition"],
                    **{
                        s: dict(
                            blob=m[s]["blob"],
                            ranges=[
                                {k: r[k] for k in ("kind", "line", "column", "end_line", "end_column")}
                                for r in m[s]["ranges"]
                            ],
                        )
                        for s in ("base", "head")
                    },
                )
                for m in g["members"]
            ],
        )

    for g in found:
        by_name = {m["name"]: m for m in g["members"]}
        assert by_name[".replay.merge"]["base"]["blob"] == by_name[".replay.merge"]["head"]["blob"]
        assert by_name[".wdb.merge"]["head"]["ranges"][0]["kind"] == "containing definition only"
    other_base, other_head = snapshots(repo, [TOGETHER + "^1", TOGETHER], cache)
    coordinated = [
        g
        for g in compare(other_base, other_head, {})["groups"]
        if g["change"] == "edited together"
        and {m["name"] for m in g["members"]} == {".dqe.writedownengine", ".u.end"}
    ]
    assert len(coordinated) == 1
    return dict(
        asymmetric=dict(
            base=base.revision,
            head=head.revision,
            groups=[witness(g) for g in found],
            standalone_matches=dict(base=[g["fingerprint"] for g in before], head=[]),
        ),
        coordinated=dict(
            base=other_base.revision, head=other_head.revision, groups=[witness(coordinated[0])]
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    args = parser.parse_args()
    print(json.dumps(qualify(args.repo, args.cache), sort_keys=True, indent=2))
