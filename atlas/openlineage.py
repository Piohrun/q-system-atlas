"""Export revision-scoped q source relationships as offline OpenLineage JobEvents."""
from base64 import urlsafe_b64encode
from collections import defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

from . import __version__
from .repository import AtlasError

BASE = "https://openlineage.io/spec/2-0-2/OpenLineage.json#/$defs/"
FACETS = "https://openlineage.io/spec/facets/"
COLUMN = FACETS + "1-2-0/ColumnLineageDatasetFacet.json#/$defs/ColumnLineageDatasetFacet"
DOC = FACETS + "1-1-0/DocumentationJobFacet.json#/$defs/DocumentationJobFacet"
PRODUCER = "urn:q-system-atlas:" + __version__
NAMED = {"binding", "named-table", "named-binding"}
INDIRECT = {"group": "GROUP_BY", "filter": "FILTER", "join-key": "JOIN"}


def _compact(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def events_jsonl(events):
    return "".join(_compact(event) + "\n" for event in events)


def _resolved(item):
    return item["kind"] in NAMED and item.get("resolution") != "invocation-namespace"


def _facet(url, **fields):
    return {"_producer": PRODUCER, "_schemaURL": url, **fields}


def _field_facet(op, scope, notes):
    outputs = defaultdict(lambda: defaultdict(set))
    influences = defaultdict(set)
    for col in op["columns"]:
        role, output = col["role"], col.get("output")
        direct = bool(output) and (role == "value" or role == "group" and op["operation"] == "select")
        if role not in INDIRECT and not direct:
            notes.add(f"The {role} expression has no named value output exported.")
            continue
        if not col["inputs"]:
            notes.add(f"No named input field was identified for a {role} expression.")
        for raw in col["inputs"]:
            # Dots are legal in q symbols. A dotted string alone cannot decide
            # between two source names such as .feed.book and .feed.book.quote.
            candidates = {(i["name"], _resolved(i)) for i in op["inputs"]
                          if raw.startswith(i["name"] + ".")}
            if len(candidates) != 1:
                notes.add(f"Unable to attribute input field {raw} to one named input.")
                continue
            name, resolved = candidates.pop()
            if not resolved:
                notes.add(f"The source of input field {raw} is runtime-dependent.")
                continue
            field = raw[len(name) + 1:]
            if not field:
                notes.add(f"Input field name is empty for {name}.")
                continue
            if f"Resolve {field} against the input schema and the local binding." in notes:
                continue
            key = name, field
            if direct:
                outputs[output][key].add(("DIRECT", "", col["expression"]))
            if role in INDIRECT:
                influences[key].add(("INDIRECT", INDIRECT[role], col["expression"]))

    def fields(group):
        return [dict(namespace=scope, name=name, field=field,
                     transformations=[dict(type=kind, description=text, **({"subtype": sub} if sub else {}))
                                      for kind, sub, text in sorted(steps)])
                for (name, field), steps in sorted(group.items())]

    if not outputs and not influences:
        return None
    return _facet(COLUMN, fields={name: {"inputFields": fields(group)} for name, group in sorted(outputs.items())},
                  dataset=fields(influences))


def _event(op, scope, evidence, event_time):
    notes = set(op["unknown"])
    if op["effect"] == "invalid-join-input":
        return None, dict(evidence, limitations=sorted(notes))
    inputs = sorted({i["name"] for i in op["inputs"] if _resolved(i) and i.get("role") != "records"})
    for item in op["inputs"]:
        if item.get("role") == "records":
            notes.add(f'Record payload {item["name"]} has no established dataset shape.')
        elif not _resolved(item):
            notes.add(f'Input {item["name"]} ({item["kind"]}) has no stable named dataset at this site.')
    dest = op["destination"]
    outputs = []
    potentially_non_tabular = dest["kind"] == "named-binding" and op["operation"] in {"exec", "functional ?"}
    if potentially_non_tabular:
        notes.add(f'The result assigned to {dest["name"]} may have a non-table shape.')
    elif _resolved(dest) and op["effect"] != "version-dependent-write":
        out = dict(namespace=scope, name=dest["name"])
        columns = _field_facet(op, scope, notes)
        if columns:
            out["facets"] = {"columnLineage": columns}
        outputs.append(out)
    else:
        notes.add(f'Destination {dest["name"]} ({dest["kind"]}, {op["effect"]}) has no unconditional named dataset identity.')
    evidence = dict(evidence, limitations=sorted(notes))
    if not inputs and not outputs:
        return None, evidence
    job = "/".join((quote(op["path"], safe=""), quote(op["function"], safe=""),
                    f'{op["line"]}.{op["column"]}', quote(op["operation"], safe="")))
    documentation = _facet(DOC, description=_compact(evidence), contentType="application/json")
    event = dict(eventTime=event_time, producer=PRODUCER, schemaURL=BASE + "JobEvent",
                 job=dict(namespace=scope, name=job, facets={"documentation": documentation}),
                 inputs=[dict(namespace=scope, name=name) for name in inputs], outputs=outputs)
    return event, evidence


def build_export(lineage, namespace, event_time, *, path=None, max_events=10000, scope_encoding="percent"):
    """Return JobEvents and a separate coverage record for a collect_lineage result."""
    if not isinstance(namespace, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9+.\-]*:(?:[A-Za-z0-9._~:/\[\]@!$&'()*+,;=\-]|%[A-Fa-f0-9]{2})+", namespace):
        raise AtlasError("Supply a project namespace URI without whitespace, query or fragment. Percent-encode other characters.")
    if scope_encoding not in ("percent", "base64url"):
        raise AtlasError("Unknown scope encoding. Choose percent or base64url.")
    if scope_encoding == "base64url" and not re.fullmatch(r"[A-Za-z0-9:/@+._-]+", namespace):
        raise AtlasError("The project URI for base64url scopes must use ASCII letters, digits, colon, slash, @, +, dot, _ or -. "
                         "Choose a stable prefix that Marquez preserves.")
    if not isinstance(event_time, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)", event_time):
        raise AtlasError("Supply a design-time RFC 3339 timestamp with a time zone.")
    try:
        datetime.fromisoformat(event_time.replace("Z", "+00:00"))
    except ValueError as exc:
        raise AtlasError("Invalid design-time RFC 3339 timestamp.") from exc
    if type(max_events) is not int or not 1 <= max_events <= 100000:
        raise AtlasError("Use --max-events between 1 and 100000.")
    revision = lineage["revision"]
    events, issues = [], []
    considered = scopes_seen = 0
    for op in lineage["operations"]:
        if path is not None and op["path"] != path:
            continue
        considered += 1
        scopes = [("process", name) for name in sorted(op["processes"])] or [("file", op["path"])]
        for kind, name in scopes:
            scopes_seen += 1
            if scopes_seen > max_events:
                raise AtlasError(f"Export exceeds {max_events} scoped query sites. Choose --path or increase --max-events.")
            prefix = f"{namespace}/git/{revision}/{kind}/"
            if scope_encoding == "base64url":
                # The extra segment distinguishes this identity scheme from the historical single percent-encoded segment.
                try:
                    scope_bytes = name.encode("utf-8")
                except UnicodeEncodeError as exc:
                    raise AtlasError("A base64url scope must contain valid Unicode text.") from exc
                token = urlsafe_b64encode(scope_bytes).rstrip(b"=").decode("ascii")
                scope = prefix + "base64url/" + token
                if len(scope) > 1024:
                    raise AtlasError("Encoded namespace exceeds the Marquez 1024-character limit. "
                                     "Use a shorter project URI or a shorter declared process scope.")
            else:
                scope = prefix + quote(name, safe="")
            evidence = dict(basis="q static analysis", revision=revision, analyzer=lineage["analyzer"],
                            scope_kind=kind, scope=name, effect=op["effect"],
                            **{k: op[k] for k in ("path", "function", "operation", "line", "column", "end_line", "end_column")})
            if scope_encoding == "base64url":
                evidence["scope_encoding"] = scope_encoding
            for optional in ("phase", "construction_of", "iterator_path", "view", "guards"):
                if optional in op:
                    evidence[optional] = op[optional]
            event, evidence = _event(op, scope, evidence, event_time)
            if event:
                events.append(event)
            if evidence["limitations"]:
                issues.append(dict(path=op["path"], line=op["line"], column=op["column"], scope_kind=kind, scope=name,
                                   emitted=bool(event), reasons=evidence["limitations"]))
    stream = events_jsonl(events)
    coverage = dict(schema_version=1, revision=revision, analyzer=lineage["analyzer"], namespace=namespace,
                    event_time=event_time, path=path, operations=considered, scoped_sites=scopes_seen,
                    events=len(events), omitted_sites=scopes_seen - len(events),
                    jsonl_sha256=sha256(stream.encode()).hexdigest(), issues=issues,
                    diagnostics=[d for d in lineage["diagnostics"] if path is None or d["path"] == path])
    if scope_encoding == "base64url":
        coverage["scope_encoding"] = scope_encoding
    return dict(events=events, coverage=coverage)


def command(args):
    from .cli import canonical, write_file
    from .lineage import collect_lineage
    from .workspace import snapshot
    paths = [p.resolve() for p in (args.cache, args.output, args.report) if p is not None]
    if len(paths) != len(set(paths)):
        raise AtlasError("Choose different paths for events, coverage report and parse cache.")
    for target in (args.output, args.report):
        if target and (not target.parent.is_dir() or target.is_dir()):
            raise AtlasError(f"Choose a file in an existing output directory: {target}")
    snap = snapshot(args.repo, args.ref, args.cache)
    if args.path is not None and args.path not in snap.blobs:
        raise AtlasError(f"No tracked q file at {args.path!r} in {snap.revision[:12]}.")
    result = build_export(collect_lineage(snap), args.namespace, args.event_time, path=args.path,
                          max_events=args.max_events, scope_encoding=getattr(args, "scope_encoding", "percent"))
    stream, coverage = events_jsonl(result["events"]), result["coverage"]
    if args.output:
        write_file(args.output, stream)
    else:
        sys.stdout.write(stream)
    if args.report:
        write_file(args.report, canonical(coverage))
    print(f'{coverage["events"]} design-time JobEvents; {coverage["omitted_sites"]} scoped sites omitted; '
          f'{len(coverage["issues"])} sites with limitations; {len(coverage["diagnostics"])} source diagnostics.'
          + ("" if args.report else " Use --report FILE for source locations and reasons."), file=sys.stderr)


def add_commands(sub):
    cmd = sub.add_parser("openlineage", help="Export q source lineage to offline OpenLineage JobEvent JSONL.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--namespace", required=True, help="Stable, caller-assigned logical URI for this project.")
    cmd.add_argument("--scope-encoding", choices=("percent", "base64url"), default="percent",
                     help="Encode source scopes as URI segments. Use base64url for Marquez-safe dataset namespaces.")
    cmd.add_argument("--event-time", required=True, help="Explicit design-time timestamp with time zone.")
    cmd.add_argument("--path", help="Restrict to one exact repository-relative q file.")
    cmd.add_argument("--max-events", type=int, default=10000, help="Maximum examined query sites across process/file scopes.")
    cmd.add_argument("--output", type=Path, help="Write OpenLineage JobEvents as JSONL. Defaults to stdout.")
    cmd.add_argument("--report", type=Path, help="Write Atlas coverage, limitations and stream digest as JSON.")
    cmd.set_defaults(action=command)
