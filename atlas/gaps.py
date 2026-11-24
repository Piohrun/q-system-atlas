"""Inventory unresolved source claims and the observations needed to investigate them."""
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path

from .script_text import prefix_message
from .index import labels
from .repository import resolve

RULES = {
    "unresolved-peer": "Match the two process instances using a propagated message ID and a send and receive record.",
    "unresolved-application-other-process": "Check this caller's launch configuration and identify the loaded definition in the same process instance.",
    "unresolved-application": "Locate the value bound to this name at the call site. For a function, capture the implementation path and span.",
    "unresolved-system-namespace-application": "Identify the installed q version and the value bound to this system name in that process.",
    "unresolved-apply-or-index": "Inspect the runtime type of the applied value. A table, dictionary or list can use the same syntax as a function.",
    "unresolved-computed-application": "Capture the type and origin of the computed value at the application site for the input under review.",
    "unresolved-conditional-binding": "Record the startup branch taken for this process instance and the body installed at this binding.",
    "unresolved-qsql-operator": "Check the input table's columns and the query's local and namespace bindings to identify the operator in scope.",
    "unresolved-get": "Record the resolved symbol or file and invocation namespace for the input under review.",
    "unresolved-value": "Record the type and resolved symbol or expression passed to value for the scenario under review.",
    "unresolved-eval": "Inspect the evaluated expression tree and its bindings for the scenario under review.",
    "unresolved-set": "Record the resolved destination and distinguish a named binding from a file in the invoking process.",
    "unresolved-named-write": "Capture the destination binding and the result of the operation for this input.",
    "unresolved-table-input": "Identify the concrete table or value supplied to the query at this site, including its process and namespace.",
    "unresolved-update-target": "Record the operand type and value. A named binding, table value or file handle can have different effects. Reopen persistent state to check a disk write.",
    "unresolved-file-handle": "Record the computed handle, process working directory and filesystem identity at this site. Reopen the result in a fresh reader to verify its type and contents.",
    "unresolved-file-query-write": "Capture the return or error from this query, and reopen the target with an independent reader to check persisted rows.",
    "unresolved-functional-columns": "Inspect the projection or update dictionary passed to the functional query, including field names and expressions.",
    "unresolved-indirect-operation": "Identify the operator and arguments at this application site in a recorded scenario.",
    "unresolved-nested-scope": "Trace the nested function's bindings and inspect which body executed for the reviewed input.",
    "unresolved-view-evaluation": "Identify the first read or dependency invalidation that forced the q view and inspect its source expression.",
    "unresolved-indexed-assignment": "Inspect the indexed binding, index and value to establish whether a table, dictionary or list changed.",
    "unresolved-environment-key": "Identify the environment key requested by this expression in the process configuration.",
    "unresolved-handle-resource": "Inspect the argument to hopen and the opened handle to establish whether it refers to a file, pipe or IPC endpoint.",
    "unresolved-trap-handler": "Check whether the protected operation raised an error and which handler ran for this scenario.",
    "unresolved-literal-application": "Check the rank and arguments of this literal function and whether its body ran during startup.",
    "unresolved-timed-expression": "Check the repetition count and record the effects of the full timed expression in this startup process.",
    "unresolved-qsql": "Capture the query inputs, predicates and output expressions for the scenario under review.",
}


def guidance(kind):
    return RULES.get(kind, "Identify the concrete runtime binding or expression at this exact source site for a named scenario.")


