"""Compare distributions of independently captured, workload-bound q profiles."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from statistics import median, quantiles

from .repository import AtlasError
from .runtime import validate_trace
from .workspace import snapshots

SIDES = ("base", "head")
MIN_RUNS = 5
METRICS = {"timed-calls": "ns/call", "call-count": "calls/run", "stack-samples": "% of snapshots"}
CONTEXT = ("scenario", "producer", "runtime")


def distribution(values):
    """Give each run equal weight. Inclusive quartiles interpolate between ordered runs."""
    if not values:
        return None
    q1, _, q3 = quantiles(values, n=4, method="inclusive") if len(values) >= 2 else [values[0]] * 3
    return dict(runs=len(values), minimum=min(values), q1=q1, median=median(values), q3=q3, maximum=max(values))


def _measurement(profile):
    if profile["method"] == "stack-samples":
        return 100 * profile["count"] / profile["samples_taken"]
    if profile["method"] == "call-count":
        return profile["count"]
    if profile["count"]:
        return profile["duration_ns"] / profile["count"]
    return None


def _collect_run(file, snap, repo, workload_hash, side, buckets):
    raw = Path(file).read_bytes()
    doc = json.loads(raw)
    trace = validate_trace(doc, snap.revision, repo=repo)
    run_id = trace["run_id"]
    if doc.get("workload_sha256") != workload_hash:
        raise AtlasError(f"{run_id}: workload_sha256 is absent or differs from the supplied workload file")
    sources = {s["id"]: s for s in trace["sources"]}
    processes = {p["id"]: p for p in trace["processes"]}
    for p in trace["profiles"]:
        if any(p.get(k, 0) > 2**63 - 1 for k in ("count", "duration_ns", "interval_ns", "samples_taken")):
            raise AtlasError(f"{run_id}: profile measurements exceed the q long range")
        src = sources[p["source"]]
        fn = snap.definitions.get((src["path"], p["function"]))
        proc = processes[p["process"]]
        reasons = []
        if not src["verified"] or not fn or p["line"] != fn["line"]:
            reasons.append("The reported site does not match a revision-verified named function entry.")
        if fn and (fn.get("reassigned_in_file") or fn.get("conditionally_reassigned")):
            reasons.append("Another assignment in the same file makes the profiled binding uncertain.")
        if not proc["complete"] or proc["missing"] or proc["dropped"]:
            reasons.append("The profiled process has an incomplete event stream.")
        if p["method"] == "timed-calls" and not p["count"]:
            reasons.append("A timed run recorded zero invocations.")
        key = (p["process"], proc["label"], p["function"], src["scope"], src["path"], p["method"], p.get("clock", ""), p.get("interval_ns", 0))
        buckets[key][side].append(dict(run_id=run_id, line=p["line"], sha256=src["sha256"],
                                       count=p["count"], duration_ns=p.get("duration_ns"),
                                       samples_taken=p.get("samples_taken"), value=_measurement(p), limitations=reasons))
    return {**{k: trace[k] for k in (*CONTEXT, "run_id", "limitations")},
            "capture_sha256": hashlib.sha256(raw).hexdigest()}


def _compare_site(key, readings, runs, context_limits):
    process, label, function, scope, path, method, clock, interval = key
    site = dict(process=process, process_label=label, function=function, scope=scope, path=path, method=method, clock=clock or None,
                interval_ns=interval or None, unit=METRICS[method], sides={}, delta=None, middle_halves_overlap=None)
    limits = set(context_limits)
    counts = set()
    for side in SIDES:
        entries = sorted(readings[side], key=lambda r: (r["run_id"], r["line"]))
        ids = [r["run_id"] for r in entries]
        missing = sorted({run["run_id"] for run in runs[side]} - set(ids))
        if missing:
            limits.add(f"{side.title()} has {len(missing)} run(s) without this site, method or clock.")
        if len(set(ids)) < len(ids):
            limits.add(f"{side.title()} has ambiguous profile sites within a run.")
        if len(set(ids)) < MIN_RUNS:
            limits.add(f"{side.title()} has fewer than {MIN_RUNS} distinct runs for this site.")
        values = [r["value"] for r in entries if r["value"] is not None]
        uniform_context = all(len({r[f] for r in runs[side]}) == 1 for f in CONTEXT)
        trustworthy = uniform_context and len(set(ids)) == len(ids) and not any(r["limitations"] for r in entries)
        summary = distribution(values) if trustworthy else None
        outliers = []
        if summary and len(values) >= MIN_RUNS:
            spread = 1.5 * (summary["q3"] - summary["q1"])
            low, high = summary["q1"] - spread, summary["q3"] + spread
            outliers = [r["run_id"] for r in entries if r["value"] is not None and not low <= r["value"] <= high]
        site["sides"][side] = dict(readings=entries, missing_runs=missing, summary=summary, outlier_run_ids=outliers)
        for row in entries:
            limits.update(row["limitations"])
            counts.add(row["samples_taken"] if method == "stack-samples" else row["count"])
    if method == "timed-calls" and len(counts) > 1:
        limits.add("Invocation counts differ across runs.")
    if method == "stack-samples" and len(counts) > 1:
        limits.add("Snapshot counts differ across runs.")
    site["limitations"] = sorted(limits)
    if not limits:
        base, head = (site["sides"][s]["summary"] for s in SIDES)
        site["delta"] = head["median"] - base["median"]
        site["middle_halves_overlap"] = max(base["q1"], head["q1"]) <= min(base["q3"], head["q3"])
    return site


def build_profile_report(repo, base, head, workload, base_runs, head_runs, *, cache=None, indexed=None):
    """Verify inputs and summarize runs against immutable source, without executing q."""
    if not base_runs or not head_runs:
        raise AtlasError("Supply at least one capture for each revision")
    paths = [Path(p).resolve() for p in (workload, *base_runs, *head_runs)]
    if len(paths) != len(set(paths)) or (cache and Path(cache).resolve() in paths):
        raise AtlasError("Use distinct paths for the workload, captures and optional cache")
    workload_bytes = Path(workload).read_bytes()
    if not workload_bytes:
        raise AtlasError("The workload descriptor is empty")
    digest = hashlib.sha256(workload_bytes).hexdigest()
    if indexed is None:
        indexed = snapshots(repo, (base, head), cache)
    elif tuple(s.revision for s in indexed) != (base, head):
        raise AtlasError("Profile runs must use the same immutable revisions as their review.")
    by_side = dict(zip(SIDES, indexed))
    buckets = defaultdict(lambda: {s: [] for s in SIDES})
    runs = {s: [] for s in SIDES}
    ids = set()
    for side, files in zip(SIDES, (base_runs, head_runs)):
        for file in files:
            row = _collect_run(file, by_side[side], repo, digest, side, buckets)
            if row["run_id"] in ids:
                raise AtlasError(f"Repeated capture run ID: {row['run_id']}")
            ids.add(row["run_id"])
            runs[side].append(row)
        runs[side].sort(key=lambda r: r["run_id"])
    context_limits = []
    for field in CONTEXT:
        if len({r[field] for side in SIDES for r in runs[side]}) > 1:
            context_limits.append(f"The recorded {field} differs across runs.")
    sites = [_compare_site(key, buckets[key], runs, context_limits) for key in sorted(buckets)]
    return dict(kind="atlas-profile-comparison", schema_version=1, workload_sha256=digest,
                base=by_side["base"].revision, head=by_side["head"].revision, analyzer=by_side["head"].analyzer,
                minimum_runs_per_side=MIN_RUNS, runs=runs, sites=sites, limitations=context_limits)


def command(args):
    from .cli import canonical, write_file
    from .profile_runs_view import render_html, render_text
    inputs = [args.workload, *args.base_run, *args.head_run]
    if args.cache:
        inputs.append(args.cache)
    if args.html and args.html.resolve() in {path.resolve() for path in inputs}:
        raise AtlasError("Use different files for input evidence, cache and report output")
    report = build_profile_report(args.repo, args.base, args.head, args.workload, args.base_run, args.head_run, cache=args.cache)
    if args.html:
        write_file(args.html, render_html(report))
    if args.format == "json":
        print(canonical(report), end="")
    elif args.format == "html":
        print(render_html(report), end="")
    else:
        print(render_text(report), end="")


def add_commands(sub):
    cmd = sub.add_parser("profile-runs", help="Compare repeated profile captures from two committed revisions.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--base", required=True)
    cmd.add_argument("--head", default="HEAD")
    cmd.add_argument("--workload", type=Path, required=True, help="Exact workload descriptor or fixture bound by each capture.")
    for side in SIDES:
        cmd.add_argument(f"--{side}-run", type=Path, required=True, nargs="+", action="extend", metavar="FILE",
                         help=f"One or more {side} trace captures (repeatable).")
    cmd.add_argument("--html", type=Path, metavar="FILE")
    cmd.add_argument("--format", choices=("text", "json", "html"), default="text")
    cmd.set_defaults(action=command)
