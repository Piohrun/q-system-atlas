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
    review, indexed, trace = review_context(args)
    base, head = indexed
    project = build_explorer(head, review["evidence"]["head"], trace)
    lineage = collect_lineage(head)
    duplicates = find_duplicates(head)
    docs = {}
    links = []

    def report(title, stem, data, render):
        links.append(dict(title=title, href=stem + ".html"))
        docs[stem + ".html"] = linked_page(render(data))
        docs["data/" + stem + ".json"] = canonical(data)

    report("Change review", "review", review, render_html)
    report("Data lineage", "lineage", lineage, render_lineage_document)
    if trace:
        report("Runtime replay", "trace", trace, render_runtime_document)
    if all(profile_inputs):
        from .profile_runs import build_profile_report
        from .profile_runs_view import render_html as render_profiles
        profiles = build_profile_report(args.repo, base.revision, head.revision, *profile_inputs, indexed=indexed)
        report("Repeated profiles", "profiles", profiles, render_profiles)
    report("Duplicate candidates", "duplicates", duplicates, render_duplicates)
    for tour in project["tours"]:
        if all(step["function"] is not None for step in tour["steps"]):
            docs["walkthrough.tour"] = canonical(tour_document(project, tour["title"]))
            links.append(dict(title="Download CodeTour", href="walkthrough.tour"))
            break
    project["related"] = links
    docs["data/system.json"] = canonical(project)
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
        args.workload = EXAMPLES / "profiles/workload.json"
        args.base_run = sorted((EXAMPLES / "profiles/runs").glob("base-*.json"))
        args.head_run = sorted((EXAMPLES / "profiles/runs").glob("head-*.json"))
        bundle(args)


def add_commands(sub):
    real = sub.add_parser("bundle", help="Build a browsable offline review and canonical JSON for a project.")
    add_review_inputs(real)
    real.add_argument("--workload", type=Path, help="Workload descriptor for the optional repeated profile comparison.")
    for side in ("base", "head"):
        real.add_argument(f"--{side}-run", nargs="+", action="extend", type=Path, metavar="FILE",
                          help=f"Workload-bound repeated profile captures at the {side} revision.")
    real.add_argument("--out", type=Path, required=True, help="Destination directory for this immutable review.")
    real.set_defaults(action=bundle)
    demo = sub.add_parser("system-demo", help="Build the trading-system example with captured runtime and test evidence.")
    demo.add_argument("--out", type=Path, required=True, help="Destination directory for the example review.")
    demo.add_argument("--keep-repo", type=Path, help="Create the example Git repository at this new path.")
    demo.set_defaults(action=system_demo)
