"""Index q script load sites without resolving or executing process-local commands."""
from collections import defaultdict
from pathlib import PurePosixPath
import re

from .analyze import field, line, local_names, parts

NOTES = {
    "relative-script": "q resolves relative paths from its runtime working directory and configured search locations. Each listed file matches the literal path suffix in this revision.",
    "parent-relative": "The parent-directory traversal depends on the process working directory.",
    "environment": "The load expression contains an environment lookup or a variable-like path. Expansion and its result are unverified.",
    "absolute": "An absolute deployment path has no established mapping to this Git revision.",
    "directory-or-resource": "q can load a directory, database or another resource. The argument does not establish a particular .q script.",
    "dynamic-path": "The load command constructs its argument at runtime.",
    "dynamic-command": "The system argument is computed. It could be a load or another command.",
    "unsupported-path": "The path spelling is outside the supported literal form.",
}


def _literal(node, source):
    if node is None or node.tag not in {"string", "char"}:
        return None
    raw = source.text(node)
    return raw[1:-1] if raw.startswith('"') and raw.endswith('"') else None


def _system(node, source):
    """Return the load argument and its static category, or None for a known non-load."""
    if source.text(field(node, "function")) != "system":
        return None
    arg = field(node, "parameter1")
    params = field(node, "parameters")
    if params is not None:
        items = parts(params)
        if len(items) != 1:
            return None
        arg = items[0]
    if arg is None:
        return None
    literal = _literal(arg, source)
    if literal is not None:
        match = re.fullmatch(r"l(?:\s+(.*))?", literal, re.DOTALL)
        return ((match.group(1) or "").strip(), None) if match else None

    # Only a fixed first operand of comma establishes the start of a command.
    if arg.tag == "func_app" and source.text(field(arg, "function")) == ",":
        prefix = _literal(field(arg, "parameter1"), source)
        if prefix and re.match(r"^l\s", prefix):
            getenv = any(source.text(field(n, "function")) == "getenv" for n in arg.iter("func_app"))
            return (source.text(arg), "environment" if getenv else "dynamic-path")
        if prefix and re.match(r"^\S+\s", prefix):
            return None
    return source.text(arg), "dynamic-command"


def scan_loads(source, root):
    """Use AST command/application nodes only. Skip intra-lambda shadowing of system."""
    result = []
    pending = [(root, False)]
    while pending:
        node, shadowed = pending.pop()
        if node.tag == "func_definition":
            body = field(node, "body")
            if body is not None:
                pending.append((body, "system" in local_names(source, body, field(node, "parameters"))))
            continue
        site = None
        if node.tag == "system_command" and source.text(field(node, "command")) == "\\l":
            site = (source.text(node)[2:].strip(), None)
        elif node.tag == "func_app" and not shadowed:
            site = _system(node, source)
        if site is not None:
            target, kind = site
            result.append({"line": line(node), "column": int(node.attrib["scol"]) + 1,
                           "source": source.text(node), "target": target, "kind": kind})
        pending.extend((child, shadowed) for child in reversed(node))
    return result


def prefix_loads(source, root, first_error_row):
    """Retain standalone top-level commands strictly before an AST recovery site."""
    result = []
    if root is None:
        return result
    for node in root:
        row = int(node.get("srow"))
        if row >= first_error_row:
            break
        if (node.tag != "system_command" or node.get("scol") != "0" or
                node.get("erow") != node.get("srow") or source.text(field(node, "command")) != "\\l"):
            continue
        start = source.offsets[row]
        end = source.offsets[row + 1] if row + 1 < len(source.offsets) else len(source.data)
        raw = source.text(node)
        if source.data[start:end].rstrip() == raw.rstrip().encode():
            result.append({"line": row + 1, "column": 1, "source": raw, "target": raw[2:].strip(),
                           "kind": None, "basis": "complete-command-before-recovery"})
    return result


def _path_kind(target):
    if "$" in target or target.startswith("~") or re.search(r"%[^%]+%", target):
        return "environment"
    if target.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", target):
        return "absolute"
    if not target.endswith(".q"):
        return "directory-or-resource"
    # Keep unsupported quoting, escaping and special components unresolved.
    if not re.fullmatch(r"[A-Za-z0-9_./+\-]+", target):
        return "unsupported-path"
    if ".." in PurePosixPath(target).parts:
        return "parent-relative"
    return "relative-script"


def script_dependencies(snapshot):
    files = {}
    by_name = defaultdict(list)
    for path in sorted(snapshot.blobs):
        files[path] = {"path": path, "indexed": path not in snapshot.unavailable,
                       "loads": [], "referenced_by": []}
        if path in snapshot.partial_sources:
            files[path]["partial_source"] = snapshot.partial_sources[path]
        by_name[PurePosixPath(path).name].append(path)
    for path, sites in sorted(snapshot.load_sites.items()):
        for site in sites:
            target = site["target"]
            kind = site["kind"] or _path_kind(target)
            candidates = []
            if kind == "relative-script":
                suffix = PurePosixPath(target)
                candidates = [p for p in by_name[suffix.name]
                              if p == str(suffix) or p.endswith("/" + str(suffix))]
            row = dict(site, kind=kind, reason=NOTES[kind], candidates=candidates)
            files[path]["loads"].append(row)
            for candidate in candidates:
                files[candidate]["referenced_by"].append({"path": path, "line": site["line"],
                    "column": site["column"], "candidate_count": len(candidates)})
    return list(files.values())
