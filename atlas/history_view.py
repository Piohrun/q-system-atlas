"""Browser and terminal views of source changes over a first-parent revision range."""
from html import escape

from .render import safe_text


def _h(s):
    return escape(safe_text(str(s)))


def label(row):
    return f'{row["role"]} · {row["owner"]} · {row["path"]}:{row["line"]}'


def context(row):
    ctx = row["context"]
    lines = []
    if ctx.get("ambiguous"):
        lines.append("The active binding is ambiguous.")
    if ctx.get("processes"):
        lines.append("Processes · " + ", ".join(ctx["processes"]))
    if ctx.get("declaration_ordinal"):
        lines.append("Column position in table literal · " + str(ctx["declaration_ordinal"]))
    if ctx.get("capabilities"):
        lines.append("Capabilities · " + ", ".join(ctx["capabilities"]))
    for app in ctx.get("applications", []):
        candidates = ", ".join(p + (" (ambiguous)" if ambiguous else "") for p, ambiguous in app["candidates"])
        lines.append(f'{app["phase"]} · {app["target"]} · {candidates or "unresolved application"}')
    if ctx.get("effect"):
        lines.append("Source effect · " + ctx["effect"])
    for c in ctx.get("column_roles", []):
        lines.append(c["role"] + " · " + (c["output"] or "rows") + " ← " + (", ".join(c["inputs"]) or "expression"))
    return list(dict.fromkeys(lines))


def declaration_lines(declaration):
    value = declaration["value"]
    if not value:
        return ["No declaration for this capability at this revision."]
    catalog = value["catalog"] or {}
    lines = []
    if catalog.get("description"):
        lines.append(catalog["description"])
    for label, content in (("Owner", catalog.get("owner")), ("Aliases", catalog.get("aliases")),
                           ("Declared tests", catalog.get("tests")), ("Function patterns", value["patterns"])):
        if content:
            lines.append(label + " · " + (", ".join(content) if isinstance(content, list) else content))
    paths = [declaration["patterns_pointer"]] if value["patterns"] else []
    if value["catalog"] is not None:
        paths.append(declaration["catalog_pointer"])
    lines.append(".qatlas.json · " + " · ".join(paths) + " · Git blob " + declaration["blob"])
    return lines


def declaration_html(declaration):
    return "".join(f"<p>{_h(line)}</p>" for line in declaration_lines(declaration))


def marked_excerpt(focus):
    """Show the exact UTF-8 edit position inside a clipped source line."""
    text = focus["excerpt"]
    if "excerpt_start_column" in focus:
        raw = text.encode()
        offset = focus["column"] - focus["excerpt_start_column"]
        before = raw[:offset].decode()
        after = raw[offset:].decode()
        if focus["focus"] == "character":
            mark = f'<mark>{_h(after[0])}</mark>'
            after = after[1:]
        else:
            mark = f'<mark class="boundary">{_h(focus["focus"])}</mark>'
        body = _h(before) + mark + _h(after)
    else:
        body = _h(text)
    return ("…" if focus["clipped_left"] else "") + body + ("…" if focus["clipped_right"] else "")


def render_text(doc):
    out = [f'Q System Atlas · {doc["kind"].title()} history · {doc["target"]}',
           f'{doc["base"][:12]} → {doc["head"][:12]} · {doc["transitions_examined"]} first-parent comparisons',
           f'{len(doc["baseline"]["sites"])} baseline sites · {len(doc["head_state"]["sites"])} head sites']
    if "declaration" in doc["head_state"]:
        out.extend(["", "Head declaration", *declaration_lines(doc["head_state"]["declaration"])])
    for event in doc["events"]:
        out.extend(["", f'{event["revision"][:12]} · {event["subject"]}'])
        for change in event["changes"]:
            out.append("  " + change["change"])
            for side in ("before", "after"):
                if "declarations" in change:
                    out.extend(f"    {side} · {text}" for text in declaration_lines(change["declarations"][side]))
                for r in change[side]:
                    code = " ".join(r["excerpt"].splitlines())
                    snippet = code if len(code) <= 140 else code[:139] + "…"
                    out.append(f'    {side} · {label(r)} · {snippet}')
                if focus := change.get("first_edit", {}).get(side):
                    out.append(f'      first source edit · {focus["line"]}:{focus["column"]} · {focus["excerpt"]}')
                if change.get("paths_" + side):
                    out.append(f'    {side} · ' + ", ".join(change["paths_" + side]))
    if not doc["events"]:
        out.append("No change to recognized source evidence in this range.")
    if any(c["withheld_paths"] or c["withheld_bindings"] for c in doc["coverage"]):
        out.append("Some revisions have withheld files or repeated bindings. See the coverage in HTML or JSON.")
    out.extend(["", *doc["limitations"]])
    return safe_text("\n".join(out)) + "\n"


