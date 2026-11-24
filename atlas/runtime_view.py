"""Standalone, local execution lanes and profiling readouts."""
from html import escape

from .evidence_svg import STYLE as DIAGRAM_STYLE, sequence_diagram
from .source_browser import citation
from .write_messages import event_links, text_summary


RUNTIME_STYLE = DIAGRAM_STYLE + """
.at-runtime{color:#18352e;overflow-wrap:anywhere}.at-runtime h2,.at-runtime h3,.at-runtime p{margin:.75rem 0}
.at-runtime .at-meta,.at-runtime small{color:#53655e}.at-runtime .at-lanes{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,270px),1fr));gap:1rem;align-items:start}
.at-runtime .at-lane{border:1px solid #baccc0;background:#f8faf6;padding:0 1rem .7rem;border-radius:6px}
.at-runtime .at-lane ol{padding:0;list-style:none}.at-runtime .at-lane li{border-left:3px solid #729b84;margin:.5rem 0;padding:.35rem .6rem;background:white}
.at-runtime .at-lane li:target{outline:2px solid #a86224}.at-runtime a{color:#116651}.at-runtime small{display:block}
.at-runtime .at-scroll{overflow:auto}.at-runtime table{border-collapse:collapse;width:100%}.at-runtime td,.at-runtime th{padding:.4rem .5rem;text-align:left;border-bottom:1px solid #c9d6cc}
"""


def h(value):
    return escape(str(value), quote=True)


def _anchors(data):
    return {(e["process"], e["seq"]): f"at-event-{i}" for i, e in enumerate(data["events"])}


def _source_label(source, line):
    if source["scope"] == "revision" and source.get("verified"):
        return citation("head", source["path"], line)
    return h(f'{source["path"]}:{line}')


def _span_name(span):
    if "dispatch_site" in span:
        return "Dynamic application · " + span["topic"]
    return span["function"]


def _span_details(span):
    detail = span["outcome"] or "endpoints unresolved"
    if span["duration_ns"] is not None:
        detail += f' · {span["duration_ns"]:,} ns inclusive ({span["clock"]})'
    return detail


def _spans_html(spans, anchors, sources):
    ids = {(s["process"], s["id"]): f"at-span-{i}" for i, s in enumerate(spans)}
    depths = {}
    title = "Recorded application spans" if any("dispatch_site" in s for s in spans) else "Recorded call spans"
    out = [f'<h3>{title}</h3><p>Open an endpoint to inspect its source. '
           'A parent link requires an explicitly recorded token and enclosing local sequence positions.</p><ol>']
    for s in spans:
        pid = s["process"]
        depth = 1 + depths[pid, s["parent"]] if s["parent"] is not None else 0
        depths[pid, s["id"]] = depth
        out.append(f'<li id="{ids[pid, s["id"]]}" style="margin-left:{min(depth, 4)}em">'
                   f'<strong>{h(_span_name(s))}</strong> · {h(pid)} #{s["id"]}'
                   f' · {h(_span_details(s))}<small>Probe location · {_source_label(sources[s["source"]], s["line"])}</small>')
        if impl := s.get("implementation"):
            out.append(f'<small>Harness-declared implementation · {_source_label(sources[impl["source"]], impl["line"])}</small>')
        for title, seq in (("Entry", s["enter_seq"]), ("Exit", s["end_seq"])):
            if seq is not None:
                out.append(f' <a href="#{anchors[pid, seq]}">{title} #{seq}</a>')
        if s["parent"] is not None:
            out.append(f' · <a href="#{ids[pid, s["parent"]]}">Parent #{s["parent"]}</a>')
        for n in s["messages"]:
            out.append(f' · <a href="#{anchors[pid, n]}">Message #{n}</a>')
        out.append('</li>')
    return "".join(out) + '</ol>'


