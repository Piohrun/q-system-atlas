"""Cross-report navigation for a changed, path-qualified q binding."""
from collections import defaultdict
from html import escape

from .render import safe_text
from .repository import AtlasError
from .runtime_view import _anchors
from .source_browser import source_target
from .text_edits import token_jump
from .write_messages import related_to_write
from .test_plan_view import STATE_LABEL, _anchor

LIMIT = 6


def link(label, href):
    return dict(label=label, href=href)


def replay_links(runs, bindings):
    """Only captured implementation/statement anchors can connect a marker to a changed binding."""
    result = defaultdict(list)
    for page, run in runs:
        sources = {s["id"]: s for s in run["sources"]}
        for i, span in enumerate(run.get("spans", [])):
            impl = span.get("implementation")
            if not impl or "dispatch_site" in span:
                continue
            source = sources[impl["source"]]
            key = source["path"], span["function"]
            definition = bindings.get(key)
            if (source["scope"] != "revision" or not source.get("verified") or not definition
                    or impl["line"] != definition["line"]):
                continue
            label = (f'{run["run_id"]} · {span["process"]} · {span["function"]} · harness-declared implementation '
                     f'· {span.get("outcome") or "open span"}')
            result[key].append(link(label, f"{page}#at-span-{i}"))
        comparison = run.get("write_comparison", {})
        events = _anchors(run)
        for i, observed in enumerate(run.get("dispatch", {}).get("observations", [])):
            from .dispatch import describe
            address = f'{page}#dispatch-{i}'
            gap = observed["gap"]
            keys = {(gap["path"], gap["name"])} if gap else set()
            if observed["selection"] == "function":
                impl = observed["implementation"]
                keys.add((impl["path"], impl["name"]))
            for key in sorted(keys):
                if key in bindings:
                    result[key].append(link(describe(observed), address))
        routes = {(w["process"], w["seq"]): (path, w) for path in comparison.get("message_paths", {}).get("paths", [])
                  for w in path["writes"]}
        routed_bindings = set()
        for marker in comparison.get("markers", []):
            if marker["status"] != "declared statement matches source" or marker["site"] is None:
                continue
            site = comparison["sites"][marker["site"]]
            key = site["path"], site["function"]
            if key not in bindings:
                continue
            label = (f'{run["run_id"]} · {marker["process"]} #{marker["seq"]} · {marker["phase"]} '
                     f'{marker["kind"]} marker at the declared statement')
            if route := routes.get((marker["process"], marker["seq"])):
                label += " · " + related_to_write(*route)
                if key not in routed_bindings:
                    result[key].append(link(f'{run["run_id"]} · other publisher and subscriber outcomes in this replay',
                                            f"{page}#message-paths"))
                    routed_bindings.add(key)
            result[key].append(link(label, f'{page}#{events[marker["process"], marker["seq"]]}'))
    return result


