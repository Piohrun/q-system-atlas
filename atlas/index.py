"""Build one in-memory index from a Git tree. Parsed blobs are shared between revisions."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import hashlib
from typing import Optional

from .analyze import analyze_batch
from .repository import AtlasError, INVALID_SOURCE, entries, manifest, source_skip_reason
from .script_text import read_q_text


@dataclass
class Snapshot:
    revision: str
    config: dict = field(default_factory=dict)
    analyzer: dict = field(default_factory=dict)
    load_contexts: dict = field(default_factory=dict)
    manifest_blob: Optional[str] = None
    blobs: dict = field(default_factory=dict)
    hashes: dict = field(default_factory=dict)
    source_lines: dict = field(default_factory=dict)
    definitions: dict = field(default_factory=dict)
    groups: dict = field(default_factory=lambda: defaultdict(list))
    table_shapes: dict = field(default_factory=dict)
    top_level: dict = field(default_factory=dict)
    timer_sites: dict = field(default_factory=dict)
    clone_statements: dict = field(default_factory=dict)
    clone_omissions: set = field(default_factory=set)
    load_sites: dict = field(default_factory=dict)
    runtime_bindings: dict = field(default_factory=dict)
    unavailable: set = field(default_factory=set)
    unreadable: dict = field(default_factory=dict)
    partial_sources: dict = field(default_factory=dict)
    duplicates: set = field(default_factory=set)
    diagnostics: list = field(default_factory=list)
    modes: dict = field(default_factory=dict)

    def note(self, path, line, message):
        self.diagnostics.append(dict(path=path, line=line, message=message))


def source_coverage(snap):
    withheld = snap.unavailable
    partial = snap.partial_sources.keys() - withheld
    return dict(tracked=len(snap.blobs), fully_indexed=len(snap.blobs) - len(withheld) - len(partial),
                prefix_indexed=len(partial), withheld=len(withheld))


def labels(value, patterns):
    return sorted(label for label, choices in patterns.items() if any(
        fnmatchcase(value, choice) for choice in choices))


APPLICATION_KINDS = {"application-candidate", "call-candidate", "iterator-application-candidate"}
SYSTEM_NAMESPACES = {".h", ".j", ".m", ".Q", ".q", ".z"}


def candidate_definitions(snapshot, caller, target):
    """A missing process declaration leaves compatibility open."""
    scopes = caller["processes"]
    return [definition for definition in snapshot.groups.get(target, [])
            if not scopes or not definition["processes"] or not set(scopes).isdisjoint(definition["processes"])]


def application_gap(snapshot, fact):
    target = fact["target"]
    definitions = snapshot.groups.get(target, [])
    if definitions:
        return dict(fact, kind="unresolved-application-other-process",
                    other_definitions=[{"path": d["path"], "processes": d["processes"]} for d in definitions])
    if target.startswith(".") and "." + target.split(".", 2)[1] in SYSTEM_NAMESPACES:
        return dict(fact, kind="unresolved-system-namespace-application")
    return dict(fact, kind="unresolved-application")


def resolve_applications(snapshot):
    """Derive scope-sensitive gaps on the revision's definition, never its cached blob."""
    for caller in snapshot.definitions.values():
        gaps = []
        for fact in caller["facts"]:
            if fact["kind"] in APPLICATION_KINDS and not candidate_definitions(snapshot, caller, fact["target"]):
                gaps.append(application_gap(snapshot, fact))
        if gaps:
            caller["application_gaps"] = gaps
        if "construction_inputs" in caller:
            inputs = []
            for item in caller["construction_inputs"]:
                facts = []
                for fact in item["facts"]:
                    if fact["kind"] in APPLICATION_KINDS:
                        matches = candidate_definitions(snapshot, caller, fact["target"])
                        if not matches:
                            facts.append(application_gap(snapshot, fact))
                        fact = dict(fact, candidates=[{"name": d["name"], "path": d["path"], "line": d["line"]} for d in matches])
                    facts.append(fact)
                inputs.append(dict(item, facts=facts))
            caller["construction_inputs"] = inputs


def facts_with_application_gaps(definition):
    gaps = definition.get("application_gaps")
    if not gaps:
        return definition["facts"]
    return sorted(definition["facts"] + gaps, key=lambda f: (f["line"], f["column"], f["kind"], f["target"]))


def _cache_sources(files, library, read, cache, persist):
    pending = {}
    length = 0

    def flush():
        if not pending:
            return
        for oid, parsed in zip(pending, analyze_batch([data for data, _, _ in pending.values()], library)):
            _, lines, digest = pending[oid]
            cache[oid] = parsed, lines, digest
            if persist and not parsed.get("transient"):
                persist.put(oid, parsed)
        pending.clear()

    for entry in files:
        oid = entry.oid
        if entry.path == ".qatlas.json" or source_skip_reason(entry) or oid in cache or oid in pending:
            continue
        data = read(oid)
        source, partial = read_q_text(data)
        lines, digest = (source or "").split("\n"), hashlib.sha256(data).hexdigest()
        if source is None:
            parsed = {"definitions": [], "withheld": True, "unreadable": INVALID_SOURCE,
                      "diagnostics": [{"line": 1, "message": INVALID_SOURCE}]}
        else:
            parsed = persist.get(oid) if persist else None
        if parsed is not None:
            cache[oid] = parsed, lines, digest
            continue
        if partial or length + len(data) > 256 * 1024 or len(pending) >= 24:
            flush()
            length = 0
        pending[oid] = data, lines, digest
        length += len(data)
        if partial:
            flush()
            length = 0
    flush()


