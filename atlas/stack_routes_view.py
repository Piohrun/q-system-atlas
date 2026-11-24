"""Display run-specific denominators and source citations for sampled caller/callee pairs."""
from collections import defaultdict
from html import escape

from .investigation import LIMIT
from .render import safe_text
from .source_browser import citation
from .stack_routes import SIDES


def title(row):
    return row["caller"]["name"] + " → " + row["callee"]["name"]


def change(row):
    value = row["difference_pp"]
    return "Difference withheld" if value is None else f"{value:+g} percentage points"


def connect(model, investigations):
    links = defaultdict(list)
    for i, row in enumerate(model["routes"], 1):
        endpoints = {(row[k]["path"], row[k]["name"]) for k in ("caller", "callee")}
        for endpoint in endpoints:
            links[endpoint].append(dict(label=title(row) + " · " + change(row), href=f"stack-routes.html#route-{i}"))
    for investigation in investigations:
        possible = links.get((investigation["path"], investigation["name"]))
        if possible:
            investigation["sections"].append(dict(title="Sampled calls across revisions", links=possible[:LIMIT],
                                                  total=len(possible), empty=None))


def render(model, html=False, *, bundled=True):
    def h(value):
        return escape(safe_text(str(value)), quote=True)
    heading = "Sampled calls across revisions"
    intro = "Share of observed snapshots with these adjacent caller and callee frames. Each independent run has equal weight."
    omitted = model["omitted_routes"]
    notes = list(model["limitations"])
    selection = model.get("store_selection")
    if selection:
        for side in SIDES:
            for reason, count in sorted(selection["excluded"][side].items()):
                notes.append(f"{side.title()} · {count} captures outside the selected cohort ({reason}).")
    if omitted:
        notes.append(f"{omitted} additional routes omitted. Selection favors pairs present in more captured snapshots.")
    if not model["routes"]:
        notes.append("No adjacent source-matched named frames are available for this comparison.")
    revision = " → ".join(model["revisions"][s][:12] for s in SIDES)
    if html:
        out = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
               '<title>Sampled calls across revisions · Q System Atlas</title><style>'
               'body{font:1rem/1.55 system-ui;color:#17352c;background:#fffefa;max-width:66rem;margin:2rem auto;padding:0 1rem}'
               'h1,h2{font-family:Georgia,serif}article{border-top:1px solid #bccac0;padding:.3rem 0 1rem}'
               'a{color:#12684f}summary{cursor:pointer}li{margin:.3rem 0}code{overflow-wrap:anywhere}'
               'article:target{outline:2px solid #368365;padding:.5rem}</style><main>',f'<h1>{heading}</h1><p>{intro}</p><p>{h(revision)}</p>']
        out.extend(f'<p>{h(note)}</p>' for note in notes)
    else:
        out = [heading, intro, revision, *notes]
    for i, row in enumerate(model["routes"], 1):
        caption = title(row) + " · " + change(row)
        out.append(f'<article id="route-{i}"><h2>{h(caption)}</h2>' if html else "\n" + caption)
        for side in SIDES:
            sources = []
            for name in ("caller", "callee"):
                site = row["sites"][side].get(name)
                if site:
                    path = row[name]["path"]
                    loc = f'{path}:{site["line"]}:{site["column"]}'
                    if html and bundled:
                        loc = citation(side, path, site["line"], loc, column=site["column"])
                    elif html:
                        loc = h(loc)
                    sources.append(loc)
            out.append((f'<p>{side.title()} · ' + ' → '.join(sources) + '</p>') if html else side.title() + " · " + " → ".join(sources))
            median = row["median_share"][side]
            streak = f'{len(row["readings"][side])} runs' + (f' · median {median:g}%' if median is not None else '')
            out.append(f'<details><summary>{h(streak)}</summary><ul>' if html else streak)
            for r in row["readings"][side]:
                count = "unknown" if r["adjacent"] is None else r["adjacent"]
                data = f'{r["run_id"]} · {r["process"]} · {count}/{r["observed"]} snapshots'
                if not r["both_endpoints_verified"]:
                    data += " · source matching incomplete for this pair"
                out.append(f'<li>{h(data)}</li>' if html else data)
            if html:
                out.append('</ul></details>')
        if html:
            out.append('</article>')
    out.append('<h2>Capture coverage</h2>' if html else "\nCapture coverage")
    for side in SIDES:
        for r in model["runs"][side]:
            summary = (f'{side.title()} · {r["run_id"]} · {r["process"]} ({r["label"] or "role unknown"}) · {r["observed"]}/{r["requested"]} observed · '
                       f'{r["empty"]} empty · {r["failed"]} failed · {r["missing"]} missing · {r["interval_ns"]:,} ns requested')
            out.append(f'<p>{h(summary)}<br><small>SHA-256 <code>{h(r["artifact"]["sha256"])}</code></small></p>' if html else summary)
    return "".join(out) + '</main></html>\n' if html else safe_text("\n".join(out)) + "\n"
