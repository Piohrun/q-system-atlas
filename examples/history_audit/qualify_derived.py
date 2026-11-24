"""Read a frozen Atlas build and compare its source evidence over staged Git history."""
import argparse
from collections import Counter
from functools import lru_cache
import gzip
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


HEADS = dict(kx="1daebf73349199b1318649fc2c5656cab2b4a7f2", torq="e901a32e044f14b7d3b3a6a117119ed8c6b36f99")
LENGTHS = dict(kx=579, torq=531)
FAMILIES = ("amend_sites", "file_sites", "timer_declarations", "clone_statements")


def digest(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode()


def sha_file(path):
    return digest(Path(path).read_bytes())


def site_ranges(snap):
    from atlas.amend import sites
    from atlas.disk_storage import file_sites
    for kind, rows in (("amend_sites", sites(snap, None)), ("file_sites", file_sites(snap))):
        for row in rows:
            yield kind, row["path"], row.get("function"), coords(row)
    for path, declarations in snap.timer_sites.items():
        for row in declarations:
            yield "timer_declarations", path, row.get("function"), coords(row)
    for key, segments in snap.clone_statements.items():
        if key in snap.duplicates:
            continue
        path, name = key
        for segment in segments:
            for _, _, line, column, end_line, end_column in segment:
                yield "clone_statements", path, name, (line, column, end_line, end_column)


def coords(row):
    return tuple(row[k] for k in ("line", "column", "end_line", "end_column"))


class OriginalBytes:
    def __init__(self, read):
        # One bounded cache per traversal. Coordinates and blob OID fully identify a range.
        @lru_cache(maxsize=512)
        def lines(oid):
            raw = read(oid)
            return raw.split(b"\n"), digest(raw)

        @lru_cache(maxsize=32768)
        def span(oid, point):
            rows, raw_digest = lines(oid)
            a, x, b, y = point
            if not (1 <= a <= b <= len(rows) and 1 <= x <= len(rows[a-1]) + 1
                    and 1 <= y <= len(rows[b-1]) + 1 and (a, x) < (b, y)):
                raise ValueError(f"Out-of-bounds position {oid} {point}")
            data = (rows[a-1][x-1:y-1] if a == b else
                    b"\n".join([rows[a-1][x-1:], *rows[a:b-1], rows[b-1][:y-1]]))
            data.decode("utf-8")
            return raw_digest, digest(data)
        self.span = span

    def checks(self, snap, counts):
        rows = {kind: [] for kind in FAMILIES}
        for kind, path, owner, point in site_ranges(snap):
            oid = snap.blobs[path]
            # The parsed prefix's last executable line includes its terminator.
            if path in snap.partial_sources and point[2] > snap.partial_sources[path]["terminator_line"]:
                raise ValueError(f"Range enters excluded footer in {snap.revision}:{path} {point}")
            raw_digest, excerpt_digest = self.span(oid, point)
            if raw_digest != snap.hashes[path]:
                raise ValueError(f"Atlas source hash differs from Git at {snap.revision}:{path}")
            rows[kind].append([path, oid, owner or "", *point, excerpt_digest])
        for kind in FAMILIES:
            if counts[kind] != len(rows[kind]):
                raise ValueError(f"Auditor and independent Git scan row counts differ in {kind} at {snap.revision}")
        return {kind: digest(canonical(sorted(rows[kind]))) for kind in FAMILIES}


def load_auditor(atlas):
    sys.path.insert(0, str(atlas))
    filename = atlas / "examples/history_audit.py"
    spec = importlib.util.spec_from_file_location("frozen_history_auditor", filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_history(args):
    atlas = args.atlas.resolve()
    auditor = load_auditor(atlas)
    from atlas.repository import blob_reader, git, resolve
    from atlas.workspace import iter_snapshots
    repo = args.repo.resolve()
    head = resolve(repo, args.ref or HEADS[args.corpus])
    selection = ["--max-count=" + str(args.last)] if args.last else []
    revisions = list(reversed(git(repo, "rev-list", "--first-parent", *selection, head).decode().splitlines()))
    if not args.last and (head != HEADS[args.corpus] or len(revisions) != LENGTHS[args.corpus]):
        raise ValueError("Full first-parent inventory differs from registered head/count")
    if git(repo, "rev-parse", "--is-shallow-repository").strip() != b"false":
        raise ValueError("Full local repository required")
    fresh = sorted({revisions[0], revisions[len(revisions)//2], revisions[-1]})
    results, phases = {}, {}
    with TemporaryDirectory(prefix="atlas-history-qualification-") as scratch:
        cache = Path(scratch) / "grammar.sqlite"
        for phase, batch, disk in (("forward", revisions, cache), ("reverse", revisions[::-1], cache), ("fresh", fresh, None)):
            hashes = {}
            sequences = [[r] for r in batch] if phase == "fresh" else [batch]
            for sequence in sequences:
                with blob_reader(repo) as read:
                    oracle = OriginalBytes(read)
                    for snap in iter_snapshots(repo, sequence, disk):
                        evidence = auditor.inspect(snap, check_derived=True)
                        evidence["raw_git_spans"] = oracle.checks(snap, evidence["counts"])
                        revision = snap.revision
                        if revision in hashes:
                            raise ValueError(f"Unexpected duplicate {revision} in {phase}")
                        if results.setdefault(revision, evidence) != evidence:
                            raise ValueError(f"Per-commit source evidence differs in {phase} at {revision}")
                        hashes[revision] = digest(canonical(evidence))
                        if len(hashes) % 50 == 0 or len(hashes) == len(batch):
                            print(f"{phase} {len(hashes)}/{len(batch)}", file=sys.stderr, flush=True)
            phases[phase] = dict(count=len(hashes), sorted_sha256=digest(canonical(sorted(hashes.items()))))
    totals = Counter()
    for row in results.values():
        totals.update(row["counts"])
    parser_dir = Path(os.environ["QATLAS_PARSER_DIR"])
    cli = shutil.which("tree-sitter")
    evidence = dict(corpus=args.corpus, first=revisions[0], head=head, first_parent_revisions=len(revisions),
                    analyzer=snap.analyzer, phases=phases, fresh=fresh,
                    inventory_digest=auditor.checksum([(r, results[r]["digest"]) for r in revisions]),
                    totals=dict(totals), revisions=[dict(revision=r, **results[r]) for r in revisions])
    source = dict(atlas_commit=args.atlas_commit, audit_sha256=sha_file(atlas / "examples/history_audit.py"),
                  driver_sha256=sha_file(__file__), cli_sha256=sha_file(cli), parser_sha256=sha_file(parser_dir / "q.so"),
                  parser_manifest_sha256=sha_file(parser_dir / "manifest.json"))
    os_release = Path("/etc/os-release").read_text().splitlines()
    host = dict(os=next(v.split("=",1)[1].strip('"') for v in os_release if v.startswith("PRETTY_NAME=")),
                python=platform.python_version(), git=subprocess.check_output(["git","--version"],text=True).strip(),
                machine=platform.machine())
    return dict(evidence=evidence, source=source, host=host)


def compare(args):
    a, b = (json.loads(p.read_text()) for p in (args.fedora, args.el9))
    if not a["host"]["python"].startswith("3.15.") or not b["host"]["python"].startswith("3.9."):
        raise ValueError("Expected Fedora Python 3.15 and EL9 Python 3.9")
    if a["source"] != b["source"]:
        raise ValueError("Analyzer, auditor, driver or parser binaries differ between analyses")
    if a["evidence"] != b["evidence"]:
        aa, bb = a["evidence"]["revisions"], b["evidence"]["revisions"]
        mismatch = next((x["revision"] for x,y in zip(aa,bb) if x != y), "metadata or length")
        raise ValueError(f"Per-platform source evidence differs at {mismatch}")
    evidence = a["evidence"]
    phases = evidence["phases"]
    if phases["forward"] != phases["reverse"] or phases["fresh"]["count"] != len(evidence["fresh"]):
        raise ValueError("Incomplete traversal comparison")
    if args.rows:
        args.rows.write_bytes(gzip.compress(canonical(evidence["revisions"]) + b"\n", mtime=0))
    return dict(schema_version=1, conditions=a["source"], fedora=a["host"], el9=b["host"],
                checks={k:v for k,v in evidence.items() if k != "revisions"},
                matching_per_revision_rows=len(evidence["revisions"]),
                revision_rows_sha256=digest(canonical(evidence["revisions"])),
                compressed_rows_sha256=sha_file(args.rows) if args.rows else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    one = cmds.add_parser("run")
    one.add_argument("--atlas", type=Path, required=True, help="Immutable checkout or archive with the auditor")
    one.add_argument("--atlas-commit", required=True)
    one.add_argument("--repo", type=Path, required=True)
    one.add_argument("--corpus", required=True, choices=HEADS)
    one.add_argument("--ref", help="Slice terminus")
    one.add_argument("--last", type=int, help="Count in a smoke slice")
    pair = cmds.add_parser("compare")
    pair.add_argument("--fedora", required=True, type=Path)
    pair.add_argument("--el9", required=True, type=Path)
    pair.add_argument("--rows", type=Path, help="Write the matched per-revision rows as deterministic gzip")
    args = parser.parse_args()
    if args.command == "run" and args.last is not None and args.last < 1:
        parser.error("--last must be positive")
    result = check_history(args) if args.command == "run" else compare(args)
    print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
