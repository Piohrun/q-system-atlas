#!/usr/bin/env python3
"""Measure cold and warm Atlas indexing and report generation on a staged Git history (Linux)."""
import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atlas import __version__
from atlas.repository import resolve
from atlas.workspace import snapshot


def head_index(repo, head, cache):
    snap = snapshot(Path(repo), head, Path(cache))
    return dict(revision=snap.revision, q_files=len(snap.blobs), definitions=len(snap.definitions),
                withheld=len(snap.unavailable), diagnostics=len(snap.diagnostics), analyzer=snap.analyzer)


def measure(command, output, *, cwd=None, env=None):
    """wait4 returns the resource record for this invocation, independently of preceding runs."""
    with output.open("wb") as stream:
        start = perf_counter()
        with subprocess.Popen(command, stdout=stream, cwd=cwd, env=env) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, command)
        elapsed = perf_counter() - start
    return dict(seconds=round(elapsed, 4), peak_rss_kib=usage.ru_maxrss)


def file_record(path):
    data = path.read_bytes()
    return dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def checked(condition, message):
    if not condition:
        raise ValueError(message)


def bench(repo, base_ref, head_ref, repeats):
    base, head = resolve(repo, base_ref), resolve(repo, head_ref)
    measures = defaultdict(list)
    outputs = {}
    counts = {}
    refs = ["--repo", repo, "--base", base, "--head", head]
    for repeat in range(repeats):
        for task in ("index", "review", "bundle"):
            with TemporaryDirectory(prefix="qatlas-bench-") as tmp:
                directory = Path(tmp)
                cache = directory / "parse.sqlite"
                for phase in ("cold", "warm"):
                    checked(cache.exists() == (phase == "warm"), "Unexpected initial cache state")
                    run_dir = directory / phase
                    run_dir.mkdir()
                    result_path = run_dir / "result.json"
                    if task == "index":
                        cmd = [sys.executable, __file__, "_index", repo, head, cache]
                    elif task == "review":
                        cmd = [ROOT / "qatlas", "review", *refs, "--format", "json", "--html",
                               run_dir / "review.html", "--cache", cache]
                    else:
                        cmd = [ROOT / "qatlas", "bundle", *refs, "--out", run_dir / "bundle", "--cache", cache]
                    usage = measure(cmd, result_path)
                    measures[task].append(dict(repetition=repeat + 1, cache=phase, cache_bytes=cache.stat().st_size, **usage))
                    if task == "index":
                        idx = json.loads(result_path.read_bytes())
                        checked(idx["revision"] == head, "Index selected another revision")
                        counts.update(idx)
                        files = {"inventory.json": file_record(result_path)}
                    elif task == "review":
                        review = json.loads(result_path.read_bytes())
                        checked((review["base"], review["head"]) == (base, head), "Review selected other revisions")
                        counts.update(changed_q_files=len(review["changed_files"]), function_changes=len(review["changes"]),
                                      unresolved_sites=len(review["unresolved_sites"]), base_q_files=review["files"]["base"])
                        files = {"review.json": file_record(result_path), "review.html": file_record(run_dir / "review.html")}
                    else:
                        bundle = run_dir / "bundle"
                        files = {p.relative_to(bundle).as_posix(): file_record(p) for p in sorted(bundle.rglob("*")) if p.is_file()}
                        project = json.loads((bundle / "data/system.json").read_bytes())
                        checked(project["revision"] == head and project["file_count"] == counts["q_files"]
                                and len(project["functions"]) == counts["definitions"], "Explorer and head index differ")
                        checked(files["data/review.json"] == outputs["review"]["review.json"], "Bundled review differs from standalone review")
                        for item in project["related"]:
                            checked(item["href"] in files, f"Missing related document {item['href']}")
                        checked("index.html" in files, "Bundle missing index.html")
                    checked(outputs.setdefault(task, files) == files, f"{task} differs across cache modes or repetitions")
    environment = dict(system=platform.system(), machine=platform.machine(), python=platform.python_version(),
                       git=subprocess.check_output(["git", "--version"], text=True).strip(),
                       sqlite=sqlite3.sqlite_version, atlas=__version__,
                       non_loopback_interfaces=sum(name != "lo" for _, name in socket.if_nameindex()),
                       parser_mode="prepared" if "QATLAS_PARSER_DIR" in os.environ else "compiled")
    return dict(base=base, head=head, environment=environment, counts=counts, measurements=measures, outputs=outputs)


if __name__ == "__main__":
    if sys.argv[1:2] == ["_index"]:
        print(json.dumps(head_index(*sys.argv[2:]), sort_keys=True))
    else:
        cli = argparse.ArgumentParser(description=__doc__)
        cli.add_argument("--repo", type=Path, required=True)
        cli.add_argument("--base", required=True)
        cli.add_argument("--head", required=True)
        cli.add_argument("--repeats", type=int, default=3)
        args = cli.parse_args()
        if sys.platform != "linux" or args.repeats < 1:
            cli.error("Use Linux and at least one repetition")
        print(json.dumps(bench(args.repo.resolve(), args.base, args.head, args.repeats), sort_keys=True, indent=2))
