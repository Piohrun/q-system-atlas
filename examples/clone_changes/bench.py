"""Paired Linux elapsed/RSS comparison of two Atlas builds against the same staged q revision pair."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter


def build_digest(root):
    identity = hashlib.sha256()
    for file in sorted((root / "atlas").glob("*.py")):
        identity.update(file.name.encode() + b"\0" + hashlib.sha256(file.read_bytes()).digest())
    return identity.hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for label in ("control", "candidate", "repo", "parser", "out"):
        p.add_argument("--" + label, type=Path, required=True)
    args = p.parse_args()
    if any(name != "lo" for _, name in socket.if_nameindex()) or args.out.exists():
        p.error("Use a network-disabled namespace and a fresh receipt path")
    builds = {key: getattr(args, key).resolve() for key in ("control", "candidate")}
    repo = args.repo.resolve()
    refs = [
        subprocess.check_output(["git", "-C", repo, "rev-parse", ref], text=True).strip()
        for ref in ("HEAD^", "HEAD")
    ]
    results = []
    with TemporaryDirectory(prefix="atlas-copy-benchmark-") as tmp:
        temp = Path(tmp)
        for iteration, order in enumerate(
            (("control", "candidate"), ("candidate", "control"), ("control", "candidate")), 1
        ):
            for label in order:
                db = temp / f"{label}-{iteration}.sqlite"
                for phase in ("cold", "warm"):
                    output = temp / "report.json"
                    stats = temp / "stats.txt"
                    with output.open("wb") as stream:
                        start = perf_counter()
                        subprocess.run(
                            [
                                "/usr/bin/time",
                                "-f",
                                "%M",
                                "-o",
                                stats,
                                builds[label] / "qatlas",
                                "review",
                                "--repo",
                                repo,
                                "--base",
                                refs[0],
                                "--head",
                                refs[1],
                                "--cache",
                                db,
                                "--format",
                                "json",
                            ],
                            stdout=stream,
                            check=True,
                            env=dict(os.environ, QATLAS_PARSER_DIR=str(args.parser.resolve())),
                        )
                        seconds = perf_counter() - start
                    report = json.loads(output.read_bytes())
                    assert len(report["changed_files"]) == 8 and report["files"]["head"] == 1024
                    results.append(
                        dict(
                            build=label,
                            phase=phase,
                            repeat=iteration,
                            seconds=round(seconds, 4),
                            peak_rss_kib=int(stats.read_text()),
                            report_bytes=output.stat().st_size,
                            report_sha256=hashlib.sha256(output.read_bytes()).hexdigest(),
                            cache_bytes=db.stat().st_size,
                            groups=len(report.get("clone_changes", {}).get("groups", [])),
                        )
                    )
    summary = {}
    for label in builds:
        for phase in ("cold", "warm"):
            rows = [x for x in results if x["build"] == label and x["phase"] == phase]
            assert len({x["report_sha256"] for x in rows}) == 1
            summary[label + " " + phase] = dict(
                median_seconds=statistics.median(x["seconds"] for x in rows),
                max_rss_kib=max(x["peak_rss_kib"] for x in rows),
                bytes=rows[0]["report_bytes"],
            )
    data = dict(
        base=refs[0],
        head=refs[1],
        host=dict(
            machine=platform.machine(),
            kernel=platform.release(),
            python=sys.version.split()[0],
            cpu=next(
                (
                    v.split(":", 1)[1].strip()
                    for v in Path("/proc/cpuinfo").read_text().splitlines()
                    if v.startswith("model name")
                ),
                "unavailable",
            ),
        ),
        build_python_sha256={key: build_digest(v) for key, v in builds.items()},
        results=results,
        summary=summary,
    )
    args.out.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
