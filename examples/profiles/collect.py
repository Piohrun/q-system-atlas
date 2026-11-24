#!/usr/bin/env python3
"""Repeat the trusted native repricing replay in alternating revision order."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

HERE = Path(__file__).resolve().parent
REPLAY = HERE.parent / "replay"
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(REPLAY))
from capture import capture
from atlas.demo import create_demo
from atlas.runtime import validate_trace


def collect(destination, q, blocks):
    workload = (HERE / "workload.json").read_bytes()
    descriptor = json.loads(workload)
    for path, expected in descriptor["harness_sha256"].items():
        if hashlib.sha256((REPLAY / path).read_bytes()).hexdigest() != expected:
            raise ValueError(f"Replay harness differs from the workload descriptor: {path}")
    executable = shutil.which(q)
    if not executable:
        raise ValueError("The native capture requires a locally licensed q executable")
    if blocks < 1:
        raise ValueError("The number of blocks must be positive")
    destination = destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ValueError(f"Choose a new capture directory: {destination}")
    batch = uuid4().hex
    with TemporaryDirectory(dir=destination.parent) as temp:
        root = Path(temp)
        repo = root / "system"
        revisions = dict(zip(("base", "head"), create_demo(repo, system=True)))
        stage = root / "runs"
        stage.mkdir()
        for block in range(1, blocks + 1):
            order = ("base", "head") if block % 2 else ("head", "base")
            for side in order:
                name = f"{side}-{block:02}"
                with TemporaryDirectory(dir=root) as run:
                    doc = capture(repo, revisions[side], executable, Path(run), True, f"{batch}-{name}")
                doc["workload_sha256"] = hashlib.sha256(workload).hexdigest()
                checked = validate_trace(doc, revisions[side], repo=repo)
                kinds = [event["kind"] for event in doc["events"]]
                if (checked["limitations"] or len(checked["deliveries"]) != 1
                        or kinds != ["subscribe", "filter", "send", "receive", "insert", "call"]
                        or doc["scenario"] != descriptor["scenario"] or len(checked["profiles"]) != 1):
                    raise ValueError(f"Unexpected execution in native capture {name}")
                (stage / (name + ".json")).write_text(json.dumps(doc, indent=2, sort_keys=True) + "\n")
        stage.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--q", default="q")
    parser.add_argument("--blocks", type=int, default=6, help="One fresh base and one fresh head run per block")
    args = parser.parse_args()
    collect(args.out, args.q, args.blocks)
