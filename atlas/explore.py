"""Describe a revision for an engineer, emit an offline explorer, or export an authored tour."""
import argparse
from collections import defaultdict
from pathlib import Path

from .guide import resolve_step_site
from .gaps import RULES as gap_guidance
from .dependencies import script_dependencies
from .guarded import grouped as guarded_groups
from .evidence import hit_match, load_evidence, revision_binding_kind
from .index import facts_with_application_gaps
from .render import fact_label, safe_text, site_label
from .repository import AtlasError
from .review import callers_by_definition, table_sites
from .return_keys import evidence_lines as return_key_lines


def build_explorer(snap, evidence=None, runtime=None):
    """Keep source candidates, authored declarations and observed test hits independently attributable."""
    keys = sorted(snap.definitions, key=lambda key: (key[1], key[0]))
    identifiers = {key: index for index, key in enumerate(keys)}
    incoming = callers_by_definition(snap, "head")
    calls = defaultdict(list)
    callers = defaultdict(list)
    for target, sites in incoming.items():
        for site in sites:
            source = (site["path"], site["name"])
            calls[source].append({"id": identifiers[target], "line": site["line"]})
            callers[target].append({"id": identifiers[source], "line": site["line"]})
    tests = {t["id"]: t for t in (evidence or {}).get("tests", [])}
    matched = defaultdict(list)
    binding = revision_binding_kind(evidence)
    for test in tests.values():
        for name in test["functions"]:
            for d in snap.groups.get(name, []):
                paths = test.get("locations", {}).get(name, [])
                if hit_match(binding, d, paths):
                    matched[d["path"], name].append(test["id"])

    config = snap.config
    table_rows = []
    table_refs = defaultdict(set)
    for name, sites in sorted(table_sites(snap, "head").items()):
        rows = []
        scope_sites = defaultdict(list)
        for site in sites:
            scopes = [("process", proc) for proc in site["processes"]] or [("file", site["path"])]
            for scope in scopes:
                scope_sites[scope].append(len(rows))
            key = site["path"], site["name"]
            rows.append({"function": identifiers[key], "kind": site["kind"], "label": fact_label(site["kind"]),
                         "target": site["target"], "line": site["line"], "column": site["column"]})
            table_refs[key].add(name)
        placements = config.get("deployment", {}).get("tables", {})
        scopes = []
        for (kind, label), site_ids in sorted(scope_sites.items()):
            declared = placements.get(label, {}).get(name) if kind == "process" else None
            scopes.append(dict(kind=kind, name=label, sites=site_ids, declared=declared))
        table_rows.append({"name": name, "sites": rows, "scopes": scopes})
    functions = []
    groups = {(label, False): defaultdict(list) for label in config["processes"]}
    cap_members = defaultdict(list)
    for key in keys:
        d = snap.definitions[key]
        index = identifiers[key]
        namespace = d["name"].rpartition(".")[0] or "."
        for label in d["processes"]:
            groups[label, False][namespace].append(index)
        if not d["processes"]:
            groups.setdefault(("", True), defaultdict(list))[namespace].append(index)
        for label in d["capabilities"]:
            cap_members[label].append(index)
        functions.append({
            "id": index, "name": d["name"], "namespace": namespace, "path": d["path"], "line": d["line"],
            "end_line": d["end_line"], "column": d.get("column"), "source": d["source"], "ambiguous": d["ambiguous"], "projection": d.get("projection"),
            "reassigned_in_file": bool(d.get("reassigned_in_file")),
            "conditionally_reassigned": bool(d.get("conditionally_reassigned")),
            "processes": d["processes"], "capabilities": d["capabilities"],
            "facts": [dict(f, label=site_label(f)) for f in facts_with_application_gaps(d)],
            "lineage": d.get("lineage", []), "calls": calls[key], "callers": callers[key],
            "tables": sorted(table_refs[key]), "tests": sorted(matched[key]),
        })
    for key in keys:
        definition = snap.definitions[key]
        rows = []
        for label, points in return_key_lines(definition):
            links = [dict(label=p["label"], id=identifiers[(p["path"], p["name"])], line=p["line"], column=p["column"])
                     for p in points]
            rows.append(dict(label=label, links=links))
        if rows:
            functions[identifiers[key]]["return_key_evidence"] = rows
        if "construction_inputs" in definition:
            caller = functions[identifiers[key]]
            caller["construction_inputs"] = []
            for arg in definition["construction_inputs"]:
                facts = []
                for fact in arg["facts"]:
                    sites = []
                    for match in fact.get("candidates", []):
                        target = identifiers[match["path"], match["name"]]
                        functions[target].setdefault("used_at_construction", []).append(
                            {"id": caller["id"], "line": fact["line"], "column": fact["column"]})
                        sites.append(target)
                    facts.append(dict(fact, label=site_label(dict(fact, phase=arg["phase"])), function_ids=sites))
                caller["construction_inputs"].append(dict(arg, facts=facts))
    from .startup_facts import sites as startup_sites
    startup, deferred = defaultdict(list), defaultdict(list)
    for path, fact in startup_sites(snap):
        (deferred if fact.get("phase") == "view-evaluation" else startup)[path].append(
            dict(fact, label=fact_label(fact["kind"])))
    from .index import source_coverage
    scripts = script_dependencies(snap)
    test_paths = {t.get("file") for t in tests.values()}
    for script in scripts:
        path = script["path"]
        if timed := [op for stmt in snap.top_level.get(path, ()) for op in stmt.get("timed_lineage", ())]:
            script["timed_queries"] = timed
        if path in startup:
            script["startup_facts"] = startup[path]
        if path in deferred:
            script["deferred_view_sites"] = deferred[path]
        if path in test_paths and path in snap.source_lines:
            lines = snap.source_lines[path]
            if lines and any(lines) and not any("\x00" in text for text in lines):
                script["test_source"] = "\n".join(lines)
    catalog = []
    for name in sorted(set(config["capabilities"]) | set(config.get("catalog", {}))):
        detail = config.get("catalog", {}).get(name, {})
        members = cap_members[name]
        test_ids = sorted({test for i in members for test in functions[i]["tests"]})
        catalog.append({"name": name, "owner": detail.get("owner", ""), "description": detail.get("description", ""),
                        "aliases": detail.get("aliases", []), "functions": members,
                        "declared_tests": detail.get("tests", []), "observed_tests": test_ids})
    tours = []
    for title, spec in sorted(config.get("tours", {}).items()):
        steps = []
        for step in spec["steps"]:
            key = step["path"], step["symbol"]
            definition = snap.definitions.get(key)
            location = resolve_step_site(definition, step.get("site"))
            steps.append(dict(step, function=identifiers.get(key), line=location["line"], column=location["column"],
                              anchor_status=location["status"], candidates=location["candidates"]))
        tours.append({"title": title, "description": spec.get("description", ""), "steps": steps})
    processes = [{"name": label or "Unassigned files", "unassigned": unassigned,
                  "namespaces": [{"name": n, "functions": members[n]} for n in sorted(members)]}
                 for (label, unassigned), members in sorted(groups.items(), key=lambda g: (g[0][1], g[0][0]))]
    guarded = [dict(r, path=path, facts=[dict(f, label=site_label(f)) for f in r["facts"]])
               for (path, _), rows in sorted(guarded_groups(snap).items()) for r in rows]
    from .call_path import graph as call_path_graph
    from .explorer_topology import source_topology
    return {"ipc_topology": source_topology(snap, functions), "call_path_index": call_path_graph(snap,functions), "schema_version": 1, "revision": snap.revision, "analyzer": snap.analyzer, "file_count": len(snap.blobs), "source_coverage": source_coverage(snap), "functions": functions,
            "guarded_bindings": guarded,
            "processes": processes, "load_contexts": snap.load_contexts, "gap_guidance": gap_guidance, "catalog": catalog, "scripts": scripts, "tables": table_rows, "tours": tours, "runtime": runtime,
            "evidence": evidence, "diagnostics": snap.diagnostics}


