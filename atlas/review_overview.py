"""Bounded, source-linked change neighborhoods in a standalone PR review."""
from collections import Counter, defaultdict
from heapq import nsmallest
import json
from textwrap import wrap

from .change_explanation import source_detail
from .evidence import revision_binding_kind
from .index import APPLICATION_KINDS
from .review import TABLE_FACTS
from .test_plan_view import _anchor


MAX_FUNCTIONS = 6
MAX_PER_KIND = 3
SIDES = ("base", "head")

STYLE = """
.review-overview{margin:1.2rem 0 1.5rem;padding:clamp(1rem,2.4vw,1.6rem);background:var(--paper);border:1px solid var(--edge);border-top:4px solid var(--ident)}
.review-overview h2,.review-overview h3{margin-top:0}.review-overview .takeaway{font-size:1.15rem;line-height:1.55;max-width:82ch;margin:.5rem 0}
.route-map{margin-top:1rem}.route-map fieldset{min-width:0;margin:0;padding:.6rem .8rem;border:1px solid var(--edge)}.route-map legend{font-weight:600}.route-map fieldset>label{margin-right:1rem;white-space:nowrap}
.route-map a:focus-visible,.route-map summary:focus-visible,.route-map input:focus-visible{outline:3px solid #a74d12;outline-offset:3px}
.route-graph{margin:.8rem 0}.route-graph>summary{padding:.5rem 0}.route-map ol{list-style:none;margin:.4rem 0;padding:0}
.route-canvas{overflow:auto;margin:.6rem 0;border:1px solid var(--edge);background:#f9faf6}.neighborhood-svg{width:100%;height:auto;min-width:49rem;display:block;font:13px system-ui,sans-serif;fill:var(--ink)}
.route-axis{font-size:11px;font-weight:650;fill:var(--soft)}.network-edge{fill:none;stroke-width:2;stroke:#54657c}.network-edge.added{stroke:#216344;stroke-width:3}.network-edge.removed{stroke:#944717;stroke-width:2.5;stroke-dasharray:5 4}
.network-node rect{fill:#fffefa;stroke:#869891}.network-node.focal rect{fill:#20483e;stroke:#13392f}.network-node.focal text{fill:white}.network-node text{font-weight:650}.network-node .route-node-detail{font-size:10px;font-weight:400}
.network-node:hover rect,.network-node:focus rect{stroke:#aa510d;stroke-width:3}.route-key li:target{outline:2px solid #a65b11;outline-offset:2px}.route-key li{margin:.35em 0}
.route-map fieldset:has(input[value=base]:checked) [data-side=head],.route-map fieldset:has(input[value=head]:checked) [data-side=base]{display:none}
.route-map .route-note{font-size:.86rem;color:var(--soft);margin:.6rem 0}.route-map code,.review-overview .takeaway code,.route-key{overflow-wrap:anywhere}.route-key ol{list-style:decimal;padding-left:1.6rem}
"""


def _wrapped(value, width):
    rows = wrap(value, width, max_lines=2, placeholder="…")
    return rows or [value]


def _key(row):
    return row["path"], row["name"]


def _term(label):
    from .render import _h
    return '<code>' + _h(label) + '</code>'


def _point(index, side, path, line, column=None):
    """Prefer in-page source for the graph so standalone and script-free readers can follow it."""
    from .render import _h
    label = _h(f"{path}:{line}" + (f":{column}" if column else ""))
    anchor = index.lines.get((side, path, line))
    return f'<a href="#{anchor}">{label}</a>' if anchor else label


def _target(write):
    field = write.get("field")
    return write["dataset"] + ("." + field if field else "")


def _reading(value):
    from .render import _h
    text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    if len(text) > 54:
        return None
    return "<code>" + _h(text) + "</code>"


def _test_link(side, test, text):
    return f'<a href="#{_anchor(side, "test", test["id"])}">{text}</a>'


def _selection(review):
    groups = {(_key(g), g["side"]): g for g in review.get("impact", {}).get("groups", [])}
    measured = defaultdict(list)
    observations = {(_key(o), o["scenario"]): o for o in review.get("observations", [])}
    for m in review.get("measurement_changes", []):
        o = observations.get((_key(m), m["scenario"]))
        if (o and o.get("pairing") in {"matching input digests", "matched by scenario name"}
                and m["status"] == "different captured values"):
            measured[_key(m)].append((m, o))
    queries = defaultdict(list)
    for q in review.get("query_changes", []):
        queries[q["path"], q["function"]].append(q)

    plan = review.get("test_plan") or {}
    bindings = {b["change_index"]: b for b in plan.get("bindings", [])}
    tests = {s: {t["id"]: t for t in (plan.get("runs", {}).get(s) or {}).get("tests", [])}
             for s in SIDES}

    def rank(i):
        c = review["changes"][i]
        key = _key(c)
        readers = sum(len(groups.get((key, s), {}).get("consumers", [])) for s in SIDES)
        return (not bool(measured.get(key)), not bool(readers), not bool(c.get("added") or c.get("removed")),
                c.get("basis") == "Layout or comments changed", i)

    order = nsmallest(MAX_FUNCTIONS, range(len(review["changes"])), key=rank)
    return groups, measured, queries, bindings, tests, order


