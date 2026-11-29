"""Command-line entry points for review, table lookup and the self-contained demo."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

from . import __version__
from .demo import EXAMPLES, create_demo
from .evidence import DIRTY_TREE_HINT, VERIFIED_RESQ_BINDINGS, load_benchmark_evidence, load_evidence, load_junit
from .workspace import grammar, snapshot as load_snapshot, snapshots
from .render import fact_label, render_html, render_text, safe_text
from .repository import AtlasError, resolve
from .review import compare, observations, table_sites, unresolved_sites


def canonical(document):
    return json.dumps(document, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n"


def write_file(path, content):
    path = Path(path)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        temporary = Path(tmp.name)
        try:
            tmp.write(content)
            tmp.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


@contextmanager
def evidence_input(label, *paths):
    """Name the side, kind and file of a rejected evidence input.

    The adapters validate content. A CI log also needs to say which of several
    supplied files was absent, unreadable or bound to another commit.
    """
    names = " and ".join(str(path) for path in paths if path is not None)
    try:
        yield
    except FileNotFoundError as exc:
        raise AtlasError(f"{label}: no such file: {exc.filename or names}") from exc
    except json.JSONDecodeError as exc:
        raise AtlasError(f"{label} ({names}) is not valid JSON: {exc.msg} at line {exc.lineno}, column {exc.colno}.") from exc
    except UnicodeDecodeError as exc:
        raise AtlasError(f"{label} ({names}) is not UTF-8 text.") from exc
    except OSError as exc:
        raise AtlasError(f"{label} ({names}): {exc.strerror or exc}") from exc
    except ValueError as exc:
        raise AtlasError(f"{label} ({names}): {exc}") from exc


def review_context(args):
    """Bind each artifact to the same immutable revisions used for both views."""
    from .evidence_manifest import SIDES, review_inputs
    from .runtime import load_trace

    repo = args.repo.resolve()
    target = getattr(args, "merge_base", None)
    if target and args.base:
        raise AtlasError("Choose the base commit with --base or the target branch with --merge-base.")
    if target:
        from .repository import merge_base
        args.base = merge_base(repo, target, args.head)
    if not args.base:
        raise AtlasError("Supply --base REV, or --merge-base BRANCH to review what the head adds to that branch.")
    revisions = [resolve(repo, ref) for ref in (args.base, args.head)]
    evidence, traces = {}, {}
    receipts = {"base": {}, "head": {}}
    cache = args.cache.resolve() if args.cache else None
    manifest_path = getattr(args, "evidence_manifest", None)
    if manifest_path and manifest_path.resolve() == cache:
        raise AtlasError("Use different files for the cache and evidence manifest.")
    paths, manifest_receipt = review_inputs(args)
    inputs = {p.resolve() for fields in paths.values() for p in fields.values()}
    if manifest_path:
        inputs.add(manifest_path.resolve())
    if cache in inputs:
        raise AtlasError("Use different files for the cache and input evidence.")
    if cache:
        inputs.add(cache)
    if manifest_path and getattr(args, "out", None):
        destination = args.out.resolve()
        if any(destination == path or destination in path.parents for path in inputs if path != cache):
            raise AtlasError("Use separate paths for review evidence inputs and the output bundle.")
    benchmark_evidence, mutation_inputs = {}, {}
    from .repository import entries
    for side, revision in zip(SIDES, revisions):
        fields = paths[side]
        report, coverage, junit, trace = (fields.get(kind) for kind in ("report", "coverage", "junit", "trace"))
        if junit and report:
            raise AtlasError(f"Choose {side} JUnit or a resQ report for the primary test run.")
        if coverage and not report:
            raise AtlasError(f"The {side} coverage artifact requires its matching resQ test report.")
        run = None
        if report:
            with evidence_input(f"{side} resQ report" + (" or coverage" if coverage else ""), report, coverage):
                run = load_evidence(report, coverage, revision, {entry.path for entry in entries(repo, revision)})
        elif junit:
            with evidence_input(f"{side} JUnit report", junit):
                run = load_junit(junit, revision)
        evidence[side] = run
        if run:
            receipts[side].update(run["artifacts"])
        if benchmark_path := fields.get("benchmark_report"):
            with evidence_input(f"{side} resQ benchmark report", benchmark_path):
                benchmark = load_benchmark_evidence(benchmark_path, revision)
            if coverage and run["revision_binding"] not in VERIFIED_RESQ_BINDINGS:
                raise AtlasError(f"The {side} coverage run must report the matching Git commit without a dirty-tree flag. "
                                 + DIRTY_TREE_HINT)
            if run and run["run_id"] == benchmark["run_id"]:
                raise AtlasError(f"The {side} primary and separate benchmark runs must have distinct run IDs. "
                                 "Use the primary report alone for benchmarks measured in the same run.")
            benchmark_evidence[side] = benchmark
            receipts[side]["resq_benchmark_report"] = benchmark["artifact"]
        traces[side] = None
        if trace:
            with evidence_input(f"{side} runtime trace", trace):
                traces[side] = load_trace(trace, revision, repo=repo, receipts=receipts[side])
        mutation, receipt = fields.get("mutation"), fields.get("mutation_receipt")
        if receipt and not mutation:
            raise AtlasError(f"The {side} mutation receipt requires a mutation report.")
        if mutation:
            mutation_inputs[side] = mutation, receipt
    deployment_receipt = getattr(args, "deployment_receipt", None)
    if deployment_receipt:
        receipt_path = deployment_receipt.resolve()
        if args.cache and receipt_path == args.cache.resolve():
            raise AtlasError("Use different paths for the deployment receipt and parse cache.")
        inputs.add(receipt_path)
    upstream_reviews = [(project, Path(path)) for project, path in (getattr(args, "upstream_review", None) or [])]
    for _, path in upstream_reviews:
        if args.cache and path.resolve() == args.cache.resolve():
            raise AtlasError("Use separate paths for upstream reviews and parse cache.")
        inputs.add(path.resolve())
    guide_evidence = getattr(args, "guide_evidence", None)
    if guide_evidence:
        if args.cache and guide_evidence.resolve() == args.cache.resolve():
            raise AtlasError("Use different paths for guide evidence and parse cache.")
        inputs.add(guide_evidence.resolve())
    outputs = [getattr(args, key, None) for key in ("html", "json")]
    destinations = [p.resolve() for p in outputs if p]
    if len(set(destinations)) != len(destinations) or set(destinations) & inputs:
        raise AtlasError("Use different files for outputs, cache and input evidence.")
    from .text_edits import add_executable_edits
    with grammar() as library:
        base, head = snapshots(repo, revisions, args.cache, library=library)
        states = []
        for side, snap in (("base", base), ("head", head)):
            with evidence_input(f"{side} state capture", paths[side].get("state")):
                states.append(observations(paths[side].get("state"), snap, receipts=receipts[side]))
        review = compare(base, head, evidence, states)
        add_executable_edits(review["changes"], library)
        from .test_source import attach as attach_test_source
        attach_test_source(review["test_plan"], (base, head), evidence, library)
    from .map_delta import compare as compare_map
    from .release_impact import compare as compare_release
    from .release_inputs import inventory
    review["map_delta"] = compare_map(base, head)
    digest_cache = {}
    release_inputs = {side: inventory(repo, snap, digest_cache) for side, snap in (("base", base), ("head", head))}
    review["release_impact"] = compare_release(base, head, review["map_delta"], release_inputs)
    from .test_suggestions import build as test_suggestions
    review["test_suggestions"] = test_suggestions(review, base, head)
    if guide_evidence:
        from .guide_evidence import check as check_guides
        review["guide_evidence"] = check_guides(guide_evidence, review)
    from .contract_pins import attach as attach_contracts
    attach_contracts(review["release_impact"], head, upstream_reviews)
    if deployment_receipt:
        from .deployment_receipt import attach as attach_deployment
        attach_deployment(review["release_impact"], deployment_receipt)
    if mutation_inputs:
        from .resq_quality import mutations
        review["mutation"] = {}
        for side, snap in (("base", base), ("head", head)):
            if side in mutation_inputs:
                with evidence_input(f"{side} resQ mutation report or receipt", *mutation_inputs[side]):
                    model = mutations(*mutation_inputs[side], snap, review["changes"], side)
                review["mutation"][side] = model
                receipts[side]["resq_mutation"] = model["artifact"]
                if model.get("source_receipt"):
                    receipts[side]["resq_mutation_source_receipt"] = model["source_receipt"]
    review["artifacts"] = receipts
    if manifest_receipt:
        review["evidence_manifest"] = manifest_receipt
    if benchmark_evidence:
        review["benchmark_evidence"] = benchmark_evidence
    if base.load_contexts or head.load_contexts:
        from .load_context import context_diff
        review["load_context_changes"] = context_diff(base.load_contexts, head.load_contexts)
    if any(traces.values()):
        from .profiles import profile_comparison
        review["profiles"] = profile_comparison(traces)
    return review, (base, head), traces["head"]


def build_review(args):
    return review_context(args)[0]


def output_review(args):
    review = build_review(args)
    if args.html:
        write_file(args.html, render_html(review))
    if args.json:
        write_file(args.json, canonical(review))
    if args.format == "brief":
        from .brief import render_brief
        print(render_brief(review), end="")
    elif args.format == "html":
        print(render_html(review))
    elif args.format == "json":
        sys.stdout.write(canonical(review))
    else:
        print(render_text(review).rstrip())


def table(args):
    repo = args.repo.resolve()
    revision = resolve(repo, args.ref)
    snapshot = load_snapshot(repo, revision, getattr(args, "cache", None))
    inventory = table_sites(snapshot, "head")
    if args.name in inventory:
        sites = inventory[args.name]
    else:
        sites = [s for rows in inventory.values() for s in rows if s["target"] == args.name and "-column-" in s["kind"]]
    uncertain = [s for s in unresolved_sites(snapshot, "head")
                 if s["kind"] in {"unresolved-update-target", "unresolved-table-input", "unresolved-functional-columns"}]
    from .index import source_coverage
    doc = dict(schema_version=1, revision=revision, analyzer=snapshot.analyzer, target=args.name, sites=sites,
               source_coverage=source_coverage(snapshot), partial_sources=snapshot.partial_sources,
               unresolved_table_operations=uncertain, diagnostics=snapshot.diagnostics)
    if args.format == "json":
        sys.stdout.write(canonical(doc))
        return
    print(safe_text(f"{args.name} at {revision[:12]}"))
    for site in sites:
        print(safe_text(f'  {fact_label(site["kind"])} {site["target"]} · {site["name"]} · {site["path"]}:{site["line"]}'))
    if not sites:
        print("  No matching source sites in the supported syntax.")
    print("Scope: recognized named functions and literal qSQL roles. Dynamic targets may be unresolved.")
    if any(site["kind"] in {"write-table-by-name", "write-column-by-name", "version-dependent-join-write"} and not site["target"].startswith(".")
           for site in sites):
        print("An unqualified symbol target depends on the active q namespace at invocation.")
    if uncertain:
        print(f"  {len(uncertain)} table operations have unresolved inputs or columns across the revision.")
        print("  Use --format json to inspect their source sites.")
    for note in snapshot.diagnostics:
        print(safe_text(f'  {note["path"]}:{note["line"]}  {note["message"]}'))


def demo(args):
    with TemporaryDirectory(prefix="qatlas-demo-") as tmp:
        repo = args.keep_repo.resolve() if args.keep_repo else Path(tmp) / "repo"
        if repo.exists():
            raise AtlasError(f"Demo destination already exists: {repo}")
        args.base, args.head = create_demo(repo)
        args.repo = repo
        for side in ("base", "head"):
            sample = EXAMPLES / "evidence" / side
            for key, file in (("report", "test-results.json"), ("coverage", "coverage.json"), ("state", "state.json")):
                setattr(args, f"{side}_{key}", sample / file)
        output_review(args)


def register_commands(sub):
    from . import (call_path, deployment, doctor, duplicates, eod_checkpoint, evidence_store, explore, gaps, history, import_trace, lineage, load_context,
                   openlineage, prepare_parser, profile_runs, qprof, runtime, schema_analysis, source_browser, stack_routes, stack_samples, store_observed, system_demo, trace_coverage)
    for module in (call_path, deployment, doctor, duplicates, eod_checkpoint, evidence_store, explore, gaps, history, import_trace, lineage, load_context,
                   openlineage, prepare_parser, profile_runs, qprof, runtime, schema_analysis, source_browser, stack_routes, stack_samples, store_observed, system_demo, trace_coverage):
        module.add_commands(sub)


def add_review_inputs(parser):
    parser.add_argument("--evidence-manifest", type=Path, metavar="FILE",
                        help="Attach per-revision evidence, including separate resQ benchmark runs.")
    parser.add_argument("--upstream-review", nargs=2, action="append", metavar=("PROJECT", "FILE"),
                        help="Supply a named upstream Atlas review JSON for external contract pins.")
    parser.add_argument("--guide-evidence", type=Path, metavar="FILE", help="Check fingerprints recorded when guides were reviewed.")
    parser.add_argument("--deployment-receipt", type=Path, metavar="FILE",
                        help="Compare an offline receipt of deployed process builds and subsequent reloads.")
    parser.add_argument("--repo", type=Path, default=Path("."), help="Repository to read (default: current directory).")
    parser.add_argument("--base", help="Base commit or ref.")
    parser.add_argument("--merge-base", metavar="BRANCH",
                        help="Use the merge base of BRANCH and the head as the base: what this branch changes.")
    parser.add_argument("--head", default="HEAD", help="Head commit or ref (default: HEAD).")
    for side in ("base", "head"):
        parser.add_argument(f"--{side}-results", type=Path, metavar="DIR",
                            help=f"resQ output directory for {side}. Uses its test-results.json, coverage.json "
                                 "and mutation-report.json when present.")
        parser.add_argument(f"--{side}-trace", type=Path, help=f"Source-verified runtime capture for {side}.")
        parser.add_argument(f"--{side}-junit", type=Path, help=f"Alternative JUnit XML test outcomes for {side}.")
        parser.add_argument(f"--{side}-report", type=Path, help=f"resQ v2 test-results.json for {side}.")
        parser.add_argument(f"--{side}-coverage", type=Path, help=f"resQ v2 coverage.json for the same {side} run.")
        parser.add_argument(f"--{side}-mutation", type=Path, help=f"resQ mutation-report.json for {side}.")
        parser.add_argument(f"--{side}-mutation-receipt", type=Path, help=f"Source and report checksums for the {side} mutation run.")
        parser.add_argument(f"--{side}-state", type=Path, help=f"Source-hash-bound scenario observations for {side}.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qatlas", description="Explore a q system and review changes between Git revisions.")
    parser.add_argument("--version", action="version", version=f"Q System Atlas {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("review", help="Compare two committed trees and attach optional test evidence.")
    add_review_inputs(review)
    example = sub.add_parser("demo", help="Review the bundled two-revision pricing example.")
    example.add_argument("--keep-repo", type=Path, help="Keep the example Git repository in this new directory.")
    for cmd in (review, example):
        cmd.add_argument("--format", choices=("text", "brief", "html", "json"), default="text", help="Standard output format.")
        cmd.add_argument("--html", type=Path, metavar="FILE", help="Also write a standalone HTML review.")
        cmd.add_argument("--json", type=Path, metavar="FILE", help="Also write canonical JSON.")
    lookup = sub.add_parser("table", help="Find recognized table or column reads and writes at a revision.")
    lookup.add_argument("name", help="Exact table or qualified column name, e.g. trade.px.")
    lookup.add_argument("--repo", type=Path, default=Path("."))
    lookup.add_argument("--ref", default="HEAD")
    lookup.add_argument("--format", choices=("text", "json"), default="text")
    review.set_defaults(action=output_review)
    example.set_defaults(action=demo)
    lookup.set_defaults(action=table)
    register_commands(sub)
    for command_parser in sub.choices.values():
        command_parser.add_argument("--cache", type=Path, default=argparse.SUPPRESS, metavar="SQLITE", help="Reuse parsed Git blobs across invocations.")
    parser.add_argument("--cache", type=Path, metavar="SQLITE", help="Optional local parse cache.")
    args = parser.parse_args(argv)
    try:
        args.action(args)
    except BrokenPipeError:
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"qatlas: {exc}", file=sys.stderr)
        return 1
    return 0
