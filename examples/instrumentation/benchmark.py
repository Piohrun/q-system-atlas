#!/usr/bin/env python3
"""Compare a q workload with no recording, retained spans and saturated recording."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
from statistics import median
import subprocess
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
MODES = ("plain", "retain", "capped")


def benchmark(q, counts, blocks):
    rows, versions = [], set()
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        files = {name: (HERE / name).read_bytes() for name in ("probe.q", "benchmark.q")}
        for name, data in files.items():
            (directory / name).write_bytes(data)
        for calls in counts:
            for block in range(blocks):
                offset = block % len(MODES)
                for mode in MODES[offset:] + MODES[:offset]:
                    cmd = [q, "benchmark.q", str(calls), mode, "-q"]
                    result = subprocess.run(cmd, cwd=tmp, capture_output=True, stdin=subprocess.DEVNULL,
                                            env={**os.environ, "QUDSPATH": ""}, timeout=60)
                    if result.returncode or result.stderr:
                        raise RuntimeError(f"Native benchmark failed: {result.stderr.decode(errors='replace')}")
                    raw, version = result.stdout.decode().splitlines()
                    row = json.loads(raw)
                    expected = 0 if mode == "plain" else min(2 * calls, 64 if mode == "capped" else 2 * calls)
                    if row["mode"] != mode or row["calls"] != calls or row["retained"] != expected:
                        raise RuntimeError("Native run emitted inconsistent benchmark counts")
                    if row["work_ns"] < 0 or row["encode_ns"] < 0:
                        raise RuntimeError("Wall clock moved backwards during benchmark")
                    rows.append(dict(row, block=block + 1))
                    versions.add(version)
    if len(versions) != 1:
        raise RuntimeError("The q version changed during this benchmark")
    summary = []
    for calls in counts:
        for mode in MODES:
            same = [r for r in rows if (r["calls"], r["mode"]) == (calls, mode)]
            summary.append(dict(calls=calls, mode=mode, retained=same[0]["retained"], dropped=same[0]["dropped"],
                                median_work_ns=median(r["work_ns"] for r in same),
                                median_encode_ns=median(r["encode_ns"] for r in same)))
    return dict(schema_version=1, runtime=versions.pop(), platform=platform.system(), machine=platform.machine(),
                source_sha256={name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
                clock="q .z.p wall clock", values_per_call=128, warmup_calls=100, blocks=blocks,
                runs=rows, summary=summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    parser.add_argument("--calls", type=int, nargs="+", default=[100, 1000, 5000])
    parser.add_argument("--blocks", type=int, default=6)
    args = parser.parse_args()
    if not 1 <= args.blocks <= 100 or any(not 1 <= n <= 50000 for n in args.calls) or len(set(args.calls)) != len(args.calls):
        parser.error("Use 1–100 blocks and distinct call counts between 1 and 50,000")
    print(json.dumps(benchmark(args.q, args.calls, args.blocks), indent=2, sort_keys=True))
