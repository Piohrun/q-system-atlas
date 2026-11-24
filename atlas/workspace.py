"""Offline parser setup, immutable snapshots, and optional reusable parse results."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from . import __version__
from .index import index
from .prepare_parser import SOURCES, compile_grammar, require_tool, verify_bundle
from .repository import AtlasError, blob_reader, resolve

PACKAGE = Path(__file__).resolve().parent


@contextmanager
def grammar():
    require_tool("git")
    require_tool("tree-sitter")
    prepared = os.environ.get("QATLAS_PARSER_DIR")
    if prepared is not None:
        yield verify_bundle(Path(prepared))
        return
    with TemporaryDirectory(prefix="qatlas-parser-") as tmp:
        library = Path(tmp) / "q.so"
        compile_grammar(library)
        yield library


def rule_key(parser_version=None):
    key = hashlib.sha256(b"atlas-blob-cache-v1")
    key.update(parser_version or subprocess.check_output(["tree-sitter", "--version"]))
    # Include authored Python modules as well as the grammar. A change in a helper
    # used by the extractor invalidates old rows even before a release version bump.
    for file in sorted([*PACKAGE.glob("*.py"), *(p for p in SOURCES.rglob("*") if p.is_file())]):
        key.update(file.relative_to(PACKAGE.parent).as_posix().encode() + b"\0")
        key.update(hashlib.sha256(file.read_bytes()).digest())
    return key.hexdigest()


class ParseCache:
    """SQLite contains JSON from local source analysis. It never stores executable code."""
    def __init__(self, db, rules):
        self.db = db
        self.rules = rules
        self.pending = []

    def get(self, oid):
        row = self.db.execute("SELECT result FROM qatlas_parse WHERE rules=? AND oid=?", (self.rules, oid)).fetchone()
        if row is None:
            return None
        try:
            result = json.loads(row[0])
            if isinstance(result, dict) and isinstance(result.get("definitions"), list) and isinstance(result.get("diagnostics"), list):
                return result
        except (ValueError, UnicodeError):
            pass
        return None

    def put(self, oid, result):
        self.pending.append((self.rules, oid, json.dumps(result, separators=(",", ":"), ensure_ascii=True)))
        if len(self.pending) >= 64:
            self.flush()

    def flush(self):
        if self.pending:
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO qatlas_parse VALUES (?, ?, ?)", self.pending)
            self.pending.clear()


@contextmanager
def open_cache(path, rules=None):
    try:
        db = sqlite3.connect(path, timeout=30)
        try:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS qatlas_parse (rules TEXT NOT NULL, oid TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(rules, oid)) WITHOUT ROWID")
            cache = ParseCache(db, rules or rule_key())
            yield cache
            cache.flush()
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise AtlasError(f"Cannot use Atlas cache {path}: {exc}") from exc


def snapshots(repo: Path, refs, cache_path=None, *, library=None):
    """Resolve refs first, then share one grammar build and parsed blobs across revisions."""
    repo = Path(repo).resolve()
    revisions = [resolve(repo, ref) for ref in refs]
    return list(iter_snapshots(repo, revisions, cache_path, library=library))


def iter_snapshots(repo, revisions, cache_path=None, *, library=None):
    """Stream already resolved revisions, reusing a grammar and the preceding tree's parsed blobs."""
    cache = {}
    with (nullcontext(library) if library is not None else grammar()) as lib, blob_reader(repo) as read:
        version = subprocess.check_output(["tree-sitter", "--version"])
        rules = rule_key(version)
        provenance = dict(atlas_version=__version__, parser_cli=version.decode().strip(), rules_sha256=rules)
        with (open_cache(cache_path, rules) if cache_path else nullcontext()) as disk:
            for revision in revisions:
                result = index(repo, revision, lib, read, cache, persist=disk)
                result.analyzer = provenance
                yield result
                keep = set(result.blobs.values())
                cache = {oid: parsed for oid, parsed in cache.items() if oid in keep}
                del result


def snapshot(repo: Path, ref: str, cache_path=None):
    return snapshots(repo, [ref], cache_path)[0]
