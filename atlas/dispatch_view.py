"""A source-site index over independently identified replay observations in an offline bundle."""
from html import escape

from .source_browser import citation


def index(capture_pages):
    groups = {}
    for page, trace in capture_pages:
        for i, row in enumerate(trace.get("dispatch", {}).get("observations", [])):
            caller, gap = row["caller"], row["gap"]
            group = (caller["path"], caller["line"], caller["column"], gap["id"] if gap else "")
            if group not in groups:
                groups[group] = dict(caller=caller, gap=gap, declared_rule=row["declared_rule"], markers=[])
            groups[group]["markers"].append(dict(
                **{k: row[k] for k in ("run_id", "scenario", "process", "enter_seq", "selection", "implementation",
                                       "status", "q_type", "artifact")},
                href=f"{page}#dispatch-{i}"))
    return dict(sites=[groups[key] for key in sorted(groups)])


def render(data):
    e = lambda value: escape(str(value), quote=True)
    html = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
            '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">',
            '<title>Dynamic applications by source site · Q System Atlas</title>',
            '<style>body{max-width:950px;margin:2rem auto;padding:0 1rem;font:16px/1.6 system-ui;color:#18352e;background:#fffefa}'
            'a{color:#116651}section{border-top:1px solid #baccc0}li{margin:.4rem 0}code{overflow-wrap:anywhere}</style>',
            '<main><h1>Dynamic applications by source site</h1><p>Each link opens an individual recorded event. '
            'A caller can select different functions or index a value on another invocation.</p>']
    for site in data["sites"]:
        c, gap = site["caller"], site["gap"]
        label = f'{c["path"]}:{c["line"]}:{c["column"]}'
        loc = citation("head", c["path"], c["line"], label) if c["source_match"] else e(label)
        html.append(f'<section><h2>{e(gap["name"] if gap else "Unmatched caller declaration")}</h2>'
                    f'<p>{loc} · {e(site["declared_rule"])}</p><ul>')
        for row in site["markers"]:
            if row["selection"] == "function":
                outcome = "harness-declared call to " + row["implementation"]["name"]
            elif row["selection"] == "index":
                outcome = f'indexing with q type {row["q_type"]}'
            else:
                outcome = row["status"]
            html.append(f'<li><a href="{e(row["href"])}">{e(row["run_id"])} · {e(row["process"])} '
                        f'#{row["enter_seq"]}</a> · {e(outcome)}</li>')
        html.append('</ul></section>')
    return "".join(html) + "</main></html>\n"
