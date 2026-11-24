"""Build one in-memory index from a Git tree. Parsed blobs are shared between revisions."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
import hashlib

from .analyze import analyze_file
from .repository import AtlasError, entries, manifest


@dataclass
class Snapshot:
    revision: str
    blobs: dict = field(default_factory=dict)
    hashes: dict = field(default_factory=dict)
    source_lines: dict = field(default_factory=dict)
    definitions: dict = field(default_factory=dict)
    groups: dict = field(default_factory=lambda: defaultdict(list))
    top_level: dict = field(default_factory=dict)
    unavailable: set = field(default_factory=set)
    duplicates: set = field(default_factory=set)
    diagnostics: list = field(default_factory=list)

    def note(self, path, line, message):
        self.diagnostics.append(dict(path=path, line=line, message=message))


def labels(value, patterns):
    return sorted(label for label, choices in patterns.items() if any(
        fnmatchcase(value, choice) for choice in choices))


def index(repo, revision, library, read, cache):
    files = entries(repo, revision)
    config_entry = next((f for f in files if f.path == ".qatlas.json"), None)
    if config_entry and (config_entry.mode == "120000" or config_entry.size > 1024 * 1024):
        raise AtlasError(f"{revision[:12]}: .qatlas.json must be a regular file under 1 MiB")
    config = manifest(read(config_entry.oid) if config_entry else None)
    snap = Snapshot(revision)
    for entry in files:
        if entry == config_entry:
            continue
        path = entry.path
        snap.blobs[path] = entry.oid
        if entry.mode == "120000" or entry.size > 4 * 1024 * 1024:
            snap.unavailable.add(path)
            snap.note(path, 1, "Symbolic link or source over 4 MiB. This file was skipped.")
            continue
        if entry.oid not in cache:
            data = read(entry.oid)
            try:
                source = data.decode("utf-8")
            except UnicodeDecodeError:
                source = None
            if source is None or "\x00" in source:
                parsed = {"definitions": [], "withheld": True,
                          "diagnostics": [{"line": 1, "message": "Source must be UTF-8 text without NUL bytes."}]}
            else:
                parsed = analyze_file(data, library)
            cache[entry.oid] = (parsed, (source or "").split("\n"), hashlib.sha256(data).hexdigest())
        parsed, lines, snap.hashes[path] = cache[entry.oid]
        snap.source_lines[path] = lines
        for diagnostic in parsed["diagnostics"]:
            snap.note(path, diagnostic["line"], diagnostic["message"])
        if parsed.get("withheld"):
            snap.unavailable.add(path)
        snap.top_level[path] = parsed.get("top_level", [])
        processes = labels(path, config["processes"])
        counts = Counter(d["name"] for d in parsed["definitions"])
        for d in parsed["definitions"]:
            key = (path, d["name"])
            if counts[d["name"]] > 1:
                if key not in snap.duplicates:
                    snap.note(path, d["line"], f'{d["name"]} is defined repeatedly here. Its active definition depends on execution order.')
                    snap.duplicates.add(key)
                continue
            definition = dict(d, path=path, source="\n".join(lines[d["line"]-1:d["end_line"]]),
                              processes=processes, capabilities=labels(d["name"], config["capabilities"]))
            snap.definitions[key] = definition
            snap.groups[d["name"]].append(definition)
    for name, definitions in sorted(snap.groups.items()):
        ambiguous = len(definitions) > 1 or any(key[1] == name for key in snap.duplicates)
        for d in definitions:
            d["ambiguous"] = ambiguous
        if ambiguous:
            first = definitions[0]
            snap.note(first["path"], first["line"], f"{name} has multiple source definitions. Use file-specific evidence to distinguish them.")
    return snap
