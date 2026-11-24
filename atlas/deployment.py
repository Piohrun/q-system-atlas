"""Join human-authored deployment identities to process-scoped q source sites."""
from collections import defaultdict
from html import escape
import json
from pathlib import Path
import re

from .analyze import COMPOUND_NAME, SIMPLE_NAME
from .disk_storage import SCOPE, render_sites, summary
from .index import APPLICATION_KINDS, labels
from .lineage import collect_lineage
from .repository import AtlasError

Q_NAME = re.compile(rf"(?:\.{COMPOUND_NAME}|{SIMPLE_NAME})")
SECTIONS = ("tables", "ipc_aliases")


def _label(value):
    return isinstance(value, str) and bool(value.strip()) and value == value.strip() and value.isprintable()


def validate_deployment(data, processes):
    if not isinstance(data, dict) or set(data) - set(SECTIONS):
        raise AtlasError("deployment accepts tables and ipc_aliases objects.")
    result = {}
    for section in SECTIONS:
        mapping = data.get(section, {})
        if not isinstance(mapping, dict):
            raise AtlasError(f"deployment.{section} requires a mapping from processes to q bindings.")
        for process, bindings in mapping.items():
            if process not in processes:
                raise AtlasError(f"Unknown process {process!r} in deployment.{section}.")
            if not isinstance(bindings, dict):
                raise AtlasError(f"Expected an object of bindings at deployment.{section}.{process}.")
            for name, spec in bindings.items():
                if not isinstance(name, str) or not Q_NAME.fullmatch(name):
                    raise AtlasError(f"Expected a literal q binding in deployment.{section}.{process}: {name!r}")
                if section == "ipc_aliases":
                    if not isinstance(spec, str) or spec not in processes:
                        raise AtlasError(f"IPC alias {name} in {process} requires a declared target process.")
                elif (not isinstance(spec, dict) or not spec or set(spec) - {"service", "storage"}
                      or not all(_label(value) for value in spec.values())):
                    raise AtlasError(f"Table {name} in {process} requires a service or storage identity as a nonempty string.")
        result[section] = mapping
    return result


def _declarations(snapshot):
    result = {}
    deployment = snapshot.config.get("deployment", {})
    for section in SECTIONS:
        for process, group in deployment.get(section, {}).items():
            for name, value in group.items():
                result[section, process, name] = {"peer": value} if section == "ipc_aliases" else value
    return result


def _identity(key):
    section, process, name = key
    segments = [s.replace("~", "~0").replace("/", "~1") for s in key]
    return dict(kind=section, process=process, binding=name, manifest=".qatlas.json",
                pointer="/deployment/" + "/".join(segments))


def _source_site(snapshot, path, function, line, column, role):
    lines = snapshot.source_lines.get(path, ())
    snippet = lines[line - 1] if 0 < line <= len(lines) else ""
    return dict(path=path, function=function, line=line, column=column, role=role,
                source=snippet[:600], truncated=len(snippet) > 600)


def _matches(row, filters):
    return all(value is None or row.get(key) == value for key, value in filters.items())


def deployment_changes(base, head):
    left, right = _declarations(base), _declarations(head)
    changes = []
    for key in sorted(left.keys() | right.keys()):
        old, new = left.get(key), right.get(key)
        if old != new:
            changes.append(dict(_identity(key), before=old, after=new,
                                change="added" if old is None else "removed" if new is None else "modified"))
    return changes


