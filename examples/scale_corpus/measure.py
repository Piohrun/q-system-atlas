"""Qualify the synthetic 1,024-file Atlas workload on an isolated Linux host."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.cli import canonical
from atlas.repository import git, resolve
from atlas.system_demo import publish_directory
from examples.bench_review import file_record, measure
from examples.check_ci_budget import evaluate

BUDGET = Path(__file__).with_name("budget.json")
QUERIES = {".s0000.allow:{": 1, "(neg h)": 128}


def search_runs(atlas, repo, revision, repeats, tmp):
    records = []
    for query, expected in QUERIES.items():
        digest = None
        for i in range(1, repeats+1):
            path = tmp / "search.json"
            usage = measure([atlas / "qatlas", "search", query, "--repo", repo, "--ref", revision,
                             "--format", "json", "--limit", "10"], path)
            output = json.loads(path.read_bytes())
            current = file_record(path)
            if (output["revision"] != revision or output["matching_lines"] != expected or output["skipped"]
                    or len(output["matches"]) != min(10, expected) or output["omitted"] != max(0, expected-10)):
                raise ValueError("Source search differs from the known synthetic corpus.")
            if digest and digest != current:
                raise ValueError("Source search results differ across repeats.")
            digest = current
            records.append(dict(needle=query, matches=expected, repetition=i, output=current, **usage))
    return records


def verdict(budget, raw):
    result = evaluate(budget, raw)
    for k in ("q_files", "definitions", "function_changes", "changed_q_files"):
        if raw["counts"][k] != budget[k]:
            result["failures"].append(f"Incorrect synthetic {k}")
    if raw["counts"]["withheld"] or raw["counts"]["diagnostics"]:
        result["failures"].append("The complete synthetic tree should be available without source diagnostics")
    search = []
    for query, matches in QUERIES.items():
        runs = [r for r in raw["search"] if r["needle"] == query]
        if (len({r["repetition"] for r in runs}) != len(runs) or len(runs) < budget["minimum_pairs"]
                or any(r["matches"] != matches for r in runs)):
            result["failures"].append(f"Insufficient verified search repetitions for {query}")
            continue
        secs = median(r["seconds"] for r in runs)
        peak = max(r["peak_rss_kib"] for r in runs)
        if secs > budget["search_median_seconds"] or peak > budget["peak_rss_kib"]:
            result["failures"].append(f"Search exceeds its resource envelope for {query}")
        search.append(dict(needle=query, median_seconds=secs, peak_rss_kib=peak, repetitions=len(runs)))
    return dict(result, passed=not result["failures"], search=search)


def run(atlas, repo, repeats, out):
    raw_budget = BUDGET.read_bytes()
    budget = json.loads(raw_budget)
    base, head = budget["base"], budget["head"]
    if resolve(repo, "HEAD") != head or resolve(repo, "HEAD~") != base:
        raise ValueError("Use the generated 128-shard fixture at its expected head.")
    if repeats < budget["minimum_pairs"]:
        raise ValueError("Use at least three cold/warm pairs.")
    # The measured commands execute the selected checkout, including its own
    # benchmarking harness. Preserve the code and provenance being measured.
    relevant = ("atlas", "examples/bench_review.py", "qatlas", "vendor/q-grammar")
    if git(atlas, "status", "--porcelain", "--", *relevant).strip():
        raise ValueError("Point --atlas at a clean checkout of the code being measured.")
    argv = [sys.executable, atlas / "examples/bench_review.py", "--repo", repo,
            "--base", base, "--head", head, "--repeats", str(repeats)]
    raw = json.loads(subprocess.check_output(argv))
    with TemporaryDirectory(prefix="qatlas-search-") as tmp:
        raw["search"] = search_runs(atlas, repo, head, repeats, Path(tmp))
    raw["tested_atlas_commit"] = resolve(atlas, "HEAD")
    raw["kernel"] = platform.release()
    models = [line.split(":",1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines() if line.startswith("model name")]
    raw["cpu_model"] = models[0] if models else None
    raw["budget_sha256"] = sha256(raw_budget).hexdigest()
    report = verdict(budget, raw)
    docs = {"measurements.json": canonical(raw), "assessment.json": canonical(report)}
    publish_directory(out, docs)
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--atlas", type=Path, default=ROOT)
    cli.add_argument("--repo", type=Path, required=True)
    cli.add_argument("--repeats", type=int, default=3)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    try:
        assessment = run(args.atlas.resolve(), args.repo.resolve(), args.repeats, args.out)
        print(canonical(assessment), end="")
        sys.exit(0 if assessment["passed"] else 1)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        cli.exit(2, f"scale: {exc}\n")
