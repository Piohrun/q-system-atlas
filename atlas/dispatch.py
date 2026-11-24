"""Correlate explicitly instrumented applications with revision-bound source gaps for one run."""
from collections import defaultdict
from functools import cache

from .repository import AtlasError

CALL_RULES = frozenset({"unresolved-apply-or-index", "unresolved-computed-application", "unresolved-application",
                        "unresolved-application-other-process", "unresolved-system-namespace-application"})
APPLY_OR_INDEX = frozenset({"unresolved-apply-or-index", "unresolved-computed-application", "unresolved-application"})
INDEX_TYPES = frozenset({0, 1, 2, *range(4, 20), 98, 99})
DATA_TYPES = INDEX_TYPES | {-k for k in INDEX_TYPES if 0 < k < 20}


def _anchor(loc, sources, snap):
    src = sources[loc["source"]]
    path = src["path"]
    matched = src["scope"] == "revision" and snap.hashes.get(path) == src["sha256"] and path not in snap.unavailable
    return dict(scope=src["scope"], path=path, sha256=src["sha256"], source_match=matched,
                blob=snap.blobs.get(path) if matched else None,
                **{k: loc[k] for k in ("line", "column", "name") if k in loc})


def _binding_status(snap, path, name, process_label):
    if (path, name) in snap.duplicates:
        return "repeated definitions in the declared file"
    definition = snap.definitions.get((path, name))
    if not definition:
        return "named definition unavailable"
    if definition["processes"] and process_label not in definition["processes"]:
        return "capture process label differs from the declared source scope"
    if definition.get("reassigned_in_file") or definition.get("conditionally_reassigned"):
        return "binding has an alternative assignment"
    from .index import labels
    for other, target in snap.runtime_bindings:
        if other != path and target == name:
            scopes = labels(other, snap.config["processes"])
            if not scopes or process_label in scopes:
                return "binding has an alternative assignment in another source file"
    competing = [d for d in snap.groups.get(name, []) if d["path"] != path and
                 (not d["processes"] or process_label in d["processes"])]
    if competing or any(n == name and p != path for p, n in snap.duplicates):
        return "multiple possible definitions in this process scope"
    return None


def _gap_ref(site):
    return {k: site[k] for k in ("id", "path", "blob", "name", "kind", "target", "line", "column",
                                 "end_line", "end_column", "phase", "guards", "processes", "source_excerpt",
                                 "excerpt_start_column", "excerpt_truncated") if k in site}