def build_investigations(review, project, runs):
    if project["revision"] != review["head"] or any(run["revision"] != review["head"] for _,run in runs):
        raise AtlasError("Investigation links require source and head replays from the reviewed revision.")
    functions = {(f["path"],f["name"]):f for f in project["functions"]}
    tables = {t["name"]:i for i,t in enumerate(project["tables"])}
    capabilities = {c["name"]:(i,c) for i,c in enumerate(project["catalog"])}
    tours = defaultdict(list)
    for t, tour in enumerate(project["tours"]):
        for n, step in enumerate(tour["steps"]):
            if step["function"] is not None:
                tours[step["function"]].append(link(f'{tour["title"]} · step {n+1}', f'index.html#tour/{t}/{n}'))
    groups = defaultdict(list)
    for group in review["impact"]["groups"]:
        groups[group["path"],group["name"]].append(group)
    unresolved = defaultdict(list)
    for site in review["unresolved_sites"]:
        unresolved[site["path"],site["name"]].append(site)
    bindings = {(c["path"],c["name"]):c["head"] for c in review["changes"] if c.get("head")}
    recorded = replay_links(runs, bindings)
    plan = review["test_plan"]
    test_rows = {side:{t["id"]:t for t in run["tests"]} for side,run in plan["runs"].items()}
    test_bindings = {b["change_index"]:b for b in plan["bindings"]}
    result = []
    for i, change in enumerate(review["changes"]):
        key = change["path"],change["name"]
        sections = []
        def section(title, links, empty=None):
            unique = { (row["label"],row["href"]):row for row in links }
            if unique or empty:
                sections.append(dict(title=title,links=list(unique.values())[:LIMIT],total=len(unique),empty=empty))
        locations = []
        for side in ("base","head"):
            if d := change.get(side):
                locations.append(link(f'{side.title()} · {d["path"]}:{d["line"]}', source_target(side,d["path"],d["line"])))
        edits = change.get("source_edits", {})
        token_places = set()
        for side in ("base", "head"):
            if jump := token_jump(edits.get("executable", {}), side):
                label, point = jump
                path = change[side]["path"]
                token_places.add((side, point["line"], point["column"]))
                locations.append(link(f'{side.title()} · {label} · {path}:{point["line"]}:{point["column"]}',
                                      source_target(side, path, point["line"], point["column"])))
        if change.get("base") and change.get("head"):
            for pair in edits.get("regions", [])[:1]:
                for side, point in pair.items():
                    d = change[side]
                    if point["line"] == d["line"] and not point.get("column"):
                        continue
                    column = point.get("column")
                    if (side, point["line"], column) in token_places:
                        continue
                    place = f'{point["line"]}:{column}' if column else str(point["line"])
                    label = "changed region" if edits["coarse"] else "first source edit"
                    locations.append(link(f'{side.title()} · {label} · {d["path"]}:{place}',
                                          source_target(side, d["path"], point["line"], column)))
        head = functions.get(key)
        if head:
            locations.append(link("Inspect function and callers", f'index.html#function/{head["id"]}'))
        section("Changed source",locations)
        if head:
            declared = []
            for name in head["capabilities"]:
                if name in capabilities:
                    c, entry = capabilities[name]
                    label = f'{name} · {entry["owner"]}' if entry.get("owner") else name
                    declared.append(link(label, f'index.html#capability/{c}'))
            section("Declared ownership and walkthroughs", declared + tours[head["id"]])
        readers, table_ids, scoped_tables, limits = [], set(), set(), []
        for group in groups[key]:
            limits.extend(group["limitations"])
            for w in group["writes"]:
                if group["side"] == "head" and w["dataset"] in tables:
                    t = tables[w["dataset"]]
                    table_ids.add(t)
                    wanted = {("process", proc) for proc in w["processes"]} or {("file", w["path"])}
                    for index, scope in enumerate(project["tables"][t].get("scopes", [])):
                        if (scope["kind"], scope["name"]) in wanted:
                            scoped_tables.add((t, index))
            for c in group["consumers"]:
                w = c["write"]
                dataset = w["dataset"] + ("."+w["field"] if w["field"] else "")
                extra = " · requires the same invocation-time dataset" if c["invocation_namespace"] else ""
                label = f'{group["side"].title()} · {dataset} → {c["name"]} · {c["role"]} · {c["scope"]}{extra}'
                f = functions.get((c["path"],c["name"]))
                href = (f'index.html#function/{f["id"]}/{c["line"]}' if group["side"]=="head" and f
                        else source_target(group["side"],c["path"],c["line"]))
                readers.append(link(label,href))
        for t, index in sorted(scoped_tables):
            table = project["tables"][t]
            scope = table["scopes"][index]
            readers.append(link(f'Inspect {table["name"]} · {scope["kind"]} {scope["name"]}', f"index.html#table/{t}/{index}"))
        for t in sorted(table_ids - {t for t, _ in scoped_tables}):
            readers.append(link("Inspect table "+project["tables"][t]["name"], f"index.html#table/{t}"))
        if limits or review["impact"]["skipped_changes"] or review["impact"]["truncated_groups"]:
            readers.append(link("Inspect limits on the source impact search", "review.html#impact"))
        section("Possible downstream effects",readers)
        tests = []
        statuses = []
        if row := test_bindings.get(i):
            for side in ("head","base"):
                picked = row[side]
                if picked["state"] == "absent":
                    continue
                statuses.append(f'{side.title()} · {STATE_LABEL[picked["state"]]}')
                for tid in picked["direct"]:
                    test = test_rows[side][tid]
                    label = f'{side.title()} · {test["label"] or tid} · {test["status"] or "no verdict"}'
                    tests.append(link(label, "review.html#"+_anchor(side,"test",tid)))
                    test_file = plan["runs"][side]["files"].get(test["file"], {})
                    if test_file.get("state") in {"complete", "excerpt"}:
                        tests.append(link(f'{side.title()} · inspect assertion file {test["file"]}',
                                          "review.html#"+_anchor(side,"file",test["file"])))
        section("Tests with attributed hits",tests," · ".join(statuses))
        if change.get("head"):
            section("Recorded execution", recorded[key],
                    f"No source-matched span or write marker in the {len(runs)} attached head runs." if runs
                    else "No head replay attached.")
        gaps = []
        for site in unresolved[key]:
            guidance = project.get("gap_guidance", {}).get(site["kind"], "Inspect the runtime binding at this source site.")
            gaps.append(link(f'{site["target"]} · {guidance}', source_target("head", site["path"], site["line"])))
        section("Open questions at this binding",gaps)
        result.append(dict(change=i,name=change["name"],path=change["path"],head_function=head["id"] if head else None,
                           head_tables=sorted(table_ids),head_table_scopes=sorted(scoped_tables),sections=sections))
    return result


def render_investigation(row):
    h = lambda value:escape(safe_text(value),quote=True)
    html = [f'<section class="context" id="investigate-{row["change"]}"><h4>Follow this change</h4><dl>']
    for s in row["sections"]:
        html.append(f'<dt><strong>{h(s["title"])}</strong></dt><dd>')
        if s["links"]:
            html.append('<ul>' + ''.join(f'<li><a href="{h(x["href"])}">{h(x["label"])}</a></li>' for x in s["links"]) + '</ul>')
            if s["total"] > LIMIT:
                html.append(f'<small>Showing {LIMIT} of {s["total"]} links.</small>')
        else:
            html.append(f'<p>{h(s["empty"])}</p>')
        html.append('</dd>')
    return ''.join(html) + '</dl></section>'
