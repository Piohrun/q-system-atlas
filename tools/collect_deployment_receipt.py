#!/usr/bin/env python3
"""Turn a supervisor's launch/reload events and active-instance checkpoint into an Atlas receipt."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas.cli import canonical, write_file
from atlas.deployment_receipt import _hex
from atlas.evidence import _object, _rows, artifact_receipt
from atlas.release_inputs import label, repo_path
from atlas.repository import AtlasError


def _instance(row):
    process, instance = row.get("process"), row.get("instance")
    if not label(process) or not label(instance):
        raise AtlasError("Each supervisor record needs a process and instance.")
    return process, instance


def _sequence(row):
    seq = row.get("sequence")
    if type(seq) is not int or seq < 1:
        raise AtlasError("Each supervisor record needs a positive sequence.")
    return seq


def collect(raw):
    doc = _object(json.loads(raw), "supervisor export")
    if (doc.get("kind") != "atlas-supervisor-export" or type(doc.get("schema_version")) is not int
            or doc["schema_version"] != 1 or not label(doc.get("captured_at"))):
        raise AtlasError("Expected atlas-supervisor-export version 1 with captured_at.")
    checkpoints = {}
    for row in _rows(doc.get("active"), "active process instances"):
        key = _instance(row)
        if key in checkpoints:
            raise AtlasError("Duplicate instance in active checkpoint.")
        checkpoints[key] = _sequence(row)
    events = {}
    for row in _rows(doc.get("events"), "supervisor events"):
        key, seq = _instance(row), _sequence(row)
        kind = row.get("kind")
        if kind == "launch":
            if key in events or seq != 1 or not _hex(row.get("build_revision"), (40, 64)) or not _hex(row.get("release_sha256"), (64,)):
                raise AtlasError("A launch needs sequence 1, a unique instance, a full revision and a release fingerprint.")
            events[key] = dict(last=seq, complete=True, build=row["build_revision"], digest=row["release_sha256"], reloads=[])
        elif kind == "reload":
            event = events.get(key)
            if (not event or seq <= event["last"] or not repo_path(row.get("path"))
                    or not _hex(row.get("sha256"), (64,))):
                raise AtlasError("A reload needs a recorded launch, increasing sequence, file path and digest.")
            event["complete"] &= seq == event["last"] + 1
            event["last"] = seq
            event["reloads"].append(dict(path=row["path"], sha256=row["sha256"]))
        else:
            raise AtlasError("Unexpected supervisor event kind.")
    instances = []
    for (process, instance), final in sorted(checkpoints.items()):
        event = events.get((process, instance))
        if not event or event["last"] > final:
            raise AtlasError("Active checkpoint disagrees with that instance's launch or reload events.")
        instances.append(dict(process=process, instance=instance, build_revision=event["build"],
                              release_sha256=event["digest"], reloads=event["reloads"],
                              reload_history_complete=event["complete"] and event["last"] == final))
    if not instances:
        raise AtlasError("The supervisor export contains no active instances.")
    return dict(schema_version=1, kind="atlas-deployment-receipt", captured_at=doc["captured_at"],
                supervisor_export=artifact_receipt(raw), instances=instances)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.out.resolve() == args.export.resolve():
            raise AtlasError("Use separate paths for the supervisor export and receipt.")
        write_file(args.out, canonical(collect(args.export.read_bytes())))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"collect_deployment_receipt: {exc}\n")


if __name__ == "__main__":
    main()