STYLE = """
:root{color-scheme:light;--ink:#162d36;--muted:#455f67;--line:#ccd8d8;--teal:#005f59;--paper:#fbfcfa}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font:16px/1.5 system-ui,sans-serif}
main{max-width:1050px;margin:auto;padding:2rem clamp(1rem,4vw,3rem)}header{padding-bottom:1rem;border-bottom:2px solid var(--teal)}
h1{font-size:clamp(1.55rem,4vw,2.5rem);margin:.2rem 0;overflow-wrap:anywhere}h2{font-size:1.3rem}h3{font-size:1.04rem;margin:.5rem 0}
mark{background:#ffe29e;color:inherit}.boundary{font:italic .85em system-ui,sans-serif;padding:0 .25em}
a{color:var(--teal)}small,.meta{color:var(--muted)}summary{cursor:pointer;overflow-wrap:anywhere}
article{border-top:1px solid var(--line);padding:1rem 0}details{margin:.55rem 0}li{margin:.3rem 0;overflow-wrap:anywhere}
.cols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}.panel{min-width:0;border:1px solid var(--line);border-radius:.3rem;padding:.7rem}
code,pre{font-family:ui-monospace,monospace}pre{padding:.75rem;overflow:auto;background:#edf2ef;color:#172d2c;line-height:1.5}
:target{outline:2px solid #ad6a20;outline-offset:2px}.meta,code{overflow-wrap:anywhere}p{margin:.35rem 0}
@media(max-width:650px){.cols{grid-template-columns:1fr}main{padding:1rem}}
"""


def render_html(doc):
    parts = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;;style-src &apos;unsafe-inline&apos;">',
             f'<title>{_h(doc["target"])} · Source history</title><style>{STYLE}</style></head><body><main>',
             f'<header><small>Q System Atlas · {_h(doc["kind"])} history</small><h1><code>{_h(doc["target"])}</code></h1>',
             f'<p>{doc["transitions_examined"]} first-parent comparisons · {len(doc["events"])} commits with changed evidence</p>',
             f'<p class="meta"><code>{_h(doc["base"][:12])} → {_h(doc["head"][:12])}</code></p></header>']
    from .source_browser import available_link, linked_sources
    model = linked_sources.get()
    sources = {}

    def links(sites, rev):
        if not sites:
            return "<p>No matching source site.</p>"
        items = []
        for row in sites:
            key = (rev, row["path"], row["owner"], row["role"], row["line"], row["column"], row["syntax_sha256"])
            if key not in sources:
                sources[key] = (len(sources)+1, row)
            n = sources[key][0]
            items.append(f'<li><a href="#site-{n}">{_h(label(row))}</a></li>')
        return "<ul>" + "".join(items) + "</ul>"

    for event in doc["events"]:
        parts.append(f'<article><h2>{_h(event["subject"])}</h2><p class="meta">{_h(event["author_date"])} · '
                     f'<code>{_h(event["parent"][:12])} → {_h(event["revision"][:12])}</code></p>')
        for ch in event["changes"]:
            parts.append(f'<h3>{_h(ch["change"].capitalize())}</h3><div class="cols">')
            for side, rev in (("before",event["parent"]),("after",event["revision"])):
                detail = declaration_html(ch["declarations"][side]) if "declarations" in ch else links(ch[side],rev)
                parts.append(f'<div class="panel"><strong>{side.title()}</strong>{detail}')
                if focus := ch.get("first_edit", {}).get(side):
                    parts.append(f'<p class="meta">First source edit · line {focus["line"]}, byte column {focus["column"]}</p>'
                                 f'<pre>{marked_excerpt(focus)}</pre>')
                    if model:
                        for tree in ("base", "head"):
                            if rev == model[tree]:
                                url = available_link(tree, ch["path"], focus["line"], focus["column"])
                                if url:
                                    parts.append(f'<p><a href="{_h(url)}">Open the first edit in the {tree} source</a></p>')
                                break
                if ch.get("paths_" + side):
                    parts.append("<p>" + _h(", ".join(ch["paths_" + side])) + "</p>")
                parts.append("</div>")
            parts.append("</div>")
        parts.append("</article>")
    if not doc["events"]:
        parts.append("<p>No change to recognized source evidence in this range.</p>")
    parts.append("<h2>Range boundaries</h2>")
    for title, state in (("Baseline",doc["baseline"]),("Head",doc["head_state"])):
        parts.append(f'<details><summary>{title} · {len(state["sites"])} sites · {_h(state["revision"][:12])}</summary>'
                     + (declaration_html(state["declaration"]) if "declaration" in state else "")
                     + links(state["sites"],state["revision"]) + "</details>")
    parts.append("<h2>Coverage</h2><ul>" + "".join(f"<li>{_h(l)}</li>" for l in doc["limitations"]) + "</ul>")
    for point in doc["coverage"]:
        parts.append(f'<details><summary>From {_h(point["revision"][:12])} · {len(point["withheld_paths"])} withheld files · '
                     f'{len(point["withheld_bindings"])} repeated bindings</summary>'
                     + "".join(f"<p>{_h(p)}</p>" for p in point["withheld_paths"])
                     + "".join(f'<p>{_h(r["name"])} · {_h(r["path"])}</p>' for r in point["withheld_bindings"])
                     + "</details>")
    if sources:
        parts.append("<h2>Source evidence</h2>")
    for key,(n,row) in sources.items():
        rev = key[0]
        parts.append(f'<article id="site-{n}"><h3>{_h(label(row))}</h3><p class="meta">Commit <code>{_h(rev)}</code> · '
                     f'blob <code>{_h(row["blob"])}</code> · column {row["column"]}</p><pre>{_h(row["excerpt"])}'
                     + (" … [excerpt]" if row["truncated"] else "") + '</pre>')
        if model:
            for side in ("base", "head"):
                if rev == model[side]:
                    url = available_link(side, row["path"], row["line"], row["column"])
                    if url:
                        parts.append(f'<p><a href="{_h(url)}">Open the full {_h(side)} source at line {row["line"]}</a></p>')
                    break
        details = context(row)
        if details:
            parts.append("<ul>" + "".join(f'<li>{_h(l)}</li>' for l in details) + "</ul>")
        parts.append("</article>")
    return "".join(parts) + "</main></body></html>\n"