def _dispatch_html(report, event_links):
    out = ['<h3 id="dispatch">Dynamic applications in this replay</h3>',
           '<p>The harness reports the operand type and the source it associated with this event. '
           'Each result applies to this process and replay. The caller remains a source-analysis gap.</p>']
    if artifact := report.get("artifact"):
        out.append(f'<p>Capture SHA-256 <code>{h(artifact["sha256"])}</code></p>')

    def loc(ref):
        name = f'{ref["path"]}:{ref["line"]}' + (f':{ref["column"]}' if "column" in ref else "")
        return citation("head", ref["path"], ref["line"], name) if ref["source_match"] else h(name)

    for i, row in enumerate(report["observations"]):
        gap = row["gap"]
        event = event_links[row["process"], row["enter_seq"]]
        result = f' · result type {row["result_q_type"]}' if row["result_q_type"] is not None else ""
        out.append(f'<article id="dispatch-{i}"><strong>{h(gap["name"] if gap else row["declared_rule"])}</strong> · {loc(row["caller"])}'
                   f' · <a href="#{event}">{h(row["process"])} #{row["enter_seq"]}</a>'
                   f'<p>{h(row["status"])} · q operand type {row["q_type"]}{result} · {h(row["outcome"] or "no paired exit")}</p>')
        if row["selection"] == "index":
            out.append('<p>The harness recorded indexing at this source gap.</p>')
        elif row["implementation"]:
            impl = row["implementation"]
            out.append(f'<p>Harness-declared implementation · {h(impl.get("name", "unnamed"))} · {loc(impl)}</p>')
        if gap:
            out.append(f'<small>Source gap {h(gap["kind"])} · <code>{h(gap["id"])}</code></small>')
        out.append(f'<small>Probe {loc(row["probe"])}</small></article>')
    if not report["observations"]:
        out.append("<p>This capture has no declared dispatch entries.</p>")
    return "".join(out)


def _activity_sections(data):
    sources = {s["id"]: s["path"] for s in data["sources"]}
    subscriptions = []
    for group in data.get("subscriptions", []):
        pid = group["publisher"]
        name = f'{pid} → {group["subscriber"] or "unknown peer"} · {group["topic"]}'
        for row in group["intervals"]:
            refs = [(pid, n) for n in row["subscribes"] + ([row["unsubscribe"]] if row["unsubscribe"] is not None else [])]
            subscriptions.append((f'{name} · {row["status"]} · {len(row["sends"])} sends and {len(row["filters"])} '
                                  'filters between or following recorded subscribe markers', refs))
        for event in group["outside_markers"]:
            subscriptions.append((f'{name} · {event["kind"]} outside a recorded subscription interval', [(pid,event["seq"])]))
        subscriptions.extend((f'{name} · {note}', []) for note in group["limitations"])
    if subscriptions:
        yield "Subscription markers", subscriptions

    comparison = data.get("write_comparison")
    writes = []
    for observation in (comparison["markers"] if comparison else data.get("write_observations", [])):
        obs = observation
        marker = obs["marker"]
        summary = f'{obs["kind"]} marker · {sources[marker["source"]]}:{marker["line"]}'
        if obs["phase"]:
            summary += " · producer-declared " + obs["phase"]
        if stmt := obs["statement"]:
            summary += f' · declared q statement {sources[stmt["source"]]}:{stmt["line"]}:{stmt["column"]}'
        if comparison:
            summary += " · " + obs["status"]
        writes.append((summary, [(obs["process"], obs["seq"])]))
    if writes:
        yield "Write observations", writes
    if comparison:
        sites = []
        for site in comparison["sites"]:
            summary = (f'{site["path"]}:{site["line"]}:{site["column"]} · {site["function"]} · '
                       f'{site["operation"]} · {site["effect"]} · {len(site["markers"])} matching declared markers')
            sites.append((summary, [(m["process"], m["seq"]) for m in site["markers"]]))
        if not sites:
            sites.append(("No supported q write statement in the digest-matched capture sources.", []))
        sites.extend((f'{d["path"]}:{d["line"]} · {d["message"]}', []) for d in comparison["diagnostics"])
        yield "Write statements in cited revision sources", sites


