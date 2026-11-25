"""Bounded, interactive SVGs for offline query and message evidence."""
from collections import defaultdict, deque
from html import escape
from textwrap import wrap
from typing import NamedTuple

from .lineage_walk import endpoint_name, endpoints
from .source_browser import available_link


def h(value):
    from .render import safe_text
    return escape(safe_text(value), quote=True)


def short(value, limit):
    return value if len(value) <= limit else value[:limit - 1] + "…"


STYLE = """
.at-fig{margin:1rem 0 1.5rem}.at-fig figcaption{margin:.35rem 0 .75rem;color:#344e53}
.at-fig .at-svg-scroll{overflow:auto;border:1px solid #c6d3d4;border-radius:8px;background:#f8fbfa}
.at-fig svg{vertical-align:top;width:100%;height:auto;font:13px system-ui,sans-serif;fill:#17393c}
.at-fig svg .meta{font-size:11px;fill:#395c60}.at-fig svg .label{font-weight:650}
.at-fig svg a:hover rect,.at-fig svg a:focus rect{stroke:#a94c16;stroke-width:3}
.at-fig svg a:focus text,.at-fig svg a:hover text{text-decoration:underline}
"""


class FieldEdge(NamedTuple):
    source: str
    destination: str
    role: str
    url: str
    multiple_producers: bool
    citation: str


def lineage_diagrams(data):
    """Group column edges inside individual operations, preserving scope and walk boundaries."""
    operations = data["operations"]
    trace = data.get("trace")
    hops_by_scope = defaultdict(lambda: defaultdict(dict))
    if trace is not None:
        for hop in trace["hops"][:512]:
            key = (hop["path"], hop["function"], hop["line"], hop["column"])
            scope = (hop["scope_kind"], hop["scope"])
            hops_by_scope[key][scope][hop["input"], hop["output"], hop["role"]] = hop
    diagrams = []
    for index, op in enumerate(operations[:80]):
        key = (op["path"], op["function"], op["line"], op["column"])
        if trace is None:
            processes = op["processes"]
            scope = ", ".join(processes[:3]) or op["path"]
            if len(processes) > 3:
                scope += f" and {len(processes)-3} more"
            choices = [(scope, None)]
        else:
            choices = [(name, selected) for (_, name), selected in hops_by_scope.get(key, {}).items()]
        for scope, selected in choices:
            if len(diagrams) == 4:
                break
            edges, extra = _column_edges(op, index, selected)
            if edges:
                diagrams.append(_lineage_panel(index, len(diagrams), op, scope, edges, extra))
        if len(diagrams) == 4:
            break
    if not diagrams:
        return ""
    limits = []
    if len(operations) > 80:
        limits.append("The preview considers the first 80 matching operations.")
    if trace is not None and len(trace["hops"]) > 512:
        limits.append("The preview considers the first 512 walk steps.")
    diagram_count = "diagram" if len(diagrams) == 1 else "diagrams"
    operation_count = "operation" if len(operations) == 1 else "operations"
    return ('<section><h2>Column dependencies</h2><p>Arrows lead from source candidates to their uses. '
            'Each diagram covers one q statement. Select a field to inspect its evidence.</p>'
            + "".join(diagrams)
            + f'<p>{len(diagrams)} {diagram_count} · {len(operations)} matching {operation_count}. '
            + " ".join(limits) + '</p></section>')


