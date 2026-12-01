"""Check the local toolchain, and optionally a checkout and a resQ output directory, before a review."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import __version__
from .repository import AtlasError

TESTED_TREE_SITTER = "0.26.11"
OK, NOTE, FAIL = "ok", "note", "FAIL"


def _version(tool):
    try:
        proc = subprocess.run([tool, "--version"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, str(exc)
    lines = (proc.stdout or proc.stderr).strip().splitlines()
    return (lines[0] if lines and proc.returncode == 0 else None), (lines[0] if lines else f"exit status {proc.returncode}")


def toolchain():
    """Yield (status, subject, detail). A FAIL prevents indexing on this host."""
    yield OK, "Q System Atlas", __version__
    current = ".".join(map(str, sys.version_info[:3]))
    yield (OK if sys.version_info >= (3, 9) else FAIL), "python", f"{current} (3.9 or later is required)"
    usable = True
    for tool in ("git", "tree-sitter"):
        if not shutil.which(tool):
            usable = False
            yield FAIL, tool, "not found on PATH. See docs/offline-parser.md and docs/toolchain.md."
            continue
        version, detail = _version(tool)
        if version is None:
            usable = False
            yield FAIL, tool, f"did not report a version: {detail}"
        elif tool == "tree-sitter" and TESTED_TREE_SITTER not in version.split():
            yield NOTE, tool, f"{version}. Atlas is tested with {TESTED_TREE_SITTER}; the parse probe below decides."
        else:
            yield OK, tool, version
    if not usable:
        return
    from .analyze import analyze_file
    from .prepare_parser import compile_grammar, verify_bundle
    prepared = os.environ.get("QATLAS_PARSER_DIR")
    try:
        if prepared is not None:
            verify_bundle(Path(prepared))
            yield OK, "q parser", f"prepared bundle verified at {prepared}"
            return
        if not shutil.which("cc"):
            yield FAIL, "q parser", ("no C compiler (cc) and QATLAS_PARSER_DIR is unset. Prepare a parser on a "
                                     "compatible host with `qatlas prepare-parser --out DIR` and set QATLAS_PARSER_DIR.")
            return
        with TemporaryDirectory(prefix="qatlas-doctor-") as tmp:
            library = Path(tmp) / "q.so"
            compile_grammar(library)
            result = analyze_file(b".atlasprobe.identity:{[x] x};\n", library)
        if result.get("withheld") or [row["name"] for row in result["definitions"]] != [".atlasprobe.identity"]:
            yield FAIL, "q parser", "the compiled grammar did not recognize a named q function"
        else:
            yield OK, "q parser", "compiled with cc and parsed a named q function"
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        yield FAIL, "q parser", str(exc).replace(" Run `qatlas doctor` to check the installed toolchain.", "")


def checkout(repo, ref):
    from .repository import entries, git, manifest, resolve
    try:
        revision = resolve(repo, ref)
    except AtlasError as exc:
        yield FAIL, "repository", str(exc)
        return
    yield OK, "repository", f"{ref} is {revision}"
    if git(repo, "rev-parse", "--is-shallow-repository").strip() == b"true":
        yield NOTE, "repository", ("shallow clone. A review needs both commits: fetch the base commit, "
                                   "or the target branch history for --merge-base.")
    try:
        files = entries(repo, revision)
    except AtlasError as exc:
        yield FAIL, "q sources", str(exc)
        return
    sources = [entry for entry in files if entry.path != ".qatlas.json"]
    yield (OK if sources else NOTE), "q sources", f"{len(sources)} tracked .q files"
    declared = next((entry for entry in files if entry.path == ".qatlas.json"), None)
    committed = git(repo, "cat-file", "blob", declared.oid) if declared is not None else None
    if declared is None:
        yield NOTE, ".qatlas.json", "absent. Process names, owners and walkthroughs are optional (docs/explorer.md)."
    else:
        try:
            manifest(committed)
            yield OK, ".qatlas.json", "valid at this revision"
        except AtlasError as exc:
            yield FAIL, ".qatlas.json", str(exc)
    # Atlas reads committed files only. An author still wants the edited manifest checked before committing it.
    local = Path(git(repo, "rev-parse", "--show-toplevel").decode().rstrip("\n")) / ".qatlas.json"
    try:
        edited = local.read_bytes() if local.is_file() and not local.is_symlink() else None
    except OSError:
        edited = None
    if edited is not None and edited != committed:
        try:
            manifest(edited)
            yield NOTE, ".qatlas.json", "the working copy differs from this revision and is valid. Commit it for a review to use it."
        except AtlasError as exc:
            yield FAIL, ".qatlas.json", f"working copy: {exc}"


def results(directory, repo, ref):
    """Say how a review of this revision would bind a resQ output directory."""
    from .evidence import VERIFIED_RESQ_BINDINGS, _display, load_evidence
    from .evidence_manifest import _results_directory
    from .repository import resolve
    from .test_source import unsupported_framework
    try:
        fields = {}
        _results_directory("selected", directory, fields)
        revision = resolve(repo, ref)
        names = ", ".join(path.name for path in fields.values())
        yield OK, "resQ results", f"found {names}"
        if "report" in fields:
            from .repository import entries
            run = load_evidence(fields["report"], fields.get("coverage"), revision,
                                {entry.path for entry in entries(repo, revision)})
            status = OK if run["revision_binding"] in VERIFIED_RESQ_BINDINGS else NOTE
            yield status, "resQ report", f'{len(run["tests"])} executions · {run["binding"]}'
            info = next((test["resq_source"] for test in run["tests"] if "resq_source" in test), None)
            if info and (reason := unsupported_framework(info)):
                yield NOTE, "resQ report", reason
            for limitation in run["limitations"]:
                yield NOTE, "resQ report", limitation
        if "mutation" in fields:
            import json
            import math
            document = json.loads(fields["mutation"].read_bytes())
            vcs = document.get("vcs") if isinstance(document, dict) else None
            ci = document.get("ci") if isinstance(document, dict) else None
            summary = document.get("summary") if isinstance(document, dict) else None
            suffix_parts = []
            if isinstance(summary, dict) and type(summary.get("score")) in (int, float) and math.isfinite(summary["score"]):
                suffix_parts.append(f'score {summary["score"]:.1f}%')
            if isinstance(document, dict) and isinstance(document.get("runId"), str) and document["runId"].strip():
                suffix_parts.append(f'run {_display(document["runId"])[:64]}')
            suffix = (" · " + " · ".join(suffix_parts)) if suffix_parts else ""
            ci_sha = ci.get("commitSha") if isinstance(ci, dict) and isinstance(ci.get("commitSha"), str) else ""
            if ci_sha and ci_sha.lower() != revision:
                yield FAIL, "resQ mutation", f'ci.commitSha records commit {_display(ci_sha)[:64]}; {ref} is {revision}'
            elif not isinstance(vcs, dict) or vcs.get("status") != "ok":
                yield NOTE, "resQ mutation", ("records no commit. Survivors are listed without source links unless "
                                              f"a receipt is supplied (docs/review-followons.md).{suffix}")
            elif str(vcs.get("sha", "")).lower() != revision:
                yield FAIL, "resQ mutation", f'records commit {_display(str(vcs.get("sha")))[:64]}; {ref} is {revision}'
            elif vcs.get("dirty") is not False:
                yield NOTE, "resQ mutation", f"a tracked file differed from the commit. Survivors stay unlinked.{suffix}"
            else:
                yield OK, "resQ mutation", f"records this commit with a clean tree{suffix}"
    except (OSError, ValueError) as exc:
        yield FAIL, "resQ results", str(exc)


def doctor(args):
    rows = list(toolchain())
    if args.repo is not None:
        rows += checkout(args.repo.resolve(), args.ref)
    if args.results is not None:
        if args.repo is None:
            raise AtlasError("--results needs --repo so the recorded commit can be compared.")
        rows += results(args.results, args.repo.resolve(), args.ref)
    width = max(len(subject) for _, subject, _ in rows)
    for status, subject, detail in rows:
        print(f"{status:<4}  {subject:<{width}}  {detail}")
    failures = sum(status == FAIL for status, _, _ in rows)
    if failures:
        raise AtlasError(f"{failures} check(s) failed.")


def add_commands(sub):
    cmd = sub.add_parser("doctor", help="Check the toolchain, and optionally a checkout and resQ results, before a review.")
    cmd.add_argument("--repo", type=Path, help="Also check this checkout: revision, clone depth, q files and .qatlas.json.")
    cmd.add_argument("--ref", default="HEAD", help="Revision to check in --repo (default: HEAD).")
    cmd.add_argument("--results", type=Path, metavar="DIR",
                     help="Also report how a resQ output directory binds to --ref.")
    cmd.set_defaults(action=doctor)
