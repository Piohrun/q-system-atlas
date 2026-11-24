"""Check and time revision-specific evidence in a copied, read-only SQLite database."""
import argparse
from collections import defaultdict
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import socket
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.cli import canonical
from atlas.repository import git, resolve
from examples.bench_review import checked, file_record, measure

PROTOCOL = Path(__file__).with_name("protocol.json")


def digest(path):
    with path.open("rb") as stream:
        value = sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
        return value.hexdigest()


def verify(case, result, oid):
    sites = result["sites"]["rows"]
    rels = result["relationships"]
    for k in ("entities", "sites"):
        if "expected_" + k in case:
            checked(result[k]["total"] == case["expected_" + k], f"{case['id']} {k}")
    if "expected_source" in case:
        defs = [s for s in sites if s["rule"] == "named q definition"]
        checked(len(defs) == 1 and (defs[0]["excerpt"], defs[0]["path"], defs[0]["line"], defs[0]["blob"]) ==
                (case["expected_source"], case["path"], 1, oid), "Wrong source cited for old or new predicate")
    if "expected_steps" in case:
        steps = sorted((s["detail"]["ordinal"], s["path"], s["line"]) for s in sites if s["basis"] == "source")
        checked(steps == [(i, *step) for i, step in enumerate(case["expected_steps"], 1)], "Wrong tour sources")
    if "expected_members" in case:
        checked(rels["total"] == case["expected_members"] and len(rels["rows"]) == case["limit"]
                and all(r["role"] == "declares function membership" for r in rels["rows"]), "Wrong capability page")


def trial(i, scratch, atlas, source, plan, expected, log):
    path = scratch / "source.git"
    subprocess.run(["git", "clone", "--quiet", "--bare", "--no-hardlinks", source, path], check=True)
    db = scratch / "index.sqlite"
    result = scratch / "result.json"
    command = [sys.executable, atlas / "qatlas"]
    common = ["--project", plan["project"]]
    usage = measure([*command, "index", *common, "--repo", path, "--ref", plan["base"], "--ref", plan["head"],
                     "--cache", scratch / "cache.sqlite", "--store", db], result)
    indexed = json.loads(result.read_bytes())["indexed"]
    checked({r["revision"] for r in indexed} == {plan["base"], plan["head"]}, "Wrong snapshots")
    log.append(dict(task="build", repetition=i, output=file_record(result), **usage))
    original = digest(db)
    analyst = scratch / "analyst"
    analyst.mkdir()
    copy = analyst / "evidence.sqlite"
    shutil.copyfile(db, copy)
    copy.chmod(0o400)
    size = copy.stat().st_size
    db.unlink()
    shutil.rmtree(path)
    env = {k:v for k,v in os.environ.items() if not k.startswith(("PYTHON","QATLAS_","GIT_"))}
    env.update(PATH="", PYTHONDONTWRITEBYTECODE="1")
    for case in plan["lookups"]:
        revision = plan[case["revision"]]
        args = [*command, "evidence", case["target"], *common, "--store", copy, "--revision", revision, "--format", "json"]
        for (field, opt) in (("scope", "--process"), ("limit", "--limit"), ("offset", "--offset")):
            if field in case:
                args.extend((opt, str(case[field])))
        usage = measure(args, result, cwd=analyst, env=env)
        data = json.loads(result.read_bytes())
        checked(data["revision"] == revision and data["project"] == plan["project"], "Wrong data identity")
        verify(case, data, expected.get(case["id"]))
        log.append(dict(task=case["id"], repetition=i, output=file_record(result), **usage))
    checked(list(analyst.iterdir()) == [copy] and digest(copy) == original, "Analyst database changed")
    return dict(bytes=size, sha256=original, rules=sorted({r["rules"] for r in indexed}))


def run(atlas, repo):
    plan = json.loads(PROTOCOL.read_bytes())
    checked(platform.system() == "Linux" and Path(os.environ["QATLAS_PARSER_DIR"]).is_absolute(),
            "Use Linux and set an absolute prepared parser path")
    devices = sorted(name for _, name in socket.if_nameindex())
    checked(devices == ["lo"], "Run in a fresh network namespace (loopback only)")
    commit = resolve(atlas, "HEAD")
    checked(not git(atlas, "status", "--porcelain").strip(), "Measure a clean Atlas checkout")
    expected = {}
    for case in plan["lookups"]:
        if "path" in case:
            expected[case["id"]] = git(repo, "rev-parse", plan[case["revision"]] + ":" + case["path"]).decode().strip()
    samples, stores = [], []
    for i in range(1, plan["repetitions"] + 1):
        with TemporaryDirectory() as work:
            stores.append(trial(i, Path(work), atlas, repo, plan, expected, samples))
    tasks = defaultdict(list)
    for sample in samples:
        tasks[sample["task"]].append(sample)
    medians = {k: median(s["seconds"] for s in v) for k, v in tasks.items()}
    failures = []
    for k, rows in tasks.items():
        if medians[k] > plan["median_build_seconds" if k == "build" else "median_query_seconds"]:
            failures.append(k + " elapsed")
        if max(s["peak_rss_kib"] for s in rows) > 1024 * plan["max_process_rss_mib"]:
            failures.append(k + " RSS")
        if len({s["output"]["sha256"] for s in rows}) != 1:
            failures.append(k + " output stability")
    if max(s["bytes"] for s in stores) > 1024**2 * plan["max_database_mib"]:
        failures.append("database size")
    return dict(atlas=commit, protocol=file_record(PROTOCOL), corpus={k:plan[k] for k in ("base","head")},
                python=platform.python_version(), machine=platform.machine(), network_devices=devices,
                samples=samples, stores=stores, median_seconds=medians, failures=failures)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--atlas", type=Path, required=True)
    cli.add_argument("--repo", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    args = cli.parse_args()
    result = run(args.atlas.resolve(), args.repo.resolve())
    with args.output.open("x", encoding="utf-8") as out:
        out.write(canonical(result))
    sys.exit(bool(result["failures"]))