def _column_edges(op, index, selected):
    # Preserve the exact expression that emitted each source edge. Fields inferred
    # from a declared join shape can be cited only at the operation itself.
    cols = op["columns"]
    chunks = [(dict(op, columns=[]), op, None)]
    chunks.extend((dict(op, columns=[col], declared_join_fields={}), col, pos)
                  for pos, col in enumerate(cols[:128]))
    shown = []
    for subset, position, col_number in chunks:
        links = endpoints(subset)
        if (selected is None and col_number is not None and op["effect"] == "named-write"
                and op["destination"].get("resolution") == "invocation-namespace"):
            # The existing walk deliberately stops at symbols resolved in the
            # current namespace. Draw local statement evidence only when the
            # same relative q table operand is the input and write target.
            dest = op["destination"]
            if len(op["inputs"]) == 1 and op["inputs"][0] == dest:
                local = dict(dest, resolution="within-statement")
                links = endpoints(dict(subset, inputs=[local], destination=local))
        for source, dest, role in links:
            if source[2] is None:
                continue
            a, b = endpoint_name(source), endpoint_name(dest)
            key = (a, b, role)
            if selected is not None and key not in selected:
                continue
            if len(shown) == 10:
                return shown, True
            anchor = f"#lineage-op-{index}" + (f"-col-{col_number}" if col_number is not None else "")
            url = available_link("head", op["path"], position["line"], position["column"])
            link = url or anchor
            ambiguous = bool(selected is not None and selected[key]["multiple_producers"])
            shown.append(FieldEdge(a, b, role, link, ambiguous, f'{op["path"]}:{position["line"]}:{position["column"]}'))
    return shown, len(cols) > 128


def _lineage_panel(index, diagram, op, scope, edges, extra):
    # One input can supply several outputs. Keep evidence links on each
    # relationship, since even identically named inputs may have separate citations.
    title = f'{op["function"]} · {op["operation"]}'
    if op["destination"].get("resolution") == "invocation-namespace":
        scope += " · table symbol resolved in the active q namespace at invocation"
    name = "at-lineage-"+str(diagram)
    outputs = list(dict.fromkeys((edge.destination, edge.role) for edge in edges))
    w = 820
    height = 42 + 67*len(edges)

    def center(i, n):
        return round(40 + (height-50)*(i+.5)/n)

    def field_label(value, x, y, clip):
        labels = wrap(value, width=38, max_lines=2, placeholder="…") or [value]
        start = y - 7 if len(labels) == 2 else y
        return "".join(f'<text x="{x}" y="{start+14*i}" class="label" clip-path="url(#{name}-{clip})">{h(label)}</text>'
                       for i, label in enumerate(labels))

    lines = [f'<figure class="at-fig"><figcaption><strong>{h(title)}</strong> · {h(scope)} · '
             f'<a href="#lineage-op-{index}">{h(op["path"])}:{op["line"]}:{op["column"]}</a></figcaption>',
             f'<div class="at-svg-scroll"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {height}" '
             f'style="min-width:540px" role="group" aria-labelledby="{name}-title {name}-desc">'
             f'<title id="{name}-title">{h(title)} column dependencies</title><desc id="{name}-desc">'
             'Field candidates on the left connect to outputs or row conditions on the right. '
             'The statement table lists the expressions and evidence.</desc>',
             f'<defs><clipPath id="{name}-left"><rect x="18" y="0" width="288" height="{height}"/></clipPath>'
             f'<clipPath id="{name}-right"><rect x="516" y="0" width="282" height="{height}"/></clipPath></defs>',
             '<text x="18" y="22" class="label">Source field candidates</text><text x="515" y="22" class="label">Output or row dependency</text>']
    for i, (a, b, role, url, _, cite) in enumerate(edges):
        y = center(i, len(edges))
        end = center(outputs.index((b, role)), len(outputs))
        dash=' stroke-dasharray="5 3"' if role.startswith(("filter","join-key")) else ''
        line_color = "#346a78" if not dash else "#865021"
        lines.append(f'<a href="{escape(url, quote=True)}" aria-label="{h(a)} to {h(b)}, {h(role)}, {h(cite)}">'
                     f'<title>{h(a)} → {h(b)} · {h(role)} · {h(cite)}</title>'
                     f'<path d="M316 {y} C390 {y} 418 {end} 498 {end}" fill="none" stroke="{line_color}" stroke-width="2"{dash}/>'
                     f'<path d="M492 {end-4} l8 4 -8 4" fill="{line_color}"/>'
                     f'<rect x="12" y="{y-22}" width="304" height="44" rx="5" fill="#e4f1f2" stroke="#799da4"/>'
                     + field_label(a, 23, y+5, "left") + '</a>')
    for j,(b,role) in enumerate(outputs):
        y = center(j, len(outputs))
        related = [edge for edge in edges if (edge.destination, edge.role) == (b, role)]
        ambiguous = any(edge.multiple_producers for edge in related)
        suffix=" · multiple producers" if ambiguous else ""
        url = related[0].url
        lines.append(f'<a href="{escape(url, quote=True)}" aria-label="{h(b)} · {h(role+suffix)}"><title>{h(b)} · {h(role+suffix)}</title>'
                     f'<rect x="506" y="{y-27}" width="301" height="54" rx="5" fill="#f1eddb" stroke="#a99c6a"/>'
                     + field_label(b, 517, y-6, "right") +
                     f'<text x="517" y="{y+17}" class="meta" clip-path="url(#{name}-right)">{h(short(role+suffix,46))}</text></a>')
    lines.append('</svg></div>')
    if extra:
        lines.append('<p>Showing a bounded selection of field relationships. Open the statement for the full evidence.</p>')
    lines.append('</figure>')
    return "".join(lines)