def correlate(trace, snap, gaps=None):
    from .gaps import inventory
    if trace["revision"] != snap.revision:
        raise AtlasError("Dispatch evidence and source must use the same full Git revision.")
    sources = {s["id"]: s for s in trace["sources"]}
    processes = {p["id"]: p["label"] for p in trace["processes"]}
    spans = [s for s in trace.get("spans", []) if "dispatch_site" in s]
    index = defaultdict(list)
    if spans:
        gaps = inventory(snap)["sites"] if gaps is None else gaps
        for site in gaps:
            if site["kind"] in CALL_RULES:
                index[site["path"], site["line"], site["column"], site["kind"]].append(site)
    @cache
    def binding_issue(path, name, label):
        return _binding_status(snap, path, name, label)

    rows = []
    for span in spans:
        declaration = span["dispatch_site"]
        caller = _anchor(declaration, sources, snap)
        label = processes[span["process"]]
        matches = [site for site in index[caller["path"], caller["line"], caller["column"], declaration["rule"]]
                   if declaration.get("owner", site["name"]) == site["name"]
                   and declaration.get("subject", site["target"]) == site["target"]]
        implementation = span.get("implementation")
        impl = _anchor(implementation, sources, snap) if implementation else None
        issue = None
        if not caller["source_match"]:
            issue = "caller source unavailable or digest mismatch"
        elif not matches:
            issue = "no matching source gap at the declared UTF-8 byte position"
        elif len(matches) != 1:
            issue = "ambiguous matching source gaps"
        else:
            site, = matches
            if site.get("processes") and label not in site["processes"]:
                issue = "caller process label differs from declared source scope"
            elif site.get("phase", "body") != "body" or site.get("guards"):
                issue = "deferred or guarded caller binding is unverified"
            else:
                issue = binding_issue(site["path"], site["name"], label)

        gap = _gap_ref(matches[0]) if caller["source_match"] and len(matches) == 1 else None
        typ = declaration["q_type"]
        selection = None
        if issue is None and (span["limitations"] or span["outcome"] is None):
            issue = "incomplete or conflicting span"
        if issue is None and span["outcome"] == "error":
            issue = "error exit from the instrumented application"
        if issue is None and typ in INDEX_TYPES:
            if impl or declaration["rule"] not in APPLY_OR_INDEX:
                issue = "indexable operand conflicts with the declared function evidence"
            else:
                selection = "index"
        elif issue is None and typ != 100:
            issue = "operand type has no supported implementation attribution"
        elif issue is None and span["dispatch_result_type"] is None:
            issue = "application result type unreported"
        elif issue is None and span["dispatch_result_type"] > 99:
            issue = "application returned a projection or another callable value; body entry unverified"
        elif issue is None and span["dispatch_result_type"] not in DATA_TYPES:
            issue = "unsupported application result type"
        elif issue is None:
            if not impl or not impl.get("name") or not impl.get("column"):
                issue = "explicit implementation name and source start required"
            elif not impl["source_match"]:
                issue = "implementation source unavailable or digest mismatch"
            else:
                issue = binding_issue(impl["path"], impl["name"], label)
                if issue is None:
                    d = snap.definitions[impl["path"], impl["name"]]
                    if (impl["line"], impl["column"]) != (d["line"], d["column"]):
                        issue = "implementation declaration misses the named definition start"
                    elif d.get("projection") is not None:
                        issue = "implementation is a projection or another derived binding"
                    else:
                        selection = "function"
                        impl.update(end_line=d["end_line"], end_column=d["end_column"], body_sha256=d["digest"])
        alternatives = []
        if impl and impl.get("name") and selection is None:
            alternatives = [{k: d[k] for k in ("path", "name", "line", "column", "processes")}
                            for d in snap.groups.get(impl["name"], [])]
        rows.append(dict(revision=snap.revision, run_id=trace["run_id"], scenario=trace["scenario"], process=span["process"],
                         process_label=label, enter_seq=span["enter_seq"], end_seq=span["end_seq"], outcome=span["outcome"],
                         span_id=span["id"], q_type=typ, result_q_type=span["dispatch_result_type"], selection=selection, status=issue or "matched in this replay",
                         basis="producer-declared dispatch and q operand type", gap=gap, caller=caller,
                         declared_rule=declaration["rule"], declared_owner=declaration.get("owner"),
                         declared_subject=declaration.get("subject"), gap_candidates=[_gap_ref(s) for s in matches],
                         implementation=impl, implementation_candidates=alternatives, probe=_anchor(span, sources, snap), span_limitations=span["limitations"],
                         artifact=trace.get("dispatch_artifact")))
    return dict(revision=snap.revision, analyzer=snap.analyzer, run_id=trace["run_id"], scenario=trace["scenario"],
                producer=trace["producer"], runtime=trace["runtime"], workload_sha256=trace.get("workload_sha256"), artifact=trace.get("dispatch_artifact"), observations=rows)


def enrich(trace, snap):
    if any("dispatch_site" in s for s in trace.get("spans", [])):
        trace["dispatch"] = correlate(trace, snap)
    return trace


def describe(row):
    site = row["caller"]
    text = f'{row["run_id"]} · {row["process"]} #{row["enter_seq"]} · {site["path"]}:{site["line"]}:{site["column"]}'
    if row["selection"] == "function":
        impl = row["implementation"]
        return f'{text} · harness-declared call to {impl["name"]} at {impl["path"]}:{impl["line"]}:{impl["column"]}'
    if row["selection"] == "index":
        return f'{text} · reported indexing with q type {row["q_type"]}'
    return text + " · " + row["status"]