def build_deployment(snapshot, *, base=None, process=None, binding=None, service=None, storage=None, peer=None):
    """Read committed declarations and cite recognized source. Never inspect a live process."""
    filters = dict(process=process, binding=binding, service=service, storage=storage, peer=peer)
    decl = _declarations(snapshot)
    sites = defaultdict(list)
    gaps = []

    def attach(section, scopes, name, path, function, line, col, role):
        for scope in scopes:
            key = (section, scope, name)
            if key in decl:
                sites[key].append(_source_site(snapshot, path, function, line, col, role))

    for path, statements in snapshot.top_level.items():
        for entry in statements:
            table = entry.get("table_declaration")
            if table:
                attach("tables", labels(path, snapshot.config["processes"]), table["name"], path, "<top level>",
                       table["line"], table["column"], "literal table declaration")

    lineage = collect_lineage(snapshot)
    for op in lineage["operations"]:
        inputs = [(item, "query input") for item in op["inputs"] if item.get("role") != "records"]
        output = op["destination"]
        if output["kind"] == "named-table":
            role = "conditional in-place target" if op["effect"] == "version-dependent-write" else "named mutation target"
            inputs.append((output, role))
        elif output["kind"] == "named-binding":
            inputs.append((output, "assigned query result"))
        for item, role in inputs:
            if item["kind"] in {"binding", "named-table", "named-binding"} and item.get("resolution") != "invocation-namespace":
                attach("tables", op["processes"], item["name"], op["path"], op["function"],
                       op["line"], op["column"], role)

    for d in snapshot.definitions.values():
        groups = [(d["name"], d["facts"])]
        groups.extend(("<top level>", part["facts"]) for part in d.get("construction_inputs", []))
        for function, facts in groups:
            for fact in facts:
                loc = d["path"], function, fact["line"], fact["column"]
                if fact["kind"] in APPLICATION_KINDS:
                    attach("ipc_aliases", d["processes"], fact["target"], *loc, "application or lookup")
                elif fact["kind"] == "unresolved-peer":
                    name = fact.get("peer_binding")
                    for scope in d["processes"] or [None]:
                        if name and ("ipc_aliases", scope, name) in decl:
                            attach("ipc_aliases", (scope,), name, *loc, "possible asynchronous send")
                        else:
                            why = ("The file has no declared process." if scope is None else
                                   "The handle expression is local or computed." if not name else
                                   "The process has no matching IPC alias.")
                            row = dict(process=scope, binding=name, expression=fact["target"], reason=why,
                                       **_source_site(snapshot, *loc, "unresolved peer"))
                            if _matches(row, filters):
                                gaps.append(row)

    rows = []
    for key, spec in sorted(decl.items()):
        row = dict(_identity(key), **spec)
        if _matches(row, filters):
            # Multiple occurrences on one line have distinct columns. Identical source
            # references produced by multiple input roles need only one citation.
            unique = {(s["path"], s["line"], s["column"], s["role"], s["function"]): s for s in sites[key]}
            rows.append(dict(row, source_sites=[unique[k] for k in sorted(unique)]))
    changes = [] if base is None else [row for row in deployment_changes(base, snapshot)
                                       if any(_matches(dict(row, **side), filters) for side in
                                              (row["before"], row["after"]) if side is not None)]
    # Author-provided storage labels refer to q table bindings. A path spelling cannot establish that mapping.
    paths = [] if any(v is not None for v in (binding, service, storage, peer)) else [
        s for s in lineage["file_sites"] if process is None or process in s["processes"]]
    return dict(schema_version=1, basis="authored deployment declarations with static source candidates",
                revision=snapshot.revision, base=base.revision if base else None,
                declarations=rows, declaration_changes=changes, file_sites=paths, unresolved_peers=sorted(
                    gaps, key=lambda r: (r["path"], r["line"], r["column"], r["process"] or "", r["function"])),
                diagnostics=sorted(snapshot.diagnostics, key=lambda r: (r["path"], r["line"], r["message"])))


def _description(row):
    if row["kind"] == "ipc_aliases":
        return f'{row["process"]} / {row["binding"]} → {row["peer"]} (IPC alias)'
    attrs = ", ".join(f"{key} {row[key]}" for key in ("service", "storage") if key in row)
    return f'{row["process"]} / {row["binding"]} ({attrs})'


def change_description(row):
    def describe(spec):
        if spec is None:
            return "undeclared"
        return ", ".join(f"{key} {val}" for key, val in sorted(spec.items()))
    return (f'{row["process"]} / {row["binding"]} · {row["change"]} · '
            f'{describe(row["before"])} → {describe(row["after"])} · .qatlas.json#{row["pointer"]}')


