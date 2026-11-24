"""Standalone, local execution lanes and profiling readouts."""
from html import escape


RUNTIME_STYLE = """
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


def render_runtime(data):
    anchors = _anchors(data)
    sources = {s["id"]: s for s in data["sources"]}
    labels = {p["id"]: p["label"] for p in data["processes"]}
    links = {}
    for edge in data["deliveries"]:
        sender = (edge["sender"], edge["send_seq"])
        receiver = (edge["recipient"], edge["receive_seq"])
        links[sender], links[receiver] = receiver, sender

    events_by_process = {p: [] for p in labels}
    for event in data["events"]:
        events_by_process[event["process"]].append(event)
    out = ['<section class="at-runtime" id="runtime"><h2>Runtime replay</h2>',
           f'<p><strong>{h(data["scenario"])}</strong></p>',
           f'<p class="at-meta">{h(data["runtime"])} · {h(data["producer"])} · run <code>{h(data["run_id"])}</code></p>',
           '<h3>Process lanes</h3><p>Read each lane from top to bottom. Linked endpoints share a '
           'propagated message ID and explicit sender and recipient. Vertical position across lanes has no timing meaning.</p>',
           '<div class="at-lanes">']
    for stream in data["processes"]:
        pid = stream["id"]
        out.append(f'<section class="at-lane"><h4>{h(stream["label"])}</h4><small>Process instance {h(pid)}</small><ol>')
        for e in events_by_process[pid]:
            key = (pid, e["seq"])
            src = sources[e["source"]]
            out.append(f'<li id="{anchors[key]}"><strong>#{e["seq"]} {h(e["kind"])}</strong> · '
                       f'<code>{h(e["topic"])}</code>')
            if "rows" in e:
                out.append(f' · {e["rows"]} row(s)')
            if e["correlation"]:
                out.append(f'<small>Message ID {h(e["correlation"])}</small>')
            if key in links:
                p, seq = links[key]
                out.append(f'<a href="#{anchors[(p,seq)]}">{"Received by" if e["kind"] == "send" else "Sent by"} '
                           f'{h(labels[p])} · #{seq}</a>')
            elif e["peer"]:
                out.append(f'<small>Recorded peer · {h(e["peer"])}</small>')
            out.append(f'<small>{h(src["scope"].title())} source · <code>{h(src["path"])}:{e["line"]}</code></small></li>')
        out.append('</ol></section>')
    out.append('</div><h3>Profiles</h3>')
    if data["profiles"]:
        out.append('<div class="at-scroll"><table><thead><tr><th>Function and location</th><th>Instance</th>'
                   '<th>Method</th><th>Count</th><th>Total elapsed</th></tr></thead><tbody>')
        for p in data["profiles"]:
            src = sources[p["source"]]
            elapsed = f'{p["duration_ns"]:,} ns · {h(p["clock"])}' if "duration_ns" in p else "—"
            count = str(p["count"])
            if p["method"] == "stack-samples":
                count += f' of {p["samples_taken"]} snapshots ({p["interval_ns"]:,} ns interval)'
            out.append(f'<tr><td><code>{h(p["function"])}</code><small>{h(src["path"])}:{p["line"]}</small></td>'
                       f'<td>{h(p["process"])}</td><td>{h(p["method"])}</td><td>{count}</td><td>{elapsed}</td></tr>')
        out.append('</tbody></table></div><p class="at-meta">Timed calls measure the instrumented interval. Stack sample '
                   'counts measure frame appearances. Use the same workload, method and clock for comparisons.</p>')
    else:
        out.append('<p>This capture contains no profiling measurements.</p>')
    out.append('<h3>Capture coverage</h3>')
    for stream in data["processes"]:
        out.append(f'<p>{h(stream["label"])} · {len(events_by_process[stream["id"]])} recorded events, '
                   f'{stream["missing"]} missing, {stream["dropped"]} producer-reported drops.</p>')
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
        for e in data["events"]:
            if e["process"] == p["id"]:
                token = f' · ID {e["correlation"]}' if e["correlation"] else ''
                lines.append(f'  #{e["seq"]}  {e["kind"]}  {e["topic"]}{token}')
    lines.append(f'\nCorrelated deliveries · {len(data["deliveries"])}')
    for e in data["deliveries"]:
        lines.append(f'  {e["sender"]} #{e["send_seq"]} → {e["recipient"]} #{e["receive_seq"]} · {e["topic"]} · {e["correlation"]}')
    for p in data["profiles"]:
        duration = f' · {p["duration_ns"]} ns ({p["clock"]})' if "duration_ns" in p else ""
        sampling = f' / {p["samples_taken"]} snapshots at {p["interval_ns"]} ns' if "samples_taken" in p else ""
        lines.append(f'Profile · {p["function"]} · {p["method"]} · {p["count"]}{sampling}{duration}')
    lines.extend("Capture gap · " + g for g in data["limitations"])
    lines.append("Coverage is limited to instrumented sites in this run.")
    return "\n".join(lines) + "\n"