def _message_paths(data):
    return data.get("write_comparison", {}).get("message_paths", {}).get("paths", [])


def _message_paths_html(data, anchors):
    paths = _message_paths(data)
    if not paths:
        return ""
    sites = data["write_comparison"]["sites"]
    out = ['<h3 id="message-paths">Publisher and subscriber outcomes</h3>',
           '<p>Follow a propagated message ID between two process instances in its reported connection generation. '
           'A linked write also requires a later subscriber postmark naming a matching q statement in this revision. '
           'A rejection requires an explicit subscriber marker. Each group describes this replay only.</p><ol>']
    for path in paths:
        out.append(f'<li>{h(text_summary(path))}')
        for kind, pid, seq in event_links(path):
            out.append(f' · <a href="#{anchors[pid, seq]}">{h(kind)} {h(pid)} #{seq}</a>')
        for index in sorted({w["site"] for w in path["writes"] if w["site"] is not None}):
            site = sites[index]
            label = f'{site["path"]}:{site["line"]}:{site["column"]}'
            out.append(' · declared q statement ' + citation("head", site["path"], site["line"], label, column=site["column"]))
        out.append('</li>')
    return "".join(out) + '</ol>'


def render_runtime(data):
    anchors = _anchors(data)
    sources = {s["id"]: s for s in data["sources"]}
    labels = {p["id"]: p["label"] for p in data["processes"]}
    links = {}
    for edge in data["deliveries"]:
        sender = (edge["sender"], edge["send_seq"])
        receiver = (edge["recipient"], edge["receive_seq"])
        links[sender], links[receiver] = receiver, sender

    outcomes = {}
    for path in _message_paths(data):
        for item in [*path["writes"], *path["rejections"]]:
            outcomes[item["process"], item["seq"]] = (path["delivery"], item)
    events_by_process = {p: [] for p in labels}
    for event in data["events"]:
        events_by_process[event["process"]].append(event)
    out = ['<section class="at-runtime" id="runtime"><h2>Runtime replay</h2>',
           f'<p><strong>{h(data["scenario"])}</strong></p>',
           f'<p class="at-meta">{h(data["runtime"])} · {h(data["producer"])} · run <code>{h(data["run_id"])}</code></p>',
           sequence_diagram(data, anchors),
           '<h3>Process lanes</h3><p>Read each lane from top to bottom. Linked endpoints share a '
           'propagated message ID and explicit sender and recipient. Vertical position across lanes has no timing meaning.</p>',
           '<div class="at-lanes">']
    if data.get("timer_delivery"):
        out.insert(3, '<p><a href="#timer-delivery">Inspect timer delivery</a></p>')
    if outcomes:
        out.insert(3, '<p><a href="#message-paths">Inspect publisher and subscriber outcomes</a></p>')
    if data.get("dispatch", {}).get("observations"):
        out.insert(3, '<p><a href="#dispatch">Inspect dynamic applications in this replay</a></p>')
    for stream in data["processes"]:
        pid = stream["id"]
        out.append(f'<section class="at-lane"><h4>{h(stream["label"])}</h4><small>Process instance {h(pid)}</small><ol>')
        for e in events_by_process[pid]:
            key = (pid, e["seq"])
            src = sources[e["source"]]
            out.append(f'<li id="{anchors[key]}"><strong>#{e["seq"]} {h(e.get("boundary", e["kind"]))}</strong> · '
                       f'<code>{h(e["topic"])}</code>')
            if "span" in e:
                out.append(f' · {h(e["span"]["phase"])} span #{e["span"]["id"]}')
            if "rows" in e:
                out.append(f' · {e["rows"]} row(s)')
            if e.get("connection"):
                out.append(f'<small>Connection {h(e["connection"])}</small>')
            if e["correlation"]:
                out.append(f'<small>Message ID {h(e["correlation"])}</small>')
            if key in links:
                p, seq = links[key]
                out.append(f'<a href="#{anchors[(p,seq)]}">{"Received by" if e["kind"] == "send" else "Sent by"} '
                           f'{h(labels[p])} · #{seq}</a>')
            elif e["peer"]:
                out.append(f'<small>Recorded peer · {h(e["peer"])}</small>')
            if key in outcomes:
                pair, item = outcomes[key]
                out.append(f'<small>{h(item["status"])}')
                if item["delivery_match"]:
                    for role, actor, position in (("Publisher", "sender", "send_seq"), ("Subscriber receipt", "recipient", "receive_seq")):
                        pid_ref, seq_ref = pair[actor], pair[position]
                        out.append(f' · <a href="#{anchors[pid_ref, seq_ref]}">{role} {h(pid_ref)} #{seq_ref}</a>')
                out.append('</small>')
            out.append(f'<small>{h(src["scope"].title())} source · <code>{_source_label(src, e["line"])}</code></small></li>')
        out.append('</ol></section>')
    out.append('</div>')
    if data.get("timer_delivery"):
        from .timer_delivery_view import render_timer
        out.append(render_timer(data["timer_delivery"], sources, anchors))
    out.append(_message_paths_html(data, anchors))
    if data.get("spans"):
        out.append(_spans_html(data["spans"], anchors, sources))
    if "dispatch" in data:
        out.append(_dispatch_html(data["dispatch"], anchors))
    for title, items in _activity_sections(data):
        out.append(f'<h3>{h(title)}</h3><ul>')
        for description, refs in items:
            links = "".join(f' · <a href="#{anchors[pid, n]}">{h(pid)} #{n}</a>' for pid,n in refs)
            out.append(f'<li>{h(description)}{links}</li>')
        out.append('</ul>')
    out.append('<h3>Profiles</h3>')
    if data["profiles"]:
        out.append('<div class="at-scroll"><table><thead><tr><th>Function and location</th><th>Instance</th>'
                   '<th>Method</th><th>Count</th><th>Total elapsed</th></tr></thead><tbody>')
        for p in data["profiles"]:
            src = sources[p["source"]]
            elapsed = f'{p["duration_ns"]:,} ns · {h(p["clock"])}' if "duration_ns" in p else "—"
            count = str(p["count"])
            if p["method"] == "stack-samples":
                count += f' of {p["samples_taken"]} snapshots ({p["interval_ns"]:,} ns interval)'
            out.append(f'<tr><td><code>{h(p["function"])}</code><small>{_source_label(src, p["line"])}</small></td>'
                       f'<td>{h(p["process"])}</td><td>{h(p["method"])}</td><td>{count}</td><td>{elapsed}</td></tr>')
        out.append('</tbody></table></div><p class="at-meta">Timed calls measure the instrumented interval. Stack sample '
                   'counts measure frame appearances. Use the same workload, method and clock for comparisons.</p>')
    else:
        out.append('<p>This capture contains no profiling measurements.</p>')
    out.append('<h3>Capture coverage</h3>')
    for stream in data["processes"]:
        out.append(f'<p>{h(stream["label"])} · {len(events_by_process[stream["id"]])} recorded events, '
                   f'{stream["missing"]} missing, {stream["dropped"]} producer-reported drops.</p>')
        if "segments" in stream:
            out.append(f'<details><summary>Recording segments for {h(stream["id"])}</summary><ol>')
            for part in stream["segments"]:
                state = "finished" if part["complete"] else "checkpoint"
                extent = (f'attempts {part["first_seq"]}–{part["last_seq"]}' if part["first_seq"] <= part["last_seq"]
                          else f'no attempts after #{part["last_seq"]}')
                item = (f'{extent} · {part["recorded"]} recorded, {part["missing"]} missing, '
                        f'{part["dropped"]} producer-reported drops · {state}')
                out.append(f'<li>{h(item)}<br><small>{part["artifact"]["bytes"]} bytes · SHA-256 '
                           f'<code>{h(part["artifact"]["sha256"])}</code></small></li>')
            out.append('</ol></details>')
    if "probe_manifest" in data:
        manifest = data["probe_manifest"]
        out.append(f'<p>Original probe manifest · {manifest["bytes"]} bytes · SHA-256 <code>{h(manifest["sha256"])}</code></p>')
    if data["limitations"]:
        out.append('<ul>' + "".join(f'<li>{h(g)}</li>' for g in data["limitations"]) + '</ul>')
    out.append('<p class="at-meta">Coverage is limited to the instrumented sites in this run.</p></section>')
    return "".join(out)


