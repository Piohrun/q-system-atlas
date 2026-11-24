"""Apply predeclared Linux CI limits to the raw bench_review.py measurements."""
import argparse
import hashlib
import json
import math
from pathlib import Path
from statistics import median


def evaluate(limits, report):
    failures, cells = [], []
    for key in ("base", "head"):
        if report[key] != limits[key]:
            failures.append(f"Unexpected {key} revision")
    environment = report["environment"]
    if environment["system"] != "Linux" or environment["parser_mode"] != "prepared" or environment["non_loopback_interfaces"] != 0:
        failures.append("Expected Linux, a prepared parser and no external network interface")
    for task, thresholds in limits["median_seconds"].items():
        runs = report["measurements"].get(task, [])
        repetitions = {phase: set() for phase in ("cold", "warm")}
        for phase, max_seconds in thresholds.items():
            chosen = [r for r in runs if r["cache"] == phase]
            repeats = [r["repetition"] for r in chosen]
            repetitions[phase] = set(repeats)
            if len(repeats) < limits["minimum_pairs"] or len(repeats) != len(set(repeats)):
                failures.append(f"{task} {phase} requires distinct measured repetitions")
            if not chosen:
                continue
            seconds = [r["seconds"] for r in chosen]
            peaks = [r["peak_rss_kib"] for r in chosen]
            if not all(type(n) in (int, float) and math.isfinite(n) and n > 0 for n in seconds + peaks):
                failures.append(f"{task} {phase} has an invalid timing or memory reading")
                continue
            duration, peak = median(seconds), max(peaks)
            if duration > max_seconds:
                failures.append(f"{task} {phase} exceeds the median time budget")
            if peak > limits["peak_rss_kib"]:
                failures.append(f"{task} {phase} exceeds the peak memory budget")
            cells.append(dict(task=task, cache=phase, measurements=len(seconds), median_seconds=duration,
                              median_seconds_limit=max_seconds, peak_rss_kib=peak, peak_rss_kib_limit=limits["peak_rss_kib"]))
        if repetitions["cold"] != repetitions["warm"]:
            failures.append(f"{task} cold and warm repetitions differ")
    return dict(passed=not failures, failures=failures, cells=cells)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path)
    parser.add_argument("--budget", type=Path, default=Path(__file__).with_name("ci-budget.json"))
    args = parser.parse_args()
    raw_budget, raw_measurements = args.budget.read_bytes(), args.measurements.read_bytes()
    data = evaluate(json.loads(raw_budget), json.loads(raw_measurements))
    data.update(budget_sha256=hashlib.sha256(raw_budget).hexdigest(), measurements_sha256=hashlib.sha256(raw_measurements).hexdigest())
    print(json.dumps(data, sort_keys=True, indent=2))
    raise SystemExit(0 if data["passed"] else 1)