def sequence_diagram(data, anchors):
    """Lay out visible IPC endpoints by causal rank from local order and validated pairs."""
    pids = []
    for delivery in data["deliveries"]:
        for p in (delivery["sender"], delivery["recipient"]):
            if p not in pids and len(pids) < 4:
                pids.append(p)
        if len(pids) == 4:
            break
    endpoints_by_pid = defaultdict(list)
    ipc_count = 0
    for e in data["events"]:
        if e["kind"] in {"send","receive"}:
            ipc_count += 1
            p = e["process"]
            if p not in pids and len(pids) < 4:
                pids.append(p)
            if p in pids and len(endpoints_by_pid[p]) < 6:
                endpoints_by_pid[p].append(e)
    if not ipc_count:
        return ""
    events = {(p,e["seq"]):e for p in pids for e in endpoints_by_pid[p]}
    pairs = []
    peers = {}
    follows = defaultdict(list)
    incoming = {key: 0 for key in events}

    def connect(a, b):
        follows[a].append(b)
        incoming[b] += 1

    for p in pids:
        steps = endpoints_by_pid[p]
        for a, b in zip(steps, steps[1:]):
            connect((p, a["seq"]), (p, b["seq"]))
    for d in data["deliveries"]:
        a = (d["sender"], d["send_seq"])
        b = (d["recipient"], d["receive_seq"])
        if a in events:
            peers[a] = b
        if b in events:
            peers[b] = a
        if a in events and b in events:
            connect(a, b)
            pairs.append((a, b, d))
    queue = deque(k for k, v in incoming.items() if not v)
    rank = {k: 0 for k in events}
    while queue:
        k = queue.popleft()
        for child in follows[k]:
            rank[child] = max(rank[child], rank[k] + 1)
            incoming[child] -= 1
            if not incoming[child]:
                queue.append(child)
    if any(incoming.values()):
        return ""
    return _sequence_svg(data, anchors, pids, events, ipc_count, rank, peers, pairs)


