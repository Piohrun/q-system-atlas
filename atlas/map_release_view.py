"""Offline evidence views for dependency changes and per-process release advice."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape

from .source_browser import available_link, linked_sources


SIDES = ("base", "head")
GRAPH_EDGES = 6
GRAPH_SCOPES = 6
PAGE = 12
PREVIEW = 48
MAX_SITES = 6
STATUS = {
    "added-process": "Process added",
    "removed-process": "Process removed",
    "uncertain": "Needs investigation",
    "restart-review": "Review restart procedure",
    "reload-review": "Review reload procedure",
    "contract-review": "Review interface compatibility",
    "layout-only": "Layout-only change",
    "no-known-change": "No known input change",
}
STYLE = """
.mr{margin:2rem 0}.mr>p{margin:.45rem 0}.mr h3{margin:.8rem 0 .3rem}.mr h4{margin:.65rem 0 .2rem}
.mr-card{border:1px solid var(--edge,#bcc7bd);background:var(--paper,#fff);padding:.15rem .85rem;margin:.45rem 0;overflow-wrap:anywhere}
.mr-card>summary{padding:.65rem 0;font-size:1.02rem}.mr-card>summary span{font-weight:400;margin-left:.6em}
.mr a:focus-visible,.mr summary:focus-visible,.mr [tabindex]:focus-visible{outline:3px solid #a3541e;outline-offset:2px}
.mr figure{margin:.5rem 0}.mr figcaption,.mr .mr-note{font-size:.9rem;color:#41544a}.mr-canvas,.mr-scroll{overflow:auto}
.mr-canvas{border:1px solid #c5cfc5;background:#f7f9f5}.mr svg{display:block;min-width:40rem;width:100%;height:auto;font:13px system-ui,sans-serif}
.mr svg text{fill:#22372d}.mr svg .mr-endpoint rect{fill:white;stroke:#8c9d93}.mr svg .mr-role{font-size:10.5px;fill:#465d50}
.mr svg .mr-wire{fill:none;stroke-width:2}.mr svg .mr-add .mr-wire{stroke:#237048}.mr svg .mr-remove .mr-wire{stroke:#9a481d;stroke-dasharray:6 3}
.mr svg .mr-add rect{fill:#e2f1e6;stroke:#237048}.mr svg .mr-remove rect{fill:#faeee4;stroke:#9a481d}
.mr svg a:hover rect,.mr svg a:focus rect{stroke:#113d64;stroke-width:3}.mr svg .mr-relation text{font-weight:640}
.mr ul,.mr ol{margin:.25rem 0 .7rem}.mr li{margin:.37rem 0}.mr li:target,.mr-card:target{outline:2px solid #8f541f;outline-offset:2px}
.mr p{margin:.35rem 0}.mr td,.mr th{padding:.3rem .55rem}.mr td code{white-space:nowrap}
.mr .mr-target{scroll-margin-top:3rem}.mr-card:has(.mr-target:target){border-color:#8f541f}.mr .mr-detail{padding:.35rem 0;border-top:1px solid var(--edge,#c5cfc5)}.mr .mr-detail>summary{font-size:.92rem}
.mr .mr-reading{margin:.5rem 0 .8rem}.mr .mr-scope{font-size:.84rem;color:#42574a}
@media(max-width:580px){.mr-card{padding:.1rem .55rem}.mr-card>summary span{display:block;margin:0 .85rem}.mr figcaption{line-height:1.4}}
"""


def _h(value):
    from .render import safe_text
    return escape(safe_text(value), quote=True)


def _anchor(prefix, *parts):
    # Parts are framed by their byte lengths, so names containing separators stay distinct.
    digest = sha256()
    for part in parts:
        encoded = part.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big") + encoded)
    return prefix + digest.hexdigest()[:24]


def process_anchor(name):
    return _anchor("release-process-", name)


def map_anchor(scope_kind, name):
    return _anchor("map-scope-", scope_kind, name)


def _count(number, singular, plural=None):
    return f'{number} {singular if number == 1 else plural or singular + "s"}'


def _short(text, limit):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _label(slug):
    return slug.replace("-", " ").replace("_", " ")


def _relation_label(kind):
    from .render import LABELS
    return LABELS.get(kind, _label(kind))


def _digest(value):
    if not value:
        return "—"
    return f'<code title="{_h(value)}">{_h(value[:12])}</code>'


def _source(site, side):
    path = site.get("path")
    if not path:
        return ""
    col, line = site.get("column"), site.get("line")
    loc = path
    if line:
        loc += f":{line}"
        if col:
            loc += f":{col}"
    if site.get("pointer"):
        loc += " " + site["pointer"]
    label = _h(f"{side.title()} · {loc}")
    url = available_link(side, path, line, col)
    return f'<a href="{_h(url)}">{label}</a>' if url else f'<span>{label}</span>'


def _json_hint():
    if linked_sources.get() is not None:
        return '<a href="data/review.json">Open the review JSON</a>.'
    return 'Use <code>qatlas review --format json</code> for the recorded details.'


def _remaining(total, shown, what):
    return f'<p class="mr-note">Showing {shown} of {total} {what}. {_json_hint()}</p>' if total > shown else ""


def _pages(items, render, title):
    """Keep small groups direct, and expose larger groups through native disclosures."""
    if len(items) <= PAGE:
        return '<ul>' + ''.join(render(i, v) for i, v in enumerate(items)) + '</ul>' if items else ""
    parts = []
    for start in range(0, len(items), PAGE):
        group = items[start:start + PAGE]
        parts.append(f'<details class="mr-detail"><summary>{_h(title)} {start+1}–{start+len(group)}</summary><ul>')
        parts.extend(render(start+i, item) for i, item in enumerate(group))
        parts.append('</ul></details>')
    return "".join(parts)


def _gap_details(info, side, *, analysis=False, label="gaps"):
    if not info:
        return ""
    prefix = "analysis_" if analysis else ""
    gaps = info.get(prefix + "gaps", [])
    total = info.get(prefix + "gap_count", len(gaps))
    if not total:
        return ""
    items = []
    for gap in gaps[:PAGE]:
        where = _source(gap, side)
        items.append('<li>' + _h(gap.get("reason") or gap.get("message") or gap.get("kind") or "Unresolved input")
                     + (' · ' + where if where else '') + '</li>')
    return (f'<details class="mr-detail"><summary>{side.title()} {label} · {total}</summary><ul>{"".join(items)}</ul>'
            + _remaining(total, len(items), "gaps") + '</details>')


def _endpoint(edge, field):
    return (edge[field + "_kind"], edge[field], edge.get(field + "_path") or "",
            edge.get(field + "_owner") or "")


def _map_svg(prefix, rows):
    """Lay out each revision change as a labelled wire between unique typed endpoints."""
    if not rows:
        return ""
    by_node = defaultdict(list)
    sources, targets = set(), set()
    for i, (_, edge) in enumerate(rows):
        source, target = _endpoint(edge, "source"), _endpoint(edge, "target")
        sources.add(source)
        targets.add(target)
        by_node[source].append(i)
        by_node[target].append(i)
    # An endpoint can be both caller and callee. Assign it to one side only.
    left = sources - targets
    right = targets - sources
    for node in sorted(sources & targets):
        (left if len(left) <= len(right) else right).add(node)
    height = max(len(left), len(right), len(rows)) * 61 + 28
    positions = {}
    for nodes, x in ((left, 12), (right, 547)):
        ordered = sorted(nodes, key=lambda key: (sum(by_node[key])/len(by_node[key]), key))
        for i, node in enumerate(ordered):
            positions[node] = (x, 14 + (i + .5)*(height - 28)/len(nodes))
    arrow = prefix + "-arrow"
    parts = [f'<figure><div class="mr-canvas" role="region" tabindex="0" aria-label="Scrollable dependency changes">'
             f'<svg viewBox="0 0 750 {height}" role="group" aria-labelledby="{prefix}-title"><title id="{prefix}-title">'
             'Changed map relationships</title><defs>']
    for state, color in (("added", "#237048"), ("removed", "#9a481d")):
        parts.append(f'<marker id="{arrow}-{state}" markerWidth="7" markerHeight="7" refX="6" refY="3.5" '
                     f'orient="auto"><path d="M0 0L7 3.5L0 7Z" fill="{color}"/></marker>')
    parts.append('</defs>')
    for i, (state, edge) in enumerate(rows):
        sx, sy = positions[_endpoint(edge, "source")]
        tx, ty = positions[_endpoint(edge, "target")]
        y = round(14 + (i + .5)*(height-28)/len(rows), 1)
        start, mid_start = (sx+191, 239) if sx == 12 else (sx, 511)
        end, mid_end = (tx+193, 239) if tx == 12 else (tx-2, 511)
        a, b = (start+mid_start)/2, (end+mid_end)/2
        word = 'Added' if state == 'added' else 'Removed'
        marker = '+' if state == 'added' else '−'
        title = f'{word} · {edge["source"]} → {edge["target"]} · {_relation_label(edge["kind"])}'
        parts.append(f'<a href="#{prefix}-e{i}" class="mr-relation mr-{"add" if state=="added" else "remove"}" '
                     f'data-direction="{state}" aria-label="{_h(title)}"><title>{_h(title)}</title>'
                     f'<path class="mr-wire" d="M{start} {sy-4:.1f} C{a} {sy-4:.1f} {a} {y-5:.1f} {mid_start} {y-5:.1f}"/>'
                     f'<path class="mr-wire" marker-end="url(#{arrow}-{state})" d="M{mid_end} {y+5:.1f} '
                     f'C{b} {y+5:.1f} {b} {ty+4:.1f} {end} {ty+4:.1f}"/><rect x="239" y="{y-14:.1f}" width="272" '
                     f'height="28" rx="5"/><text x="375" y="{y+4:.1f}" text-anchor="middle">'
                     f'{marker} {_h(_short(_relation_label(edge["kind"]), 31))}</text></a>')
    for node, (x, y) in positions.items():
        kind, name, path, owner = node
        description = " · ".join(filter(None, (_label(kind), owner, path)))
        title = f'{name} · {description}'
        parts.append(f'<g class="mr-endpoint"><title>{_h(title)}</title><rect x="{x}" y="{y-21:.1f}" width="191" '
                     f'height="42" rx="5"/><text x="{x+8}" y="{y-2:.1f}">{_h(_short(name, 23))}</text>'
                     f'<text class="mr-role" x="{x+8}" y="{y+13:.1f}">{_h(_short(description, 28))}</text></g>')
    parts.append('</svg></div><figcaption>Solid + arrows were added at head. Dashed − arrows were present at base. '
                 'Select a relationship for its evidence.</figcaption></figure>')
    return "".join(parts)


def _edge_evidence(prefix, index, row):
    state, edge = row
    sites = edge.get("sites", [])
    label = {"added":"Added at head", "removed":"Removed from base", "uncertain":"Uncertain comparison"}[state]
    if state == "uncertain" and edge.get("direction"):
        label += " · " + ("Seen at base" if edge["direction"] == "removed" else "Seen at head")
    via = edge.get("via")
    qualifiers = [value for value in (edge.get("basis"), edge.get("resolution"), edge.get("phase")) if value]
    for end in ("source", "target"):
        if owner := edge.get(end + "_owner"):
            qualifiers.append(f"{end} process {owner}")
        if path := edge.get(end + "_path"):
            qualifiers.append(f"{end} file {path}")
    if via:
        qualifiers.append(f'via {via}' + (f' ({edge["via_path"]})' if edge.get("via_path") else ''))
    if edge.get("reason"):
        qualifiers.append(edge["reason"])
    where = [_source(site, site["side"]) for site in sites[:MAX_SITES]]
    total = edge.get("site_count", len(sites))
    refs = (" · ".join(filter(None, where)) + (" · " if where and total > len(where) else "") +
            (f'{total-len(where)} additional sites' if total > len(where) else ''))
    return (f'<li id="{prefix}-e{index}"><strong>{label}</strong> · <code>{_h(edge["source"])}</code> → '
            f'<code>{_h(edge["target"])}</code> · {_h(_relation_label(edge["kind"]))}'
            + (f'<p>{" · ".join(_h(q) for q in qualifiers)}</p>' if qualifiers else '')
            + (f'<p>{refs}</p>' if refs else '') + '</li>')


def _scope_counts(scope):
    counts = scope["counts"]
    return " · ".join(f'{counts.get(k, 0)} {k}' for k in ("added", "removed", "uncertain") if counts.get(k))


def _map_scope(scope, show_graph, opened):
    kind, name = scope["scope_kind"], scope["name"]
    anchor = map_anchor(kind, name)
    counts = _scope_counts(scope)
    base, head = scope["base"], scope["head"]
    gaps = any(side["gap_count"] or side.get("limited") for side in (base, head))
    label = counts or "No known relationship changed"
    if base["present"] != head["present"]:
        location = "Scope added" if head["present"] else "Scope removed"
        label = location + (" · " + counts if counts else "")
    if gaps:
        label += " · evidence gaps"
    parts = [f'<details class="mr-card"{" open" if opened else ""}><summary>{_h(name)} '
             f'<span>{_h(label)}</span></summary>']
    scope_word = 'Declared process' if kind == 'process' else 'File without a declared process scope'
    parts.append(f'<p id="{anchor}" class="mr-scope mr-target" tabindex="-1">{scope_word}</p>')
    if kind == 'process':
        parts.append(f'<p><a href="#{process_anchor(name)}">See release impact for {_h(name)}</a></p>')
    # Take examples from each direction before filling the remaining preview slots.
    buckets = {k: scope.get(k, []) for k in ("added", "removed", "uncertain")}
    rows = []
    for i in range(PREVIEW):
        for state, edges in buckets.items():
            if i < len(edges):
                rows.append((state, edges[i]))
    rows = rows[:PREVIEW]
    # An unidentified difference must never become a green or red diagram edge.
    verified = [row for row in rows if row[0] != 'uncertain']
    rows = verified + [row for row in rows if row[0] == 'uncertain']
    if show_graph and verified:
        parts.append(_map_svg(anchor, verified[:GRAPH_EDGES]))
        if len(verified) > GRAPH_EDGES:
            parts.append(f'<p class="mr-note">The diagram shows the first {GRAPH_EDGES} relationships in the list.</p>')
    if rows:
        parts.append('<details class="mr-detail"><summary>Relationship evidence</summary>' +
                     _pages(rows, lambda i, row: _edge_evidence(anchor, i, row), "Relationships") + '</details>')
    parts.append(_remaining(sum(scope["counts"].get(k,0) for k in buckets), len(rows), "relationships"))
    for side, info in (("base", base), ("head", head)):
        if not info["present"]:
            parts.append(f'<p>{side.title()} · Scope absent</p>')
        elif info.get("limited"):
            parts.append(f'<p>{side.title()} · Relationship limit reached. At least {info["edge_count"]} relationships '
                         'were identified. The fingerprint is unavailable.</p>')
        else:
            parts.append(f'<p class="mr-scope">{side.title()} · {info["edge_count"]} mapped relationships · '
                         + _digest(info["sha256"]) + '</p>')
        parts.append(_gap_details(info, side))
    parts.append('</details>')
    return "".join(parts)


def render_map_delta(report):
    """Return the dependency map section of an offline review."""
    summary = report["summary"]
    scopes = sorted(report["scopes"], key=lambda s: (not (s["counts"]["added"] or s["counts"]["removed"]),
                    not s["counts"]["uncertain"], not (s["base"]["gap_count"] or s["head"]["gap_count"]),
                    s["scope_kind"], s["name"]))
    parts = ['<section class="mr" id="map-delta"><h2>Dependency map changes</h2>']
    if summary["added"] or summary["removed"]:
        parts.append(f'<p class="mr-reading"><strong>{summary["added"]} added · {summary["removed"]} removed</strong>'
                     ' among the mapped relationships across scopes.</p>')
    else:
        parts.append('<p class="mr-reading">No confirmed relationship changes were found in the mapped source and declarations.</p>')
    created = sum(not s["base"]["present"] and s["head"]["present"] for s in scopes)
    removed = sum(s["base"]["present"] and not s["head"]["present"] for s in scopes)
    if created or removed:
        parts.append(f'<p>Scope inventory · {created} added · {removed} removed</p>')
    if summary["uncertain"] or summary["partial_scopes"]:
        parts.append('<p>' + _count(summary["uncertain"], "uncertain difference") + ' · '
                     + _count(summary["partial_scopes"], "scope") + ' with evidence gaps.</p>')
    limits = report.get("limits", {})
    cap = limits.get("sites_per_edge")
    if cap and any(len(e.get("sites", ())) >= cap for s in scopes for k in ("added","removed","uncertain")
                   for e in s.get(k, ())):
        parts.append(f'<p class="mr-note">Evidence retains up to {cap} locations per relationship.</p>')
    cap = limits.get("rows_per_category")
    if cap and any(s["counts"][k] > len(s[k]) for s in scopes for k in ("added","removed","uncertain")):
        parts.append(f'<p class="mr-note">The review JSON records counts and up to {cap} example relationships '
                     'for each change category in a scope.</p>')
    if not scopes:
        parts.append('<p>Neither revision supplies mapped process or file scopes.</p>')
    charts = 0
    quiet = []
    for i, scope in enumerate(scopes):
        has_change = bool(scope["added"] or scope["removed"])
        show_graph = has_change and charts < GRAPH_SCOPES
        charts += int(show_graph)
        card = _map_scope(scope, show_graph, i == 0 and bool(_scope_counts(scope)))
        if not _scope_counts(scope) and scope["base"]["present"] == scope["head"]["present"]:
            quiet.append(card)
        else:
            parts.append(card)
    if quiet:
        parts.append(f'<details class="mr-detail"><summary>Scopes without a confirmed relationship change · '
                     f'{len(quiet)}</summary>' + ''.join(quiet) + '</details>')
    parts.append('</section>')
    return "".join(parts)


def _hash_table(base, head):
    rows = ['<div class="mr-scroll"><table><caption>Fingerprints of the modeled inputs</caption>'
            '<thead><tr><th scope="col">Inputs</th><th scope="col">Base</th><th scope="col">Head</th></tr></thead><tbody>']
    for key, label in (("topology_sha256", "Mapped relationships"), ("semantic_sha256", "Startup and q syntax"),
                       ("release_sha256", "Declared deployment inputs"), ("contract_sha256", "Modeled interface")):
        a, b = (info.get(key) if info else None for info in (base, head))
        rows.append(f'<tr><th scope="row">{label}</th><td>{_digest(a)}</td><td>{_digest(b)}</td></tr>')
    return "".join(rows) + '</tbody></table></div>'


def _modeled_inputs(info, side):
    title = side.title()
    if info is None:
        return f'<p>{title} · No process declaration</p>'
    status = "Declared inputs resolved" if info["complete"] else "Input inventory incomplete"
    body = [f'<p><strong>{title}</strong> · {status}</p>']
    if info.get("runtime_id"):
        body.append(f'<p>Runtime · <code>{_h(info["runtime_id"])}</code></p>')
    if flags := info.get("launch_flags"):
        body.append('<p>Launch flags in order · ' + ' '.join(f'<code>{_h(v)}</code>' for v in flags) + '</p>')
    if order := info.get("load_order"):
        body.append('<details class="mr-detail"><summary>' + title + ' modeled startup order</summary><ol>')
        for step in order[:PREVIEW]:
            path = step["path"]
            where = _source({"path":path, "line":1}, side)
            ns = step.get("namespace")
            body.append(f'<li>{where}' + (f' · namespace <code>{_h(ns)}</code>' if ns else '') + '</li>')
        body.append('</ol>' + _remaining(len(order), min(len(order), PREVIEW), "load steps") + '</details>')
    body.append(_gap_details(info, side, label="deployment input gaps"))
    body.append(_gap_details(info, side, analysis=True, label="call and lineage analysis gaps"))
    return "".join(body)


def _change_file(_, row):
    path = row["path"]
    old, new = row.get("base"), row.get("head")
    was_present = old is not None or bool(row.get("base_mode"))
    is_present = new is not None or bool(row.get("head_mode"))
    change = "Added" if is_present and not was_present else "Removed" if was_present and not is_present else "Changed"
    refs = []
    for side, val in (("base", old), ("head", new)):
        if val is None:
            continue
        url = available_link(side, path, 1) if row.get("kind") == "q" else None
        label = f'{side.title()} {_digest(val)}'
        refs.append(f'<a href="{_h(url)}">{label}</a>' if url else label)
    old_mode, new_mode = row.get("base_mode"), row.get("head_mode")
    if old_mode and new_mode and old_mode != new_mode:
        refs.append(f'Git mode {_h(old_mode)} to {_h(new_mode)}')
    return f'<li><strong>{change}</strong> · <code>{_h(path)}</code> · ' + ' → '.join(refs) + '</li>'


def _receipt(item):
    match = {"head":"Match to head", "base":"Match to base", "both":"Match to both revisions",
             "neither":"No matching endpoint", "unverified":"Unverified"}.get(item["match"], "Unverified")
    reloads = item["reloads"]
    complete = item.get("reload_history_complete") is True
    body = [f'<article class="mr-detail"><h4>{_h(item["instance"])}</h4>',
            f'<p>Observed <time>{_h(item["captured_at"])}</time> · {match}</p>',
            f'<p>Reported build {_digest(item["build_revision"])} · Launch fingerprint {_digest(item["release_sha256"])}</p>',
            f'<p>{_h(item["reason"])}</p>']
    history = "reported complete" if complete else "completeness unconfirmed"
    if not reloads:
        body.append(f'<p>Zero reloads recorded since launch · {history}</p>')
    else:
        body.append(f'<details class="mr-detail"><summary>{_count(len(reloads), "reload")} recorded in order · {history}</summary><ol>')
        for event in reloads[:PREVIEW]:
            body.append(f'<li><code>{_h(event["path"])}</code> · {_digest(event["sha256"])}</li>')
        body.append('</ol>' + _remaining(len(reloads), min(PREVIEW,len(reloads)), "reloads") + '</details>')
    return "".join(body) + '</article>'


def _process_card(process, opened, known):
    name, status = process["process"], process["status"]
    title = STATUS.get(status, _label(status))
    parts = [f'<details class="mr-card"{" open" if opened else ""}>'
             f'<summary>{_h(name)} <span>{_h(title)}'
             + (' · Evidence incomplete' if process.get("incomplete_evidence") else '') + '</span></summary>',
             f'<p id="{process_anchor(name)}" class="mr-reading mr-target" tabindex="-1"><strong>Advice</strong> · {_h(process["advice"])}</p>']
    if process.get("incomplete_evidence"):
        models = [process[side] for side in SIDES if process.get(side)]
        if any(not model["complete"] for model in models):
            parts.append('<p>Deployment inputs are incomplete. Verify the input gaps before choosing a release action.</p>')
        if any(model.get("analysis_gap_count") for model in models):
            parts.append('<p>Some calls or data relationships are unresolved. Check this evidence when assessing behavior or compatibility.</p>')
    git_status = process.get("source_status")
    if git_status and git_status != status:
        finding = {"added-process":"Process declaration added", "removed-process":"Process declaration removed",
                   "restart-review":"Startup, state or deployment inputs require review",
                   "reload-review":"Function implementation changed", "contract-review":"Possible interface impact",
                   "layout-only":"Layout-only source change", "no-known-change":"No change in known inputs"}
        parts.append('<p>Git comparison · ' + _h(finding.get(git_status, _label(git_status))) + '</p>')
    if status == "uncertain":
        seen = set()
        for side in SIDES:
            info = process.get(side) or {}
            gaps = info.get("gaps") or []
            if not gaps:
                continue
            gap = next((g for g in gaps if g.get("path") and g.get("line")), gaps[0])
            message = gap["reason"]
            key = message, gap.get("path"), gap.get("line")
            if key in seen:
                continue
            seen.add(key)
            where = _source(gap, side) or side.title()
            parts.append(f'<p>{where} · {_h(message)}</p>')
    reasons = process.get("reasons", [])
    if reasons:
        def reason(_, item):
            refs = [_source(item[side], side) for side in SIDES if item.get(side)]
            where = ' · '.join(ref for ref in refs if ref)
            return '<li>' + _h(item["message"]) + (' · ' + where if where else '') + '</li>'
        parts.append(_pages(reasons[:PREVIEW], reason, "Reasons"))
        parts.append(_remaining(len(reasons), min(PREVIEW,len(reasons)), "reasons"))
    if peers := process.get("peers"):
        links = [(f'<a href="#{process_anchor(p)}">{_h(p)}</a>' if p in known else _h(p)) for p in peers[:PREVIEW]]
        parts.append('<p>Related processes · ' + ", ".join(links) + '</p>' +
                     _remaining(len(peers),len(links),"related processes"))
    parts.append(f'<p><a href="#{map_anchor("process", name)}">Open {_h(name)} in the dependency comparison</a></p>')
    files = process.get("changed_files", [])
    if files:
        parts.append(f'<details class="mr-detail"><summary>Changed deployment files · {len(files)}</summary>'
                     + _pages(files[:PREVIEW], _change_file, "Files")
                     + _remaining(len(files), min(PREVIEW, len(files)), "changed files") + '</details>')
    base, head = process.get("base"), process.get("head")
    parts.append('<details class="mr-detail"><summary>Modeled inputs and fingerprints</summary>' +
                 _hash_table(base, head))
    for side, info in (("base", base), ("head", head)):
        parts.append(_modeled_inputs(info, side))
    parts.append('</details>')
    deployed = process.get("deployed", [])
    if deployed:
        parts.append('<h3>Producer-reported instance evidence</h3>')
        parts.extend(_receipt(item) for item in deployed[:PREVIEW])
        parts.append(_remaining(len(deployed), min(PREVIEW, len(deployed)), "instance observations"))
    else:
        parts.append('<p class="mr-note">No deployed-instance receipt supplied for this process.</p>')
    return "".join(parts) + '</details>'


def render_release_impact(report):
    """Return source-derived advice and the separately supplied instance receipts."""
    rows = list(report["processes"])
    order = {"restart-review":0, "contract-review":1, "reload-review":2, "added-process":3, "removed-process":3,
             "uncertain":4, "layout-only":5, "no-known-change":6}
    rows.sort(key=lambda r: (order.get(r["status"], 4), not bool(r.get("reasons") or r.get("changed_files")),
                             r["process"]))
    parts = ['<section class="mr" id="release-impact"><h2>Release impact by process</h2>',
             '<p>These suggestions are advisory. Review the declared inputs, current instance evidence and process runbook '
             'before choosing a deployment action.</p>']
    if receipt := report.get("deployment_receipt"):
        parts.append(f'<p class="mr-note">Instance receipt · <time>{_h(receipt["captured_at"])}</time> · '
                     f'SHA-256 {_digest(receipt["sha256"])}</p>')
    if not rows:
        parts.append('<p>Neither reviewed revision declares a process. Process ownership and startup inputs are needed '
                     'to assess a release.</p>')
    else:
        counts = Counter(r["status"] for r in rows)
        parts.append('<p class="mr-reading">' + ' · '.join(f'{_h(STATUS.get(status, _label(status)))} ({count})'
                                                           for status,count in counts.items()) + '</p>')
        known = {r["process"] for r in rows}
        for i, process in enumerate(rows):
            parts.append(_process_card(process, i==0 and process["status"]!="no-known-change", known))
    parts.append('</section>')
    return "".join(parts)