def render_runtime_document(data):
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            'content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" '
            'content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;"><title>Atlas · Runtime replay</title>'
            '<style>body{max-width:1100px;margin:auto;padding:32px 4vw;background:#fffefa;'
            'font:16px/1.55 system-ui,sans-serif}h1,h2{font-family:Georgia,serif}'+ RUNTIME_STYLE +
            '</style></head><body><main><h1>Q System Atlas</h1>' + render_runtime(data) + '</main></body></html>\n')


def render_runtime_text(data):
    lines = [data["scenario"], f'{data["revision"]} · {data["runtime"]} · {data["run_id"]}', ""]
    for p in data["processes"]:
        lines.append(f'{p["label"]} ({p["id"]})')
        if "segments" in p:
            label = "finished" if p["complete"] else "checkpointed prefix"
            lines.append(f'  {len(p["segments"])} closed segments · {label} through #{p["last_seq"]} · {p["dropped"]} producer-reported drops')
        for e in data["events"]:
            if e["process"] == p["id"]:
                token = f' · ID {e["correlation"]}' if e["correlation"] else ''
                connection = " · connection " + e["connection"] if e.get("connection") else ""
                lines.append(f'  #{e["seq"]}  {e.get("boundary", e["kind"])}  {e["topic"]}{token}{connection}')
    lines.append(f'\nCorrelated deliveries · {len(data["deliveries"])}')
    for e in data["deliveries"]:
        connection = " · connection " + e["connection"] if e.get("connection") else ""
        lines.append(f'  {e["sender"]} #{e["send_seq"]} → {e["recipient"]} #{e["receive_seq"]} · {e["topic"]} · {e["correlation"]}{connection}')
    if paths := _message_paths(data):
        lines.append("Publisher and subscriber outcomes")
        for path in paths:
            refs = ", ".join(f"{kind} {pid} #{seq}" for kind, pid, seq in event_links(path))
            lines.append(f"  {text_summary(path)} · {refs}")
    sources = {v["id"]: v for v in data["sources"]}
    for s in data.get("spans", []):
        parent = f' · parent #{s["parent"]}' if s["parent"] is not None else ""
        messages = " · message events " + ", ".join(f"#{v}" for v in s["messages"]) if s["messages"] else ""
        lines.append(f'Span · {s["process"]} #{s["id"]} · {_span_name(s)} · {_span_details(s)}{parent}{messages}')
        if impl := s.get("implementation"):
            lines.append(f'  Harness-declared implementation · {sources[impl["source"]]["path"]}:{impl["line"]}')
    for p in data["profiles"]:
        duration = f' · {p["duration_ns"]} ns ({p["clock"]})' if "duration_ns" in p else ""
        sampling = f' / {p["samples_taken"]} snapshots at {p["interval_ns"]} ns' if "samples_taken" in p else ""
        lines.append(f'Profile · {p["function"]} · {p["method"]} · {p["count"]}{sampling}{duration}')
    if "dispatch" in data:
        from .dispatch import describe
        lines.append("Dynamic applications in this replay")
        lines.extend(describe(r) for r in data["dispatch"]["observations"])
    for title, items in _activity_sections(data):
        lines.append(title)
        for description, refs in items:
            lines.append("  " + description + "".join(f" · {pid} #{n}" for pid, n in refs))
    if data.get("timer_delivery"):
        from .timer_delivery_view import timer_text
        lines.extend(timer_text(data["timer_delivery"]))
    lines.extend("Capture gap · " + g for g in data["limitations"])
    lines.append("Coverage is limited to instrumented sites in this run.")
    return "\n".join(lines) + "\n"