def _lines(data):
    yield "Deployment declarations · " + data["revision"][:12]
    yield "A source match identifies a possible use. Live table, storage and connection identities require runtime evidence."
    for row in data["declarations"]:
        yield _description(row)
        yield f'  {row["manifest"]}#{row["pointer"]}'
        for site in row["source_sites"]:
            yield f'  {site["path"]}:{site["line"]}:{site["column"]}  {site["role"]} · {site["function"]}'
        if not row["source_sites"]:
            yield "  No matching supported source site in this process."
    if not data["declarations"]:
        yield "No matching deployment declaration."
    if data["base"]:
        yield "Declaration changes since " + data["base"][:12]
        for row in data["declaration_changes"]:
            yield "  " + change_description(row)
        if not data["declaration_changes"]:
            yield "  No matching declaration changes."
    if data.get("file_sites"):
        yield "File access in source"
        yield SCOPE
        for site in data["file_sites"]:
            yield summary(site)
    for site in data["unresolved_peers"]:
        yield f'{site["path"]}:{site["line"]}:{site["column"]}  {site["expression"]} · {site["reason"]}'
    for d in data["diagnostics"]:
        yield f'{d["path"]}:{d["line"]}  {d["message"]}'


def render_deployment_document(data):
    from .render import safe_text
    def e(value):
        return escape(safe_text(value))
    out = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
           '<title>Deployment declarations · Q System Atlas</title><style>body{max-width:75rem;margin:2rem auto;padding:0 1rem;font:1rem/1.5 system-ui}details{padding:1rem 0;border-top:1px solid #aaa}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f1f4f3;padding:.6rem}</style>',
           '<main><h1>Deployment declarations</h1>', f'<p>Revision <code>{e(data["revision"])}</code></p>',
           '<p>Service, storage and peer names come from the committed manifest. Source sites show possible uses.</p>']
    for row in data["declarations"]:
        out.append(f'<details><summary>{e(_description(row))}</summary><p><code>{e(row["manifest"])}#{e(row["pointer"])}</code></p>')
        if not row["source_sites"]:
            out.append('<p>No matching supported source site in this process.</p>')
        for site in row["source_sites"]:
            out.append(f'<p><b>{e(site["role"])}</b> · {e(site["function"])} · <code>{e(site["path"])}:{site["line"]}:{site["column"]}</code></p>'
                       f'<pre>{e(site["source"])}{" …" if site["truncated"] else ""}</pre>')
        out.append('</details>')
    if not data["declarations"]:
        out.append('<p>No matching deployment declaration.</p>')
    if data["base"]:
        out.append(f'<h2>Declaration changes since {e(data["base"][:12])}</h2>')
        for change in data["declaration_changes"]:
            out.append(f'<p>{e(change["process"])} / {e(change["binding"])} · {e(change["change"])}</p>'
                       f'<pre>{e(json.dumps(change["before"], sort_keys=True))} → {e(json.dumps(change["after"], sort_keys=True))}</pre>')
        if not data["declaration_changes"]:
            out.append('<p>No matching declaration changes.</p>')
    out.append(render_sites(data.get("file_sites", [])))
    if data["unresolved_peers"]:
        out.append('<h2>Unresolved peer expressions</h2>')
        for site in data["unresolved_peers"]:
            out.append(f'<p>{e(site["path"])}:{site["line"]} · <code>{e(site["expression"])}</code> · {e(site["reason"])}</p>')
    if data["diagnostics"]:
        out.append('<h2>Source diagnostics</h2>')
        for d in data["diagnostics"]:
            out.append(f'<p>{e(d["path"])}:{d["line"]} · {e(d["message"])}</p>')
    return "".join(out) + "</main></html>\n"


def command(args):
    from .cli import canonical
    from .render import safe_text
    from .workspace import snapshots
    revisions = ([args.base] if args.base else []) + [args.ref]
    snaps = snapshots(args.repo, revisions, args.cache)
    data = build_deployment(snaps[-1], base=snaps[0] if args.base else None,
                            **{k: getattr(args, k) for k in ("process", "binding", "service", "storage", "peer")})
    if args.format == "json":
        print(canonical(data), end="")
    elif args.format == "html":
        print(render_deployment_document(data), end="")
    else:
        print("\n".join(safe_text(line) for line in _lines(data)))


def add_commands(sub):
    cmd = sub.add_parser("deployment", help="Review authored table and IPC identities with their q source candidates.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--base", help="Include changes to the declarations since this Git revision.")
    for key in ("process", "binding", "service", "storage", "peer"):
        cmd.add_argument("--" + key, help="Filter by exact " + key + ".")
    cmd.add_argument("--format", choices=("text", "json", "html"), default="text")
    cmd.set_defaults(action=command)