def _direct(review, binding, tests, side):
    run = (review.get("evidence") or {}).get(side)
    if revision_binding_kind(run) not in {"ci-commit", "resq-commit"}:
        return []
    row = binding.get(side) or {}
    if row.get("state") != "reported-hit":
        return []
    return [tests[side][i] for i in row.get("direct", []) if i in tests[side]]


def _transition(change, queries):
    """Describe a single removed binding-dependent update and a single added named update precisely."""
    if change.get("status") == "uncertain":
        return None
    before = [q for row in queries for q in row.get("base", [])]
    after = [q for row in queries for q in row.get("head", [])]
    if len(before) != 1 or len(after) != 1:
        return None
    a, b = before[0], after[0]
    inputs = a.get("inputs", [])
    dest = b.get("destination") or {}
    if (a.get("operation") != "update" or b.get("operation") != "update"
            or a.get("effect") != "binding-dependent" or b.get("effect") != "named-write"
            or dest.get("kind") != "named-table" or len(inputs) != 1
            or inputs[0].get("kind") != "binding" or inputs[0].get("name") != dest.get("name")):
        return None
    # Take the output from this query. Other expressions can start on the same source line.
    fields = {col["output"] for col in b.get("columns", []) if col.get("output")}
    target = dest["name"] + "." + next(iter(fields)) if len(fields) == 1 else dest["name"]
    return (f'the base update takes {_term(dest["name"])} through a binding. The head update names the table '
            f'directly and can write {_term(target)}.')


def _takeaway(review, i, groups, measured, queries, binding, tests):
    from .render import _h, _new_writes
    change = review["changes"][i]
    key = _key(change)
    name = _term(change["name"])
    if transition := _transition(change, queries.get(key, [])):
        sentence = f'In <a href="#change-{i}">{name}</a>, ' + transition
    else:
        targets = _new_writes(change)
        if targets:
            detail = "adds a possible write site for " + _term(targets[0]) + "."
        elif specific := source_detail(change, queries.get(key, [])):
            detail = _h(specific)
        else:
            detail = _h(change.get("basis") or change["status"]) + "."
        sentence = f'<a href="#change-{i}">{name}</a> · {detail}'
    readers = groups.get((key, "head"), {}).get("consumers", [])
    unique = len({_key(row) for row in readers})
    if unique:
        noun = "reader function" if unique == 1 else "reader functions"
        clause = " if the names resolve to the same dataset" if any(r.get("invocation_namespace") for r in readers) else ""
        sentence += f' The source scan lists <a href="#impact">{unique} possible {noun}</a>{clause}.'

    evidence = []
    if rows := measured.get(key):
        m, observation = rows[0]
        match = observation["pairing"]
        a, b = _reading(m["base"]), _reading(m["head"])
        values = f' was {a} at base and {b} at head' if a is not None and b is not None else ' had different recorded values'
        scenario = _h(m["scenario"])
        context = (f'For matching inputs in “{scenario}”' if match == "matching input digests"
                   else f'In the two runs named “{scenario}”')
        evidence.append(f'{context}, {_h(m["measurement"])}{values}.')
        old, new = observation["base"], observation["head"]
        for key in sorted(old.keys() & new.keys()):
            if (key != m["measurement"] and type(old[key]) in (int, float, bool)
                    and json.dumps(old[key]) == json.dumps(new[key]) and (reading := _reading(old[key]))):
                evidence.append(f'{_h(key)} stayed at {reading}.')
                break
    direct = _direct(review, binding, tests, "head")
    if direct:
        t = direct[0]
        text = _test_link("head", t, _h(t["label"] or t["id"]))
        src = t.get("case_source") or {}
        recorded = src.get("reported_assertions")
        count = "" if recorded is None else f' with {recorded} recorded assertion' + ("" if recorded == 1 else "s")
        verdict = {"pass":"passed", "fail":"failed", "error":"reported an error", "skip":"was skipped"}.get(
            t["status"], "reported " + _h(t["status"]))
        evidence.append(f'Head test {text} {verdict}{count}.')
        from .test_plan_view import test_detail_summary
        if detail := test_detail_summary(t, max_len=120):
            evidence.append(f'Reported detail: {_h(detail)}.')
        candidates = src.get("assertions") or []
        if src.get("state") == "candidate" and candidates:
            expr = candidates[0]["expression"]
            if len(expr) <= 80 and not candidates[0].get("excerpt_truncated"):
                evidence.append('Its candidate test source includes ' + _term(expr) + '.')
    elif not review.get("evidence", {}).get("head"):
        evidence.append('No head test run was attached.')
    elif not binding:
        evidence.append('Inspect the <a href="#evidence">attached head test results</a> for coverage.')
    elif change.get("head"):
        evidence.append('The supplied head evidence has no revision-attributed test hit for this definition.')
    extra = "<p>" + " ".join(evidence) + "</p>" if evidence else ""
    return '<p class="takeaway">' + sentence + "</p>" + extra