def tour_document(project, title):
    tour = next((t for t in project["tours"] if t["title"] == title), None)
    if tour is None:
        raise AtlasError(f"No walkthrough named {title!r} at this revision")
    if any(s["function"] is None or s["line"] is None for s in tour["steps"]):
        raise AtlasError(f"{title!r} has unresolved source anchors. Update its manifest steps before exporting.")
    steps = [{k: v for k, v in {"file": s["path"], "line": s["line"], "description": s["description"],
                                 "title": s.get("title")}.items() if v is not None} for s in tour["steps"]]
    return {"title": title, "ref": project["revision"], "steps": steps}


def catalog_search(project, query):
    words = query.casefold().split()
    rows = []
    for cap in project["catalog"]:
        functions = [project["functions"][i] for i in cap["functions"]]
        terms = [cap["name"], cap["owner"], cap["description"], *cap["aliases"], *cap["declared_tests"],
                 *cap["observed_tests"], *(f["name"] for f in functions), *(f["path"] for f in functions),
                 *(p for f in functions for p in f["processes"])]
        haystack = " ".join(terms).casefold()
        if all(w in haystack for w in words):
            rows.append(dict(cap, functions=[{"name": d["name"], "path": d["path"], "line": d["line"]} for d in functions]))
    return rows


def _project(args):
    from .workspace import snapshot
    snap = snapshot(args.repo, args.ref, getattr(args, "cache", None))
    evidence, runtime = None, None
    if getattr(args, "coverage", None) and not args.report:
        raise AtlasError("--coverage requires --report")
    if getattr(args, "report", None):
        evidence = load_evidence(args.report, args.coverage, snap.revision, set(snap.blobs))
    if getattr(args, "junit", None):
        from .evidence import load_junit
        evidence = load_junit(args.junit, snap.revision)
    if getattr(args, "trace", None):
        from .runtime import load_trace
        runtime = load_trace(args.trace, snap.revision, repo=args.repo)
        from .runtime_activity import compare_writes
        from .dispatch import enrich
        from .timer_delivery import match_source
        match_source(runtime, snap)
        enrich(runtime, snap)
        runtime["write_comparison"] = compare_writes(runtime, snap)
    return build_explorer(snap, evidence, runtime)


