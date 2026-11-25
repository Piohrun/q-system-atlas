"""Build a portable review directory from committed source and optional run evidence."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from .cli import add_review_inputs, canonical, review_context
from .demo import EXAMPLES, create_demo
from .duplicates import find_duplicates, render_duplicates
from .explore import build_explorer, tour_document
from .explorer_view import render_explorer
from .lineage import collect_lineage
from .render import render_html
from .repository import AtlasError
from .runtime_view import render_runtime_document
from .source_browser import bundle_citations, render_source, source_model


def linked_page(document):
    link = '<p style="margin:1rem 0"><a href="index.html">← System explorer</a></p>'
    return re.sub(r'(<main\b[^>]*>)', lambda match: match[0] + link, document, count=1)


def build_bundle(args):
    from .lineage import render_lineage_document

    profile_inputs = (getattr(args, "workload", None), getattr(args, "base_run", None), getattr(args, "head_run", None))
    if any(profile_inputs) and not all(profile_inputs):
        raise AtlasError("To include repeated profiles, supply --workload, --base-run and --head-run.")
    if all(profile_inputs) and args.cache and args.cache.resolve() in {
            p.resolve() for p in (args.workload, *args.base_run, *args.head_run)}:
        raise AtlasError("Use different files for the parse cache and profile inputs.")
    captures = getattr(args, "replay", []) or []
    if args.cache and any(args.cache.resolve() == p.resolve() for p in captures):
        raise AtlasError("Use different files for the parse cache and runtime captures.")
    from .stack_samples import load_stack_report, render_report
    from .stack_routes import check_inputs, compare as compare_routes, workload_hash
    stack_files = {"base":getattr(args, "base_stack_samples", None) or [], "head":getattr(args, "stack_samples", None) or []}
    stack_workload = getattr(args, "stack_workload", None)
    paired_stacks = all(stack_files.values())
    if stack_workload and not paired_stacks:
        raise AtlasError("--stack-workload requires stack samples on both revisions.")
    if paired_stacks:
        check_inputs(stack_files)
    for file in [*stack_files["base"], *stack_files["head"], *([stack_workload] if stack_workload else [])]:
        src, dest = file.resolve(), args.out.resolve()
        if (args.cache and src == args.cache.resolve()) or src == dest or dest in src.parents:
            raise AtlasError("Use separate paths for native stack inputs, parse cache and output bundle.")
    lookup_files = {side: getattr(args, f"{side}_lookup_observation", None) or [] for side in ("base","head")}
    eod_files = {side: getattr(args, f"{side}_eod_observation", None) or [] for side in ("base","head")}
    qprof_files = {s: getattr(args, f"{s}_qprof", None) or [] for s in ("base","head")}
    for pairs in qprof_files.values():
        if len(pairs) > 32:
            raise AtlasError("At most 32 qprof runs can be attached to each revision.")
    for paths in [*lookup_files.values(), *eod_files.values(), *(pair for pairs in qprof_files.values() for pair in pairs)]:
        for path in paths:
            src, dest = path.resolve(), args.out.resolve()
            if (args.cache and src == args.cache.resolve()) or src == dest or dest in src.parents:
                raise AtlasError("Use separate paths for observation inputs, parse cache and output bundle.")
    review, indexed, trace = review_context(args)
    base, head = indexed
    from .runtime_activity import compare_writes
    if trace:
        from .dispatch import enrich
        from .timer_delivery import match_source
        match_source(trace, head)
        enrich(trace, head)
        trace["write_comparison"] = compare_writes(trace, head)
    project = build_explorer(head, review["evidence"]["head"], trace)
    lineage = collect_lineage(head)
    duplicates = find_duplicates(head)
    docs = {}
    links = []
    sources = source_model(base, head)
    from .change_inventory import inventory as change_inventory
    project["change_inventory"] = change_inventory(review, indexed, sources)
    from .map_release_view import process_anchor
    for process in project["processes"]:
        if not process.get("unassigned"):
            process["release_anchor"] = process_anchor(process["name"])
    project["release_review"] = True

    def report(title, stem, data, render):
        links.append(dict(title=title, href=stem + ".html"))
        with bundle_citations(sources):
            docs[stem + ".html"] = linked_page(render(data))
        docs["data/" + stem + ".json"] = canonical(data)

    lookup_model = None
    if any(lookup_files.values()):
        from .lookup_bundle import build as build_lookups
        lookup_model = build_lookups(indexed, lookup_files)
        for side, reports in lookup_model["captures"].items():
            for index, observation in enumerate(reports, 1):
                review["artifacts"][side][f"Lookup capture {index} · {observation['run_id']}"] = observation["receipt"]
    from .eod_view import build as build_eod
    eod_model = build_eod(indexed, eod_files, lineage["eod_sites"])
    for side, captures_by_side in eod_model["captures"].items():
        for i, capture in enumerate(captures_by_side, 1):
            review["artifacts"][side][f'EOD capture {i} · {capture["run_id"]}'] = capture["receipt"]
    if eod_model["captures"]["head"]:
        lineage["eod_observations"] = eod_model["captures"]["head"]
    links.append(dict(title="Change review", href="review.html"))
    capture_pages = []
    links.append(dict(title="Source browser", href="source.html"))
    docs["source.html"] = render_source(sources)
    report("Data lineage", "lineage", lineage, render_lineage_document)
    if trace:
        report("Runtime replay", "trace", trace, render_runtime_document)
        capture_pages.append(("trace.html", trace))
    if captures:
        from .runtime import load_trace
        extra = [load_trace(path, head.revision, repo=args.repo) for path in captures]
        seen = {trace["run_id"]} if trace else set()
        for i, capture in enumerate(sorted(extra, key=lambda run: run["run_id"]), 1):
            if capture["run_id"] in seen:
                raise AtlasError(f'Repeated replay run ID {capture["run_id"]!r}. Each capture must identify a distinct run.')
            seen.add(capture["run_id"])
            from .dispatch import enrich
            from .timer_delivery import match_source
            match_source(capture, head)
            enrich(capture, head)
            capture["write_comparison"] = compare_writes(capture, head)
            report(capture["scenario"], f"replay-{i}", capture, render_runtime_document)
            capture_pages.append((f"replay-{i}.html", capture))
    if review.get("timer_changes") and capture_pages:
        from .timer_delivery import connect_changes
        connect_changes(review["timer_changes"], capture_pages)
    if any(run.get("dispatch", {}).get("observations") for _, run in capture_pages):
        from .dispatch_view import index as dispatch_index, render as render_dispatch
        report("Dynamic applications by source site", "dispatch", dispatch_index(capture_pages), render_dispatch)
    stack_reports = {}
    for side, snap in zip(("base","head"), indexed):
        series = sorted((load_stack_report(path, snap) for path in stack_files[side]),
                        key=lambda row:(row["run_id"],row["process"]))
        stack_reports[side] = series
        if len({(row["run_id"],row["process"]) for row in series}) != len(series):
            raise AtlasError("Each native stack input needs a distinct run and process pair.")
        for i, raw in enumerate(series, 1):
            stem = f"stacks-{i}" if side == "head" else f"base-stacks-{i}"
            label = "Base native stacks" if side == "base" else "Native stacks"
            title = f'{label} · {raw["scenario"]} · {raw["process"]} · {raw["run_id"]}'
            report(title, stem, raw, lambda data: render_report(data, html=True, side=side))
            review["artifacts"][side][f"Stack capture {i} · {raw['run_id']}"] = raw["artifact"]
    route_model = None
    if paired_stacks:
        from .stack_routes_view import render as render_routes
        revisions = dict(base=base.revision, head=head.revision)
        route_model = compare_routes(stack_reports, revisions, workload_hash(stack_workload))
        report("Sampled calls across revisions", "stack-routes", route_model, lambda data: render_routes(data, html=True))
    if all(profile_inputs):
        from .profile_runs import build_profile_report
        from .profile_runs_view import render_html as render_profiles
        profiles = build_profile_report(args.repo, base.revision, head.revision, *profile_inputs, indexed=indexed)
        report("Repeated profiles", "profiles", profiles, render_profiles)
    report("Duplicate candidates", "duplicates", duplicates, render_duplicates)
    if getattr(args, "history", None):
        from .history import build_history
        from .history_view import render_html as render_history
        timeline = build_history(args.repo, args.history, getattr(args, "history_base", None) or base.revision, head.revision,
                                 kind=getattr(args, "history_kind", None) or "function", cache=args.cache,
                                 max_commits=(25 if getattr(args, "history_limit", None) is None else args.history_limit))
        report("Change history", "history", timeline, render_history)
        if timeline["kind"] == "capability":
            for capability in project["catalog"]:
                if capability["name"] == timeline["target"]:
                    capability["history_href"] = "history.html"
    elif any(getattr(args, k, None) is not None for k in ("history_base", "history_kind", "history_limit")):
        raise AtlasError("Supply --history TARGET when selecting history options.")
    exported = 0
    for tour in project["tours"]:
        if all(step["line"] is not None for step in tour["steps"]):
            exported += 1
            filename = "walkthrough.tour" if exported == 1 else f"walkthrough-{exported}.tour"
            docs[filename] = canonical(tour_document(project, tour["title"]))
            tour["export_file"] = filename
    if exported == 1:
        links.append(dict(title="Download CodeTour", href="walkthrough.tour"))
    project["related"] = links
    from .investigation import build_investigations
    investigations = build_investigations(review, project, capture_pages)
    if any(qprof_files.values()):
        from .qprof import load as load_qprof
        from .qprof_view import attach as attach_qprof, document as qprof_document
        qprof_model = dict(schema_version=1, base=base.revision, head=head.revision, captures={})
        for side, snap in zip(("base", "head"), indexed):
            runs = [load_qprof(rows, metadata, repo=args.repo, snap=snap) for rows,metadata in qprof_files[side]]
            runs.sort(key=lambda r:(r["run_id"],r["process"]))
            if len({(r["run_id"],r["process"]) for r in runs}) != len(runs):
                raise AtlasError("qprof run and process identities must be unique for each revision.")
            qprof_model["captures"][side] = runs
            for i, run in enumerate(runs, 1):
                for kind, receipt in run["artifacts"].items():
                    review["artifacts"][side][f'qprof {i} {kind} · {run["run_id"]}'] = receipt
        attach_qprof(qprof_model, project, investigations)
        report("Native qprof statement groups", "qprof", qprof_model, qprof_document)
    if eod_model["cases"]:
        from .eod_view import connect as connect_eod, document as eod_document
        connect_eod(eod_model, project, investigations)
        report("End-of-day persistence", "eod", eod_model, eod_document)
    if route_model:
        from .stack_routes_view import connect as connect_routes
        connect_routes(route_model, investigations)
    if lookup_model:
        from .lookup_bundle import connect, render as render_lookups
        connect(lookup_model, project, investigations)
        report("Observed q field lookups", "lookups", lookup_model, render_lookups)
    for row in investigations:
        location = dict(change=row["change"], name=row["name"], path=row["path"])
        if row["head_function"] is not None:
            project["functions"][row["head_function"]]["review_change"] = row["change"]
        for table in row["head_tables"]:
            project["tables"][table].setdefault("review_changes", []).append(location)
        for table, scope in row["head_table_scopes"]:
            project["tables"][table]["scopes"][scope].setdefault("review_changes", []).append(location)
    docs["data/review.json"] = canonical(review)
    docs["data/system.json"] = canonical(project)
    with bundle_citations(sources):
        docs["review.html"] = linked_page(render_html(review, investigations)).replace(
            "← System explorer</a>", "← System explorer</a> · <a href=\"index.html#changes\">Browse changes</a>", 1)
        docs["index.html"] = render_explorer(project)
    return docs


def publish_directory(destination, docs):
    """Prepare all files before exposing a bundle. Concurrent identical builds may share it."""
    dest = Path(destination).parent.resolve() / Path(destination).name
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".qatlas-", dir=dest.parent) as tmp:
        stage = Path(tmp) / "bundle"
        for name, content in docs.items():
            path = stage / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(content.encode("utf-8"))
        try:
            os.rename(stage, dest)
        except OSError:
            if not dest.is_dir() or dest.is_symlink():
                raise
            existing = {p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file() or p.is_symlink()}
            if existing != docs.keys() or any((dest / p).is_symlink() or (dest / p).read_bytes() != (stage / p).read_bytes() for p in docs):
                raise AtlasError(f"Different files already exist in {dest}. Choose a new output directory for this bundle.") from None
    return dest / "index.html"


def bundle(args):
    print(publish_directory(args.out, build_bundle(args)))


def system_demo(args):
    with TemporaryDirectory(prefix="qatlas-system-") as tmp:
        repo = args.keep_repo.absolute() if args.keep_repo else Path(tmp) / "repo"
        if repo.exists():
            raise AtlasError(f"Demo repository destination already exists: {repo}")
        out = args.out.resolve()
        if out == repo or repo in out.parents or out in repo.parents:
            raise AtlasError("Choose separate directories for the demo repository and reports.")
        repo.parent.mkdir(parents=True, exist_ok=True)
        args.base, args.head = create_demo(repo, system=True)
        args.repo = repo
        for side in ("base", "head"):
            path = EXAMPLES / "system/evidence" / side
            for field, file in (("report", "test-results.json"), ("coverage", "coverage.json"), ("state", "state.json")):
                setattr(args, f"{side}_{field}", path / file)
        args.head_trace = EXAMPLES / "replay/trace.json"
        args.base_trace = EXAMPLES / "replay/base-trace.json"
        args.replay = [EXAMPLES / "instrumentation/recorded/trace.json"]
        args.workload = EXAMPLES / "profiles/workload.json"
        args.history = ".desk.reprice"
        args.base_run = sorted((EXAMPLES / "profiles/runs").glob("base-*.json"))
        args.head_run = sorted((EXAMPLES / "profiles/runs").glob("head-*.json"))
        bundle(args)


def add_commands(sub):
    real = sub.add_parser("bundle", help="Build a browsable offline review and canonical JSON for a project.")
    add_review_inputs(real)
    real.add_argument("--workload", type=Path, help="Workload descriptor for the optional repeated profile comparison.")
    real.add_argument("--stack-samples", "--head-stack-samples", action="append", type=Path, help="Include a native q stack capture for the head revision. Repeat for distinct run/process pairs.")
    real.add_argument("--base-stack-samples", action="append", type=Path, help="Include native stacks bound to the base revision.")
    real.add_argument("--stack-workload", type=Path, help="Bind a shared workload to compare adjacent native frames across the supplied revisions.")
    real.add_argument("--replay", action="append", type=Path, help="Include an additional source-checked head capture. Repeat for multiple runs.")
    real.add_argument("--history", metavar="TARGET", help="Include a first-parent history for a capability, function, table or field.")
    real.add_argument("--history-base", help="Start the history at this earlier revision (defaults to the review base).")
    real.add_argument("--history-kind", choices=["function", "table", "field", "capability"])
    real.add_argument("--history-limit", type=int, help="Maximum number of history transitions to allow.")
    for side in ("base", "head"):
        real.add_argument(f"--{side}-qprof", action="append", nargs=2, type=Path, metavar=("ROWS","METADATA"),
                          help="Attach a native .prof.data export and original function identity metadata.")
        real.add_argument(f"--{side}-eod-observation", action="append", type=Path, metavar="CAPTURE",
                          help=f"Attach a partition directory observation from the {side} revision.")
        real.add_argument(f"--{side}-lookup-observation", action="append", type=Path, metavar="FILE",
                          help=f"Attach a process-local foreign-key observation to the {side} revision. Repeat for more captures.")
        real.add_argument(f"--{side}-run", nargs="+", action="extend", type=Path, metavar="FILE",
                          help=f"Workload-bound repeated profile captures at the {side} revision.")
    real.add_argument("--out", type=Path, required=True, help="Destination directory for this immutable review.")
    real.set_defaults(action=bundle)
    demo = sub.add_parser("system-demo", help="Build the trading-system example with captured runtime and test evidence.")
    demo.add_argument("--out", type=Path, required=True, help="Destination directory for the example review.")
    demo.add_argument("--keep-repo", type=Path, help="Create the example Git repository at this new path.")
    demo.set_defaults(action=system_demo)