class _Neighborhood:
    def __init__(self, number):
        self.prefix = f'neighborhood-{number}'
        self.nodes = {}
        self.edges = {}

    def node(self, key, label, role, layer, side, reference, *, caption=None):
        row = self.nodes.setdefault(key, dict(id=len(self.nodes), label=label, roles={}, captions={}, layer=layer, refs={}))
        row["roles"][role] = None
        row["captions"][caption or role] = None
        row["refs"].setdefault(side, {})[reference] = None
        return key

    def edge(self, start, end, label, side, change="present"):
        self.edges.setdefault((start, end, label, change), set()).add(side)

    def render(self, title, first, omitted):
        from .render import _h
        prefix = self.prefix
        columns = [[(key, n) for key, n in self.nodes.items() if n["layer"] == layer] for layer in range(4)]
        height = max(180, max(map(len,columns))*85 + 42)
        coords = {key:(16+level*237, 27 + (j+.5)*(height-38)/len(column))
                  for level, column in enumerate(columns) for j,(key,_) in enumerate(column)}
        group_id = prefix + '-diagram'
        parts = [f'<details class="route-graph"{" open" if first else ""}><summary>{title}</summary>',
                 f'<div class="route-canvas" tabindex="0" role="region" aria-label="Scrollable graph for {_h(self.nodes["focus"]["label"])}">',
                 f'<svg id="{group_id}" class="neighborhood-svg" viewBox="0 0 938 {height}" role="group" aria-labelledby="{prefix}-title {prefix}-desc">',
                 f'<title id="{prefix}-title">Change neighborhood for {_h(self.nodes["focus"]["label"])}</title>',
                 f'<desc id="{prefix}-desc">Follow arrows from possible callers and observed tests to the changed function, source operands and possible readers. Select a node to inspect its citations. Text relationships follow the diagram.</desc>',
                 '<defs>']
        for kind, color in (("present","#54657c"),("added","#216344"),("removed","#944717")):
            parts.append(f'<marker id="{prefix}-{kind}" markerUnits="userSpaceOnUse" markerWidth="9" markerHeight="9" refX="8" refY="4.5" orient="auto"><path d="M0 0 L9 4.5 L0 9 Z" fill="{color}"/></marker>')
        parts.append('</defs>')
        for j, label in enumerate(("Callers and tests","Changed function","Source targets","Possible readers")):
            parts.append(f'<text class="route-axis" x="{16+j*237}" y="17">{label}</text>')
        records = []
        parallels = Counter((start, end) for start, end, _, _ in self.edges)
        slots = Counter()
        for (start,end,label,kind), sides in self.edges.items():
            side = "both" if len(sides)==2 else next(iter(sides))
            src,dst = self.nodes[start],self.nodes[end]
            x,y = coords[start]; tx,ty = coords[end]
            pair = start, end
            offset = (slots[pair] - (parallels[pair] - 1) / 2) * min(11, 48 / parallels[pair])
            slots[pair] += 1
            y, ty = y + offset, ty + offset
            left,right=x+195,tx-4
            cx=(left+right)/2
            prefix_text = "Base and head" if side == "both" else side.title()
            words = f'{prefix_text} · {src["label"]} → {dst["label"]} · {label}'
            parts.append(f'<path data-side="{side}" class="network-edge {kind}" data-from="{src["id"]}" data-to="{dst["id"]}" d="M{left} {y:.1f} C{cx:.1f} {y:.1f} {cx:.1f} {ty:.1f} {right} {ty:.1f}" marker-end="url(#{prefix}-{kind})"><title>{_h(words)}</title></path>')
            records.append(f'<li data-side="{side}">{_h(prefix_text)} · {_h(src["label"])} → {_h(dst["label"])} · {_h(label)}</li>')
        evidence = []
        for key,n in self.nodes.items():
            x,y = coords[key]
            side = "both" if len(n["refs"])==2 else next(iter(n["refs"]))
            sides = "Base + head" if side=="both" else side.title()
            id_ = f'{prefix}-site-{n["id"]}'
            name = _h(n["label"])
            roles = sorted(n["roles"], key=lambda role: (not role.startswith("Possible write"), role))
            desc = _h(" · ".join(roles))
            caption = next(iter(n["captions"])) if len(n["captions"]) == 1 else "Multiple source relationships"
            if any("write" in role.lower() for role in roles) and any(
                    "read" in role.lower() or "input" in role.lower() for role in roles):
                caption = "Read and write evidence"
            title_lines, detail_lines = _wrapped(n["label"], 25), _wrapped(caption, 31)
            position = y - (len(title_lines) * 15 + len(detail_lines) * 12) / 2 + 11
            copy = []
            for css, lines, step in (("route-node-label", title_lines, 15), ("route-node-detail", detail_lines, 12)):
                for line in lines:
                    copy.append(f'<text class="{css}" x="{x+8}" y="{position:.1f}">{_h(line)}</text>')
                    position += step
            parts.append(f'<a data-node="{n["id"]}" data-side="{side}" class="network-node{" focal" if key=="focus" else ""}" href="#{id_}" aria-label="{name}, {desc}, {sides}. Inspect citations">'
                         f'<title>{name} · {desc} · {sides}</title><rect x="{x}" y="{y-34:.1f}" rx="6" width="195" height="68"/>'
                         + "".join(copy) + '</a>')
            links = []
            for s,refs in n["refs"].items():
                links.append(f'<span data-side="{s}">{s.title()} · ' + ' · '.join(refs) + '</span>')
            evidence.append(f'<li id="{id_}" data-side="{side}"><strong>{name}</strong> · {desc} · ' + ' '.join(links) + '</li>')
        parts.extend(['</svg></div>',
                      '<details class="route-key"><summary>Relationships and source citations</summary><ul>' + "".join(evidence) + '</ul>',
                      '<ol>' + ''.join(records) + '</ol></details>'])
        if omitted:
            parts.append('<p class="route-note">' + ' · '.join(omitted) + ' in the detailed review.</p>')
        parts.append('</details>')
        return ''.join(parts)


