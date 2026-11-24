"""Compare adjacent, source-matched native q frames under a common sampling workload."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from statistics import median

from .profile_runs import CONTEXT, MIN_RUNS, SIDES
from .repository import AtlasError
from .stack_samples import load_stack_report

MAX_RUNS_PER_SIDE = 32
MAX_INPUT_BYTES = 128 * 1024 * 1024
MAX_ROUTES = 500
CONDITIONS = (*CONTEXT, "label", "interval_ns", "requested")


def check_inputs(files):
    if any(len(files[side]) > MAX_RUNS_PER_SIDE for side in SIDES):
        raise AtlasError(f"Compare at most {MAX_RUNS_PER_SIDE} native stack captures per revision.")
    if sum(path.stat().st_size for paths in files.values() for path in paths) > MAX_INPUT_BYTES:
        raise AtlasError("Paired native stack inputs exceed 128 MiB.")


def index_run(report):
    sites, uncertain, counts = {}, set(), Counter()
    mapped = {item["file"]: item["path"] for item in report["sources"]}
    keys = []
    for frame in report["frames"]:
        if frame.get("function"):
            key = frame["path"], frame["function"]
            sites[key] = dict(line=frame["line"], column=frame["col"] + 1, sha256=frame["text_sha256"])
            keys.append(key)
        else:
            name = frame["name"].removeprefix("..")
            if name:
                uncertain.add((mapped.get(frame["file"]), name))
            keys.append(None)
    for stack in report["paths"]:
        path = [keys[index] for index in stack["frames"]]
        # A recursive pair contributes once per snapshot. An unresolved frame breaks adjacency.
        pairs = {(a, b) for a, b in zip(path, path[1:]) if a is not None and b is not None}
        for pair in pairs:
            counts[pair] += stack["count"]
    meta = {field: report[field] for field in ("run_id", "process", *CONDITIONS, "observed", "empty", "missing", "artifact")}
    meta.update(failed=len(report["failed"]), workload_sha256=report.get("workload_sha256"))
    return dict(meta=meta, counts=counts, sites=sites, uncertain=uncertain)


def cross_run_limits(runs, expected):
    limits = []
    selected = [run["meta"] for side in SIDES for run in runs[side]]
    if any(len(runs[side]) < MIN_RUNS for side in SIDES):
        limits.append(f"At least {MIN_RUNS} distinct runs on each revision are required for a median difference.")
    if len({m["run_id"] for m in selected}) != len(selected):
        limits.append("A run ID appears more than once. Independent runs for this role are required.")
    if not expected or any(m["workload_sha256"] != expected for m in selected):
        limits.append("Each capture must match the SHA-256 of the supplied workload file.")
    for field in CONDITIONS:
        if len({m[field] for m in selected}) > 1:
            limits.append("Captures differ in " + {"label":"process role", "requested":"requested sample count",
                          "interval_ns":"requested sampling interval"}.get(field, field) + ".")
    if any(m["missing"] or m["failed"] or not m["observed"] for m in selected):
        limits.append("At least one capture has missing or failed attempts, or recorded no snapshots.")
    return limits


def compare(reports, revisions, workload_digest):
    runs = {
        side: [index_run(report) for report in sorted(reports[side], key=lambda r: (r["run_id"], r["process"], r["artifact"]["sha256"]))]
        for side in SIDES
    }
    return compare_indexes(runs, revisions, workload_digest)


def compare_indexes(runs, revisions, workload_digest, extra_limits=()):
    limits = [*extra_limits, *cross_run_limits(runs, workload_digest)]
    totals = Counter()
    for side in SIDES:
        for run in runs[side]:
            totals.update(run["counts"])
    pairs = sorted(totals, key=lambda key:(-totals[key], key))
    routes = []
    for caller, callee in pairs[:MAX_ROUTES]:
        row = dict(
            caller=dict(path=caller[0], name=caller[1]),
            callee=dict(path=callee[0], name=callee[1]),
            readings={}, sites={}, median_share={}, difference_pp=None,
        )
        eligible = not limits
        for side in SIDES:
            readings, sites, values = [], {}, []
            for run in runs[side]:
                meta = run["meta"]
                for name, endpoint in (("caller", caller), ("callee", callee)):
                    if endpoint in run["sites"]:
                        sites[name] = run["sites"][endpoint]
                recorded = run.get("adjacency_recorded", True)
                supported = recorded and all(
                    endpoint in run["sites"]
                    and endpoint not in run["uncertain"]
                    and (None, endpoint[1]) not in run["uncertain"]
                    for endpoint in (caller, callee)
                )
                count = run["counts"][caller, callee] if recorded else None
                share = 100 * count / meta["observed"] if supported and meta["observed"] else None
                readings.append(dict(run_id=meta["run_id"], process=meta["process"], adjacent=count, observed=meta["observed"],
                                     both_endpoints_verified=supported, share=share))
                if share is not None:
                    values.append(share)
            row["sites"][side], row["readings"][side] = sites, readings
            complete = bool(readings) and len(values) == len(readings)
            if not complete:
                eligible = False
            row["median_share"][side] = median(values) if complete else None
        if eligible:
            row["difference_pp"] = row["median_share"]["head"] - row["median_share"]["base"]
        routes.append(row)
    routes.sort(key=lambda row:(row["difference_pp"] is None, -abs(row["difference_pp"] or 0),
                               row["caller"]["path"], row["caller"]["name"], row["callee"]["path"], row["callee"]["name"]))
    return dict(kind="atlas-stack-routes", schema_version=1, revisions=revisions, workload_sha256=workload_digest,
                runs={side:[r["meta"] for r in runs[side]] for side in SIDES}, limitations=limits,
                total_routes=len(pairs), omitted_routes=max(0, len(pairs)-len(routes)), routes=routes)


def workload_hash(path):
    if path is None:
        return None
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda:stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def command(args):
    from .cli import canonical
    from .stack_routes_view import render
    if args.store:
        from .stored_stack_routes import from_store
        if not args.project or args.cache or args.base_run or args.head_run or args.repo is not None:
            raise AtlasError("For a detached comparison supply --store and --project, with full --base and --head revisions.")
        if args.workload is None and args.workload_sha256 is None:
            raise AtlasError("Select a workload with --workload FILE or --workload-sha256 DIGEST.")
        digest = workload_hash(args.workload) if args.workload is not None else args.workload_sha256
        model = from_store(args.store, args.project, args.base, args.head, digest, role=args.role,
                           base_rules=args.base_rules, head_rules=args.head_rules)
    else:
        from .workspace import snapshots
        if not args.base_run or not args.head_run or args.workload is None:
            raise AtlasError("Supply --workload FILE, --base-run and --head-run for a raw stack comparison.")
        if any((args.project, args.role, args.base_rules, args.head_rules)):
            raise AtlasError("Use --store with project, role and stored analyzer selections.")
        files = {"base":args.base_run, "head":args.head_run}
        check_inputs(files)
        if args.cache and args.cache.resolve() in {p.resolve() for p in [args.workload, *args.base_run, *args.head_run]}:
            raise AtlasError("Use separate paths for the parse cache, workload and native stacks.")
        reports, revisions = {}, {}
        for side, snap in zip(SIDES, snapshots(args.repo or Path("."), [args.base,args.head], args.cache)):
            reports[side] = [load_stack_report(path, snap) for path in files[side]]
            revisions[side] = snap.revision
        model = compare(reports, revisions, workload_hash(args.workload))
    print(canonical(model) if args.format == "json" else render(model, html=args.format == "html", bundled=False), end="")


def add_commands(sub):
    cmd = sub.add_parser("stack-routes", help="Compare observed adjacent q frames across independent native stack captures.")
    cmd.add_argument("--repo", type=Path, help="Git repository for raw captures. Defaults to the current directory.")
    cmd.add_argument("--store", type=Path, help="Read already attached captures in a transferred SQLite store.")
    cmd.add_argument("--project", help="Project identity in the evidence store.")
    cmd.add_argument("--role", help="Restrict a stored comparison to this exact recorded process role.")
    cmd.add_argument("--base", required=True)
    cmd.add_argument("--head", default="HEAD")
    workload = cmd.add_mutually_exclusive_group(required=True)
    workload.add_argument("--workload", type=Path)
    workload.add_argument("--workload-sha256", help="Full workload digest for a detached store comparison.")
    for side in SIDES:
        cmd.add_argument(f"--{side}-run", type=Path, nargs="+", action="extend")
        cmd.add_argument(f"--{side}-rules", help="Select the exact stored analyzer fingerprint for this revision.")
    cmd.add_argument("--format", choices=("text", "html", "json"), default="text")
    cmd.set_defaults(action=command)