def _sequence_svg(data, anchors, pids, events, ipc_count, rank, peers, pairs):
    lane = 214
    width = len(pids) * lane

    def y(key):
        return 94 + rank[key] * 53

    def x(key):
        return 23 + lane * pids.index(key[0])

    height = max(y(e) for e in events) + 36
    labels={p["id"]:p["label"] for p in data["processes"]}
    out=['<figure class="at-fig"><h3>IPC sequence</h3><figcaption>Each lane is a process instance. '
         'Arrows join explicitly correlated sends and receipts. Sequence numbers belong to each process. '
         'Vertical spacing carries no timing information. Select an endpoint to inspect its event.</figcaption>'
         f'<div class="at-svg-scroll" style="max-width:{round(width*1.45)}px">',
         f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
         f'style="min-width:{min(width,680)}px" role="group" aria-labelledby="at-ipc-title at-ipc-desc">'
         '<title id="at-ipc-title">IPC send and receive sequence</title><desc id="at-ipc-desc">'
         'Local sequence and matched message identity determine arrow direction. '
         'Unpaired endpoints have a hollow marker and their full descriptions are in the process lanes.</desc>']
    for i,p in enumerate(pids):
        left = lane * i
        axis = left + 23
        out.append(f'<defs><clipPath id="at-ipc-lane-{i}"><rect x="{left+7}" y="0" '
                   f'width="{lane-16}" height="{height}"/></clipPath></defs>'
                   f'<rect x="{left+4}" y="4" width="{lane-8}" height="49" fill="#e1eeee" rx="5"/>'
                   f'<g clip-path="url(#at-ipc-lane-{i})"><title>{h(labels[p])} · {h(p)}</title><text x="{left+13}" y="23" class="label">{h(short(labels[p],24))}</text>'
                   f'<text x="{left+13}" y="41" class="meta">{h(short(p,27))}</text></g>'
                   f'<path d="M{axis} 53 V{height-13}" fill="none" stroke="#9cb1b2" stroke-dasharray="4 4"/>')
    for a,b,d in pairs:
        xa,ya,xb,yb=x(a),y(a),x(b),y(b)
        # Bend between rows so horizontal lines clear the event labels.
        bend=yb-20
        if xa==xb:
            path=f'M{xa} {ya+5} h-14 V{bend} H{xb} V{yb-6}'
        else:
            path=f'M{xa} {ya+5} V{bend} H{xb} V{yb-6}'
        out.append(f'<a href="#{anchors[b]}" aria-label="Receipt {h(b[0])} #{b[1]}, {h(d["topic"])}, message {h(d["correlation"])}"><title>'
                   f'{h(d["topic"])} · message {h(d["correlation"])} · {h(a[0])} #{a[1]} → {h(b[0])} #{b[1]}</title>'
                   f'<path d="{path}" fill="none" stroke="#1c7371" stroke-width="2"/>'
                   f'<path d="M{xb-4} {yb-12} l4 7 4 -7" fill="#1c7371"/></a>')
    for key,e in events.items():
        px, py = x(key), y(key)
        peer = peers.get(key)
        status="matched" if peer in events else "peer outside preview" if peer else "unpaired"
        label=f'#{key[1]} {e["kind"]}'
        clip = f"url(#at-ipc-lane-{pids.index(key[0])})"
        full_token = e.get("correlation") or "no message ID"
        token = short(full_token, max(7, 30-len(status)))
        connection = " · connection " + e["connection"] if e.get("connection") else ""
        out.append(f'<a href="#{anchors[key]}" aria-label="{h(key[0])} {h(label)}, {h(e["topic"])}, {h(full_token+connection)}, {status}">'
                   f'<title>{h(key[0])} {h(label)} · {h(e["topic"])} · {h(full_token+connection)} · {status}</title>'
                   f'<circle cx="{px}" cy="{py}" r="5" fill="{"#1c7371" if peer else "white"}" stroke="#215b61" stroke-width="2"/>'
                   f'<text x="{px+12}" y="{py+3}" class="label" clip-path="{clip}">{h(label)} · {h(short(e["topic"],13))}</text>'
                   f'<text x="{px+12}" y="{py+17}" class="meta" clip-path="{clip}">{h(token)} · {status}</text></a>')
    delivery_noun = "delivery" if len(data["deliveries"]) == 1 else "deliveries"
    limit = " The preview shows up to six endpoints in each of four lanes." if len(events) < ipc_count else ""
    out.append(f'</svg></div><p>{len(events)} of {ipc_count} IPC endpoints shown · {len(pairs)} of {len(data["deliveries"])} '
               f'paired {delivery_noun} drawn.{limit}</p></figure>')
    return "".join(out)