def _graph(review, index, i, groups, binding, tests, first):
    from .render import _h, fact_label, site_label
    c = review["changes"][i]
    name,path = c["name"],c["path"]
    graph, omitted = _Neighborhood(i), []
    scoped_operands = defaultdict(set)
    for side in SIDES:
        for row in groups.get((_key(c), side), {}).get("consumers", [])[:MAX_PER_KIND]:
            w = row["write"]
            scoped_operands[_target(w)].add(("write", row["scope_kind"] + " " + row["scope"], w["dataset"], w["field"]))
    for side, delta, sign in (("base","removed","− Removed site"),("head","added","+ Added site")):
        definition = c.get(side)
        if not definition:
            continue
        def point(row, source_path=path):
            return _point(index, side, row.get("path",source_path), row["line"], row.get("column"))
        def limited(items, label):
            if len(items)>MAX_PER_KIND:
                omitted.append(f'{side.title()} · {len(items)-MAX_PER_KIND} more {label}')
            return items[:MAX_PER_KIND]
        focus = graph.node("focus", name, c["status"].capitalize() + " definition", 1, side,
                           point(definition) + f' · <a href="#change-{i}">Compare source</a>')
        group = groups.get((_key(c), side), {})
        callers = [v for v in c.get("callers", []) if v.get("side","head" if c.get("head") else "base")==side]
        for v in limited(callers, "caller sites"):
            node = graph.node(("caller",*_key(v)),v["name"],"Possible caller",0,side,point(v))
            graph.edge(node,focus,"possible call site",side)
        for test in limited(_direct(review,binding,tests,side),"test hits"):
            node = graph.node(("test",test["id"]),test["label"] or test["id"],"Test case",0,side,
                              _test_link(side,test,"Test result · "+_h(test["status"])))
            graph.edge(node,focus,"recorded function entry",side)
        # An impact reader belongs to one scoped write candidate. Its presence in the graph
        # says nothing about whether the reader itself changed or actually executed.
        plotted = set()
        for row in limited(group.get("consumers", []),"reader sites"):
            w = row["write"]
            name_at_site = _target(w)
            scope = row["scope_kind"] + " " + row["scope"]
            target = graph.node(("write",scope,w["dataset"],w["field"]),name_at_site,"Possible write · "+scope,
                                2,side,point(w),caption="Write · "+row["scope"])
            change = w.get("change")
            site_delta = change=="site-delta"
            write_label = sign + " · possible write" if site_delta else "Possible write · " + str(change or "site")
            graph.edge(focus,target,write_label,side,delta if site_delta else "present")
            plotted.add((name_at_site,w["line"]))
            node = graph.node(("reader",scope,*_key(row)),row["name"],"Possible reader",3,side,point(row))
            condition = " if both names resolve to the same dataset" if row["invocation_namespace"] else ""
            graph.edge(target,node,"possible "+row["role"]+" reader in "+scope+condition,side)
        facts = c.get(delta, [])
        # Share the visual operand only when a single scoped target has this spelling.
        # The separate edges and citations retain the basis for read and write sites.
        remaining = [f for f in facts if not (f["kind"] in {"write-column-by-name","write-table-by-name"}
                     and (f["target"],f["line"]) in plotted)]
        for f in limited(remaining,"source effects"):
            operand = ("operand", f["kind"], f["target"])
            if f["kind"] in TABLE_FACTS | {"unresolved-update-target"}:
                scopes = scoped_operands[f["target"]]
                operand = next(iter(scopes)) if len(scopes) == 1 else ("data operand", f["target"])
            node = graph.node(operand,f["target"],fact_label(f["kind"]),2,side,point(f))
            graph.edge(focus,node,sign+" · "+site_label(f),side,delta)
        changed_calls = {(f["kind"],f["line"],f.get("column")) for f in facts if f["kind"] in APPLICATION_KINDS}
        calls = [f for f in definition.get("facts", []) if f["kind"] in APPLICATION_KINDS
                 and (f["kind"],f["line"],f.get("column")) not in changed_calls]
        for f in limited(calls,"application sites"):
            node = graph.node(("operand",f["kind"],f["target"]),f["target"],fact_label(f["kind"]),2,side,point(f))
            graph.edge(focus,node,site_label(f),side)
    if not graph.nodes:
        return ""
    title = f'{_term(name)} · {_h(path)} · {_h(c["status"])}'
    return graph.render(title,first,omitted)


