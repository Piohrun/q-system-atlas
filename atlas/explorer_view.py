"""Package the explorer UI and its revision data into one network-independent HTML document."""
import base64
import hashlib
from html import escape
import json
import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parent / "assets"


def render_explorer(project):
    style = (ASSETS / "explorer.css").read_text(encoding="utf-8")
    scripts = ["source_position.js", "call_path.js", "explorer.js"]
    topology_nav = ""
    if "ipc_topology" in project:
        scripts[-1:-1] = ["explorer_network.js", "explorer_topology.js"]
        topology_nav = '<a href="#topology">Process map</a>'
    path_nav = '<a href="#call-paths">Call paths</a>' if "call_path_index" in project else ""
    change_nav = ""
    if "change_inventory" in project:
        scripts.insert(1, "change_navigator.js")
        style += "\n" + (ASSETS / "change_navigator.css").read_text(encoding="utf-8")
        change_nav = '<a href="#changes">Changes</a>'
    script = "\n".join((ASSETS / name).read_text(encoding="utf-8") for name in scripts)
    release_nav = ('<a href="review.html#map-delta">Map changes</a><a href="review.html#release-impact">Release impact</a>'
                   if project.get("release_review") else "")
    trace = ""
    if project.get("runtime") is not None:
        from .runtime_view import render_runtime, RUNTIME_STYLE
        trace = render_runtime(project["runtime"])
        style += "\n" + RUNTIME_STYLE
    # JSON in a script element must escape '<' even when the MIME type is inert.
    data = json.dumps(project, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    sha = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode("ascii")
    csp = f"default-src 'none'; script-src 'sha256-{sha}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
    rev = escape(project["revision"])
    allowed = {"review.html", "source.html", "history.html", "lineage.html", "trace.html", "profiles.html", "qprof.html", "duplicates.html", "dispatch.html", "eod.html", "lookups.html", "walkthrough.tour"}
    links = [f'<a href="{escape(item["href"], quote=True)}">{escape(item["title"])}</a>'
             for item in project.get("related", []) if item.get("href") in allowed or re.fullmatch(r"(?:replay|stacks)-[1-9][0-9]*\.html", item.get("href", ""))]
    related = ('<nav class="related" aria-label="Related artifacts">' + " · ".join(links) + "</nav>") if links else ""
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{escape(csp, quote=True)}">
<title>System explorer · Q System Atlas</title><style>{style}</style></head><body>
<a class="skip" href="#page">Skip to content</a>
<header class="mast"><div class="mast-inner"><a class="brand" href="#architecture"><span class="mark" aria-hidden="true">q</span>Q System Atlas</a>
{related}<span class="revision" title="{rev}">Git <code>{rev[:12]}</code></span></div></header>
<div class="frame"><aside class="rail"><nav aria-label="System explorer">
<a href="#architecture">Architecture</a>{topology_nav}{change_nav}{release_nav}{path_nav}<a href="#catalog">Capabilities</a><a href="#tours">Walkthroughs</a>
<a href="#scripts">Scripts</a><a href="#tables">Tables</a><a href="#runtime">Runtime</a><a href="#gaps">Analysis gaps</a></nav></aside>
<main id="page" tabindex="-1"><div class="searchbox"><label for="query">Search the system</label>
<input type="search" id="query" placeholder="Function, process, capability, script or table" autocomplete="off"></div>
<div id="content"></div><noscript>Enable JavaScript to navigate this offline explorer. The CLI also supports catalogue search and JSON export.</noscript></main></div>
<template id="runtime-fragment">{trace}</template>
<script type="application/json" id="project">{data}</script><script>{script}</script></body></html>'''