def explore(args):
    from .cli import canonical, write_file
    from .explorer_view import render_explorer
    outputs = [v.resolve() for v in (args.html, args.json) if v]
    inputs = [v.resolve() for v in (args.trace, args.report, args.junit, args.coverage, args.cache) if v]
    if len(set(outputs)) != len(outputs) or set(inputs) & set(outputs):
        raise AtlasError("Explorer inputs and output files must use distinct paths")
    project = _project(args)
    if args.html:
        write_file(args.html, render_explorer(project))
    if args.json:
        write_file(args.json, canonical(project))
    if not outputs:
        print(canonical(project), end="")
    else:
        counts = project["source_coverage"]
        print(f'{counts["tracked"]} tracked q files at {project["revision"][:12]} · {counts["fully_indexed"]} fully indexed · '
              f'{counts["prefix_indexed"]} indexed prefixes · {counts["withheld"]} withheld · {len(project["functions"])} named functions.')


def catalog(args):
    from .cli import canonical
    project = _project(args)
    rows = catalog_search(project, args.query)
    if args.format == "json":
        print(canonical({"revision": project["revision"], "capabilities": rows}), end="")
        return
    if not rows:
        print("No matching capability declarations.")
    for row in rows:
        print(safe_text(row["name"] + ("  ·  " + row["owner"] if row["owner"] else "")))
        if row["description"]:
            print("  " + safe_text(row["description"]))
        for d in row["functions"]:
            print(safe_text(f'  {d["name"]}  {d["path"]}:{d["line"]}'))
        for key, label in (("declared_tests", "Declared test"), ("observed_tests", "Attributed test")):
            for test in row[key]:
                print(safe_text(f'  {label}  {test}'))


def export_tour(args):
    from .cli import canonical, write_file
    if args.output and args.cache and args.output.resolve() == args.cache.resolve():
        raise AtlasError("Use distinct cache and tour output paths")
    result = tour_document(_project(args), args.title)
    if args.output:
        write_file(args.output, canonical(result))
    else:
        print(canonical(result), end="")


def add_commands(sub: argparse._SubParsersAction):
    ex = sub.add_parser("explore", help="Build an interactive offline system explorer.")
    ex.set_defaults(action=explore)
    ex.add_argument("--html", type=Path, metavar="FILE")
    ex.add_argument("--json", type=Path, metavar="FILE")
    ex.add_argument("--trace", type=Path, help="Matched runtime capture for this revision.")
    cat = sub.add_parser("catalog", help="Search declared capabilities, source and linked tests.")
    cat.set_defaults(action=catalog)
    cat.add_argument("query", nargs="?", default="")
    cat.add_argument("--format", choices=("text", "json"), default="text")
    tour = sub.add_parser("tour", help="Export an authored walkthrough as a commit-pinned CodeTour.")
    tour.set_defaults(action=export_tour)
    tour.add_argument("title")
    tour.add_argument("--output", type=Path, metavar="FILE")
    for cmd in (ex, cat):
        reports = cmd.add_mutually_exclusive_group()
        reports.add_argument("--report", type=Path, help="resQ v2 report for the chosen revision.")
        reports.add_argument("--junit", type=Path, help="JUnit XML with user-assigned revision binding.")
        cmd.add_argument("--coverage", type=Path, help="Coverage from the same resQ run.")
    for cmd in (ex, cat, tour):
        cmd.add_argument("--repo", type=Path, default=Path("."))
        cmd.add_argument("--ref", default="HEAD")
