"""Small additions to the existing offline trace page for measured timer windows."""

from html import escape

from .source_browser import citation


def _setting(w):
    if w["requested_ms"] is None:
        return "Unobserved setting"
    return "0 ms (disabled)" if w["requested_ms"] == 0 else f"{w['requested_ms']} ms"


def _ms(ns):
    return f"{ns / 1_000_000:,.4f}".rstrip("0").rstrip(".") + " ms"


def _summary(d):
    if not d["count"]:
        return "0 readings"
    return (
        f"{_ms(d['median_ns'])} median · {_ms(d['minimum_ns'])}–{_ms(d['maximum_ns'])} "
        f"({d['count']} readings)"
    )


def _source(site, fallback, sources, label):
    if site:
        path, line, column, status = site["path"], site["line"], site["column"], site["status"]
    elif fallback:
        path, line = sources[fallback["source"]]["path"], fallback["line"]
        column, status = fallback.get("column"), "reported source citation"
    else:
        return ""
    name = f"{path}:{line}" + (f":{column}" if column is not None else "")
    loc = citation("head", path, line, name, column=column) if site and site["matched"] else escape(name)
    return f"<small>{escape(label)} · {loc} · {escape(status)}</small>"


def render_timer(model, sources, anchors):
    out = [
        '<section id="timer-delivery"><h3>Timer delivery</h3><p>Compare the requested interval with '
        "entry-to-entry gaps and the time inside the recorded callback. Each row covers one process and setting.</p>",
        '<div class="at-scroll"><table><thead><tr><th>Process and setting</th><th>Observed entries</th>'
        "<th>Delivery gaps</th><th>Callback elapsed time</th></tr></thead><tbody>",
    ]
    for i, w in enumerate(model["windows"]):
        p = w["process"]
        setting = _source(w.get("source_setting"), w["declaration"], sources, "Setting")
        elapsed = (
            f"<small>Observed window · {_ms(w['elapsed_ns'])}</small>" if w["elapsed_ns"] is not None else ""
        )
        detail = "".join(f"<small>{escape(note)}</small>" for note in w["limitations"])
        slow = w.get("longer_than_interval")
        comparison = (
            f"<small>{slow['count']} of {slow['measured']} measured callbacks exceeded the requested interval.</small>"
            if slow and slow["measured"]
            else ""
        )
        if w["clock"]:
            elapsed += f"<small>Clock · {escape(w['clock'])}</small>"
        names = set()
        handlers = []
        for e in w["entries"]:
            body = _source(e.get("source_body"), e["implementation"], sources, "Callback body")
            registration = _source(e.get("source_registration"), e["registration"], sources, "Registration")
            identity = (e["handler"], body, registration)
            if identity not in names:
                names.add(identity)
                handlers.append(
                    f'<small><a href="#{anchors[p, e["seq"]]}">{escape(e["handler"])}, '
                    f"entry #{e['seq']}</a></small>{body}{registration}"
                )
        out.append(
            f'<tr id="at-timer-window-{i}"><td>{escape(p)} · {_setting(w)}{setting}{elapsed}{detail}</td>'
            f"<td>{w['deliveries_seen']}{''.join(handlers)}</td>"
            f"<td>{_summary(w['adjacent_gaps'])}</td><td>{_summary(w['handler_durations'])}{comparison}</td></tr>"
        )
    out.append("</tbody></table></div><p>" + escape(model["coverage"]) + "</p></section>")
    return "".join(out)


def timer_text(model):
    lines = ["Timer delivery"]
    for w in model["windows"]:
        text = (
            f"{w['process']} · {_setting(w)} · {w['deliveries_seen']} entries · entry gaps "
            f"{_summary(w['adjacent_gaps'])} · callback time {_summary(w['handler_durations'])}"
        )
        if w["elapsed_ns"] is not None:
            text += f" · observed window {_ms(w['elapsed_ns'])}"
        slow = w.get("longer_than_interval")
        if slow and slow["measured"]:
            text += f" · {slow['count']}/{slow['measured']} callbacks exceeded the requested interval"
        lines.append(text)
        sites = [("Setting", w.get("source_setting"))]
        for e in w["entries"]:
            sites.extend(
                (("Registration", e.get("source_registration")), ("Callback body", e.get("source_body")))
            )
        notes = dict.fromkeys(
            f"  {kind} · {site['path']}:{site['line']} · {site['status']}" for kind, site in sites if site
        )
        lines.extend(notes)
        lines.extend("  " + reason for reason in w["limitations"])
    return [*lines, model["coverage"]]
