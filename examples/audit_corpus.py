"""Summarize a locally available committed q corpus without executing the indexed project."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas.explore import build_explorer
from atlas.lineage import collect_lineage
from atlas.workspace import snapshot


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("repo", type=Path)
    cli.add_argument("--ref", required=True)
    cli.add_argument("--cache", type=Path)
    args = cli.parse_args()
    snap = snapshot(args.repo, args.ref, args.cache)
    lineage = collect_lineage(snap)["operations"]
    project = build_explorer(snap)
    from atlas.index import source_coverage
    counts = dict(revision=snap.revision, q_files=len(snap.blobs), source_coverage=source_coverage(snap),
                  partial_sources=snap.partial_sources,
                  withheld_files=sorted(snap.unavailable), named_definitions=len(snap.definitions),
                  source_diagnostics=len(snap.diagnostics), lineage_operations=len(lineage),
                  operations_with_limits=sum(bool(op["unknown"]) for op in lineage),
                  top_level_operations=sum(op["function"] == "<top level>" for op in lineage),
                  possible_application_sites=sum(len(d["calls"]) for d in project["functions"]),
                  script_load_or_system_sites=sum(len(s["loads"]) for s in project["scripts"]))
    print(json.dumps(counts, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
