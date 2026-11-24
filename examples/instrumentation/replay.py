#!/usr/bin/env python3
"""Capture a real two-worker pipe delivery and a nested repricing call."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import create_demo
from atlas.import_trace import build_capture
from atlas.repository import git
from atlas.runtime import validate_trace
from atlas.runtime_view import render_runtime_document


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def record(stage, q, run_id):
    _, revision = create_demo(stage / "app", system=True)
    pricing = git(stage / "app", "cat-file", "blob", revision + ":src/pricing.q")
    if digest(pricing) != "cebb32e6b8e2f8fb31b20a00a5dd175e4a15e609b26e8f06c0421dfde6949f55":
        raise ValueError("The replay expects the synthetic head pricing blob")
    (stage / "pricing.q").write_bytes(pricing)
    sources = [dict(id="pricing", path="src/pricing.q", scope="revision", sha256=digest(pricing))]
    sites = {}
    labels = {"probe": (), "publisher": ("publishBegin", "publishEnd", "sent"),
              "consumer": ("consumeBegin", "consumeEnd", "priceBegin", "priceEnd", "received")}
    for role, names in labels.items():
        src = HERE / (role + ".q")
        shutil.copyfile(src, stage / src.name)
        sources.append(dict(id=role, path="examples/instrumentation/" + src.name, scope="harness",
                            sha256=digest(src.read_bytes())))
        for name in names:
            line, = [n for n, text in enumerate(src.read_text().splitlines(), 1) if "`" + name + ";" in text]
            sites[name] = dict(source=role, line=line)
    sites["priceBegin"]["implementation"] = dict(source="pricing", line=1)
    env = {**os.environ, "QUDSPATH": ""}
    with subprocess.Popen([q, "publisher.q", "-q"], cwd=stage, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env) as sender:
        try:
            consumer = subprocess.run([q, "consumer.q", "-q"], cwd=stage, stdin=sender.stdout,
                                      capture_output=True, timeout=15, env=env)
        finally:
            sender.stdout.close()
            try:
                sender.wait(timeout=5)
            except subprocess.TimeoutExpired:
                sender.kill()
                sender.wait()
        err = sender.stderr.read() + consumer.stderr
        if sender.returncode or consumer.returncode or err or not consumer.stdout.startswith(b"q "):
            raise RuntimeError(f"Native pipe replay failed ({sender.returncode}, {consumer.returncode}): {err!r}")
    streams = [dict(id="feed-1", label="Publisher", log="publisher.jsonl"),
               dict(id="book-1", label="Order book", log="consumer.jsonl")]
    manifest = dict(schema_version=1, revision=revision, run_id=run_id, producer="Atlas buffered probe v1",
                    scenario="Publish one synthetic price and reprice the book", runtime=consumer.stdout.decode().strip(),
                    sources=sources, sites=sites, streams=streams)
    write_json(stage / "manifest.json", manifest)
    capture = build_capture(stage / "manifest.json", stage / "app", revision)
    view = validate_trace(capture, revision, repo=stage / "app")
    if len(view["deliveries"]) != 1 or len(view["spans"]) != 3 or view["limitations"]:
        raise RuntimeError("Replay is missing a delivery or one of its three completed calls")
    write_json(stage / "trace.json", capture)
    (stage / "trace.html").write_text(render_runtime_document(view), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    parser.add_argument("--out", required=True, type=Path, help="New capture directory")
    parser.add_argument("--run-id", default="buffered-pipe-example")
    args = parser.parse_args()
    out = args.out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        parser.error("Use a new output directory")
    with TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)
        record(stage, args.q, args.run_id)
        bundle = stage / "capture"
        bundle.mkdir()
        for name in ("publisher.jsonl", "consumer.jsonl", "manifest.json", "trace.json", "trace.html"):
            (stage / name).rename(bundle / name)
        bundle.rename(out)
    print(out / "trace.html")


if __name__ == "__main__":
    main()