def overview_html(review, index):
    intro = '<section class="review-overview" aria-labelledby="review-takeaway"><h2 id="review-takeaway">Change at a glance</h2>'
    if not review["changes"]:
        links = [(k, anchor, label) for k, anchor, label in (
            ("schema_changes", "schema-changes", "table declarations"), ("startup_changes", "startup", "top-level source"),
            ("deployment_changes", "deployment", "deployment declarations"), ("guide_changes", "guide-changes", "capability guides"),
            ("timer_changes", "timers", "timers")) if review.get(k)]
        text = "No changes to supported named functions were identified."
        if links:
            text += " Review " + ", ".join(f'<a href="#{a}">{label}</a>' for _, a, label in links) + "."
        elif files := review.get("changed_files"):
            text += " Git records a q file change in " + _term(files[0]["path"]) + "."
        if review.get("diagnostics") or any(review.get("partial_sources", {}).values()):
            text += ' Inspect the <a href="#gaps">source analysis gaps</a>.'
        return intro + '<p class="takeaway">' + text + '</p></section>'

    groups, measured, queries, bindings, tests, order = _selection(review)
    i = order[0]
    summary = _takeaway(review, i, groups, measured, queries, bindings.get(i, {}), tests)
    count = len(review["changes"])
    limit = (f' Showing {len(order)} of {count} changed functions. <a href="#changes">See all {count}.</a>'
             if count > MAX_FUNCTIONS else "")
    graph = ['<section class="route-map" aria-labelledby="route-map-title"><h3 id="route-map-title">Change neighborhood</h3>',
             '<p class="route-note">Arrows show the direction of each relationship. Base and head identify the revision. '
             'Thick green lines mark added sites, dashed brown lines mark removed sites, and thin solid lines show relationships recorded on the indicated revisions. Select a node to inspect its citations.' + limit + '</p><fieldset><legend>Show revisions</legend>']
    for value, label in (("both", "Both"), ("base", "Base"), ("head", "Head")):
        checked = ' checked' if value == 'both' else ''
        graph.append(f'<label><input type="radio" name="map-side" value="{value}"{checked}> {label}</label>')
    graph.extend(_graph(review, index, j, groups, bindings.get(j, {}), tests, j == i) for j in order)
    graph.append('</fieldset></section></section>')
    return intro + summary + "".join(graph)