def index(repo, revision, library, read, cache, *, persist=None):
    files = entries(repo, revision)
    config_entry = next((f for f in files if f.path == ".qatlas.json"), None)
    if config_entry and (config_entry.mode == "120000" or config_entry.size > 1024 * 1024):
        raise AtlasError(f"{revision[:12]}: .qatlas.json must be a regular file under 1 MiB")
    try:
        config = manifest(read(config_entry.oid) if config_entry else None)
    except AtlasError as exc:
        # A review reads the manifest of each revision. Say which commit holds the rejected one.
        raise AtlasError(f"{exc} (at revision {revision[:12]})") from exc
    snap = Snapshot(revision, config=config, manifest_blob=config_entry.oid if config_entry else None)
    _cache_sources(files, library, read, cache, persist)
    for entry in files:
        if entry == config_entry:
            continue
        path = entry.path
        snap.blobs[path] = entry.oid
        snap.modes[path] = entry.mode
        reason = source_skip_reason(entry)
        if reason:
            snap.unavailable.add(path)
            snap.unreadable[path] = reason
            snap.note(path, 1, reason)
            continue
        parsed, lines, snap.hashes[path] = cache[entry.oid]
        if parsed.get("unreadable"):
            snap.unreadable[path] = parsed["unreadable"]
        if parsed.get("partial_source"):
            snap.partial_sources[path] = dict(parsed["partial_source"], oid=entry.oid)
        snap.source_lines[path] = lines
        for diagnostic in parsed["diagnostics"]:
            snap.note(path, diagnostic["line"], diagnostic["message"])
        if parsed.get("withheld"):
            snap.unavailable.add(path)
        snap.table_shapes[path] = parsed.get("table_shapes", [])
        for name, segments in parsed.get("clone_statements", {}).items():
            snap.clone_statements[path, name] = segments
        snap.clone_omissions.update((path,name) for name in parsed.get("clone_omissions", []))
        if parsed.get("timer_sites"):
            snap.timer_sites[path] = parsed["timer_sites"]
        snap.top_level[path] = parsed.get("top_level", [])
        snap.load_sites[path] = parsed.get("load_sites", [])
        for statement in snap.top_level[path]:
            for row in statement.get("guarded", []):
                record = {k: row[k] for k in ("line", "column", "end_line", "end_column", "source", "guards")}
                snap.runtime_bindings.setdefault((path, row["name"]), []).append(dict(record, path=path))
            if "runtime_binding" in statement:
                key = path, statement["runtime_binding"]
                span = {k: statement[k] for k in ("line", "column", "end_line", "end_column")}
                snap.runtime_bindings.setdefault(key, []).append(dict(path=path, source=statement["text"], **span))
        processes = labels(path, config["processes"])
        counts = Counter(d["name"] for d in parsed["definitions"])
        for d in parsed["definitions"]:
            key = (path, d["name"])
            if counts[d["name"]] > 1:
                if key not in snap.duplicates:
                    snap.note(path, d["line"], f'{d["name"]} is defined repeatedly here. Its active definition depends on execution order.')
                    snap.duplicates.add(key)
                continue
            definition = dict(d, path=path,
                              processes=processes, capabilities=labels(d["name"], config["capabilities"]))
            snap.definitions[key] = definition
            snap.groups[d["name"]].append(definition)
    for name, definitions in sorted(snap.groups.items()):
        ambiguous = len(definitions) > 1 or any(key[1] == name for key in snap.duplicates)
        for d in definitions:
            d["ambiguous"] = ambiguous or bool(d.get("reassigned_in_file") or d.get("conditionally_reassigned"))
            if d.get("reassigned_in_file"):
                snap.note(d["path"], d["line"], f"{name} also has a non-lambda assignment in this file. "
                          "A function hit identified only by path and name cannot select this body.")
            if d.get("conditionally_reassigned"):
                snap.note(d["path"], d["line"], f"{name} also has a guarded assignment in this file. "
                          "A function hit identified only by path and name cannot select a body.")
        if ambiguous:
            first = definitions[0]
            snap.note(first["path"], first["line"], f"{name} has multiple source definitions. Use file-specific evidence to distinguish them.")
    resolve_applications(snap)
    from .return_keys import resolve as resolve_return_keys
    resolve_return_keys(snap)
    if config.get("load_contexts"):
        from .load_context import model_contexts
        snap.load_contexts = model_contexts(snap, read, library)
    return snap
