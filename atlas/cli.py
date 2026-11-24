"""Command-line entry points for review, table lookup and the self-contained demo."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import NamedTemporaryFile, TemporaryDirectory

from . import __version__
from .demo import EXAMPLES, create_demo
from .evidence import load_evidence
from .index import index
from .render import fact_label, render_html, render_text, safe_text
from .repository import AtlasError, blob_reader, resolve
from .review import compare, observations, table_sites, unresolved_sites


@contextmanager
def grammar():
    sources = Path(__file__).resolve().parent.parent / "vendor/q-grammar/src"
    for tool in ("git", "cc", "tree-sitter"):
        if not shutil.which(tool):
            raise AtlasError(f"Missing {tool}. See README.md for the offline prerequisites.")
    with TemporaryDirectory(prefix="qatlas-parser-") as tmp:
        library = Path(tmp) / "q.so"
        subprocess.run(["cc", "-std=c11", "-shared", "-fPIC", "-O2", "-I", sources,
                        sources / "parser.c", sources / "scanner.c", "-o", library], check=True)
        yield library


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


def build_review(args):
    repo = args.repo.resolve()
    revisions = [resolve(repo, ref) for ref in (args.base, args.head)]
    evidence = {}
    paths = []
    for side, revision in zip(("base", "head"), revisions):
        report, coverage, state = (getattr(args, f"{side}_{kind}") for kind in ("report", "coverage", "state"))
        if coverage and not report:
            raise AtlasError(f"--{side}-coverage requires --{side}-report")
        paths.extend(p.resolve() for p in (report, coverage, state) if p)
        evidence[side] = load_evidence(report, coverage, revision) if report else None
    destinations = [p.resolve() for p in (args.html, args.json) if p]
    if len(set(destinations)) != len(destinations) or set(destinations).intersection(paths):
        raise AtlasError("Use different files for HTML, JSON and input evidence.")
    with grammar() as lib, blob_reader(repo) as read:
        cache = {}
        base, head = (index(repo, rev, lib, read, cache) for rev in revisions)
    states = observations(args.base_state, base), observations(args.head_state, head)
    return compare(base, head, evidence, states)


def output_review(args):
    review = build_review(args)
    if args.html:
        write_file(args.html, render_html(review))
    if args.json:
        write_file(args.json, canonical(review))
    if args.format == "html":
        print(render_html(review))
    elif args.format == "json":
        sys.stdout.write(canonical(review))
    else:
        print(render_text(review).rstrip())


def table(args):
    repo = args.repo.resolve()
    revision = resolve(repo, args.ref)
    with grammar() as lib, blob_reader(repo) as read:
        snapshot = index(repo, revision, lib, read, {})
    inventory = table_sites(snapshot, "head")
    if args.name in inventory:
        sites = inventory[args.name]
    else:
        sites = [s for rows in inventory.values() for s in rows if s["target"] == args.name and "-column-" in s["kind"]]
    uncertain = [s for s in unresolved_sites(snapshot, "head")
                 if s["kind"] in {"unresolved-update-target", "unresolved-table-input", "unresolved-functional-columns"}]
    doc = dict(schema_version=1, revision=revision, target=args.name, sites=sites,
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


def main(argv=None):
    parser = argparse.ArgumentParser(prog="qatlas", description="Review q source changes across Git revisions.")
    parser.add_argument("--version", action="version", version=f"Q System Atlas {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    review = sub.add_parser("review", help="Compare two committed trees and attach optional test evidence.")
    review.add_argument("--repo", type=Path, default=Path("."), help="Repository to read (default: current directory).")
    review.add_argument("--base", required=True, help="Base commit or ref.")
    review.add_argument("--head", default="HEAD", help="Head commit or ref (default: HEAD).")
    for side in ("base", "head"):
        review.add_argument(f"--{side}-report", type=Path, help=f"resQ v2 test-results.json for {side}.")
        review.add_argument(f"--{side}-coverage", type=Path, help=f"resQ v2 coverage.json for the same {side} run.")
        review.add_argument(f"--{side}-state", type=Path, help=f"Source-hash-bound scenario observations for {side}.")
    example = sub.add_parser("demo", help="Review the bundled two-revision pricing example.")
    example.add_argument("--keep-repo", type=Path, help="Keep the example Git repository in this new directory.")
    for cmd in (review, example):
        cmd.add_argument("--format", choices=("text", "html", "json"), default="text", help="Standard output format.")
        cmd.add_argument("--html", type=Path, metavar="FILE", help="Also write a standalone HTML review.")
        cmd.add_argument("--json", type=Path, metavar="FILE", help="Also write canonical JSON.")
    lookup = sub.add_parser("table", help="Find recognized table or column reads and writes at a revision.")
    lookup.add_argument("name", help="Exact table or qualified column name, e.g. trade.px.")
    lookup.add_argument("--repo", type=Path, default=Path("."))
    lookup.add_argument("--ref", default="HEAD")
    lookup.add_argument("--format", choices=("text", "json"), default="text")
    args = parser.parse_args(argv)
    try:
        {"review": output_review, "demo": demo, "table": table}[args.command](args)
    except BrokenPipeError:
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"qatlas: {exc}", file=sys.stderr)
        return 1
    return 0