def _with_source(snap, site):
    path = site["path"]
    phase = site.get("phase", "body")
    span = {key: site[key] for key in ("line", "column", "end_line", "end_column") if key in site}
    identity = [path, snap.blobs.get(path), span, site["name"], phase, site["kind"], site["target"], site.get("guards", [])]
    identifier = hashlib.sha256(json.dumps(identity, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()
    lines = snap.source_lines.get(path, [])
    text = lines[site["line"]-1] if 0 < site["line"] <= len(lines) else ""
    # Center the excerpt on the anchor even on a long, compact, multibyte source line.
    prefix = text.encode()[:site["column"]-1].decode(errors="ignore")
    start = max(0, len(prefix) - 90)
    return dict(site, id=identifier, blob=snap.blobs.get(path), source_excerpt=text[start:start+260],
                excerpt_start_column=len(text[:start].encode()) + 1, excerpt_truncated=start > 0 or len(text) > start + 260,
                processes=labels(path, snap.config["processes"]), capabilities=labels(site["name"], snap.config["capabilities"]))


def inventory(snap, *, side="head", path=None, process=None, kind=None, phase=None, site_id=None):
    from .review import unresolved_sites
    sites = []
    for row in unresolved_sites(snap, side):
        if phase is not None and row.get("phase", "body") != phase:
            continue
        if (path is None or path == row["path"]) and (kind is None or kind == row["kind"]):
            resolved = _with_source(snap, row)
            if (process is None or process in resolved["processes"]) and (site_id is None or site_id == resolved["id"]):
                sites.append(resolved)
    sites.sort(key=lambda s: (s["path"], s["line"], s["column"], s["kind"], s["id"]))
    scope = {p for p in snap.blobs if (path is None or p == path)
             and (process is None or process in labels(p, snap.config["processes"]))}
    counts = Counter(s["kind"] for s in sites)
    return dict(revision=snap.revision, analyzer=snap.analyzer, manifest_blob=snap.manifest_blob,
                files_in_scope=len(scope), withheld_files=sorted(scope & snap.unavailable), sites=sites,
                partial_sources={p: info for p, info in snap.partial_sources.items() if p in scope},
                counts=dict(sorted(counts.items())), evidence_needed={k: guidance(k) for k in sorted(counts)},
                diagnostics=[d for d in snap.diagnostics if d["path"] in scope])


def diff(before, after):
    """Compare multiplicities. Movement within a file or a line-number shift alone is not a new gap."""
    def groups(records):
        grouped = defaultdict(list)
        for row in records["sites"]:
            key = (row["path"], row["name"], row.get("phase", "body"), row["kind"], row["target"])
            grouped[key].append(row["id"])
        return grouped
    left, right = groups(before), groups(after)
    changes = []
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key, []), right.get(key, [])
        if len(a) == len(b):
            continue
        path, name, phase, rule, target = key
        changes.append(dict(path=path, name=name, phase=phase, kind=rule, target=target, base_sites=a, head_sites=b,
                            base_withheld=path in before["withheld_files"], head_withheld=path in after["withheld_files"]))
    return changes


def command(args):
    from .cli import canonical
    from .render import safe_text
    from .workspace import iter_snapshots
    if args.cache and any(args.cache.resolve() == file.resolve() or
                          args.cache.exists() and file.exists() and args.cache.samefile(file) for file in args.replay or []):
        from .repository import AtlasError
        raise AtlasError("Use different files for the parser cache and replay input.")
    revisions = [resolve(args.repo, ref) for ref in ([args.base, args.ref] if args.base else [args.ref])]
    sides = ("base", "head") if args.base else ("head",)
    reports = []
    for side, snap in zip(sides, iter_snapshots(args.repo, revisions, args.cache)):
        report = inventory(snap, side=side, path=args.path, process=args.process, kind=args.kind,
                           phase=args.phase, site_id=args.site_id)
        reports.append(report)
        if side == "head" and args.replay:
            from .dispatch import CALL_RULES, correlate
            from .repository import AtlasError
            from .runtime import load_trace
            replays = []
            ids = set()
            filtered = {s["id"] for s in report["sites"]}
            eligible = {s["id"] for s in report["sites"] if s["kind"] in CALL_RULES}
            full = inventory(snap)["sites"] if any((args.path, args.kind, args.phase, args.site_id, args.process)) else report["sites"]
            for file in args.replay:
                receipts = {}
                trace = load_trace(file, snap.revision, repo=args.repo, receipts=receipts)
                trace["dispatch_artifact"] = receipts["trace"]
                if trace["run_id"] in ids:
                    raise AtlasError("Each supplied replay must have a distinct run ID.")
                ids.add(trace["run_id"])
                replay = correlate(trace, snap, full)
                replay["observations"] = [r for r in replay["observations"]
                    if any(g["id"] in filtered for g in r["gap_candidates"]) or
                    (r["gap"] is None and not args.site_id and not args.phase and
                     (not args.path or r["caller"]["path"] == args.path) and
                     (not args.kind or r["declared_rule"] == args.kind) and
                     (not args.process or r["process_label"] == args.process))]
                touched = {g["id"] for r in replay["observations"] for g in r["gap_candidates"]}
                replay["sites_without_marker"] = sorted(eligible - touched)
                replays.append(replay)
            report["replays"] = sorted(replays, key=lambda r: r["run_id"])
    head = reports[-1]
    output = dict(schema_version=1, head=head)
    if args.base:
        output.update(base=reports[0], count_changes=diff(reports[0], head))
    if args.format == "json":
        print(canonical(output), end="")
        return
    lines = [f'{head["revision"][:12]} · {len(head["sites"])} unresolved sites across {head["files_in_scope"]} q files in scope']
    lines.extend(f'Withheld source · {path}' for path in head["withheld_files"])
    for rule, count in head["counts"].items():
        lines.append(f'{rule} · {count} · {guidance(rule)}')
    for side in ("base", "head"):
        for path, detail in output.get(side, {}).get("partial_sources", {}).items():
            lines.append(f"{side.title()} {path} · {prefix_message(detail)}")
    for site in head["sites"]:
        lines.extend([f'{site["path"]}:{site["line"]}:{site["column"]} · {site["name"]} · {site["kind"]} · {site["target"]}',
                      "  " + site["source_excerpt"]])
    for replay in head.get("replays", []):
        from .dispatch import describe
        lines.append(f'Replay {replay["run_id"]} · {len(replay["observations"])} dispatch marker(s) in scope · '
                     f'{len(replay["sites_without_marker"])} eligible source site(s) without a marker')
        lines.extend("  " + describe(r) for r in replay["observations"])
    for row in output.get("count_changes", []):
        lines.append(f'{row["path"]} · {row["name"]} · {row["kind"]} · base {len(row["base_sites"])} → head {len(row["head_sites"])}')
    print(safe_text("\n".join(lines)))


def add_commands(sub):
    parser = sub.add_parser("gaps", help="Inspect unresolved source sites, evidence needed and counts across Git revisions.")
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--base", help="Compare unresolved counts against this earlier revision")
    parser.add_argument("--replay", type=Path, action="append", help="Compare a head-revision capture with source gaps. Repeat for distinct runs.")
    parser.add_argument("--site-id", help="Exact revision-scoped gap ID from the JSON inventory.")
    parser.add_argument("--path", help="Exact repository-relative q file")
    parser.add_argument("--process", help="Exact declared process name")
    parser.add_argument("--kind", help="Exact source rule, for example unresolved-peer")
    parser.add_argument("--phase", help="Evaluation phase, for example startup or view-evaluation")
    parser.add_argument("--format", choices=("text", "json"), default="text")
    parser.set_defaults(action=command)
