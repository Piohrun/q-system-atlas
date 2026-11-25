"""Use a shared, offline navigation shell while retaining direct report URLs."""
import base64
import hashlib
from html import escape, unescape
import json
from pathlib import Path
import re


ASSETS = Path(__file__).with_name("assets")
CSP = re.compile(r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]*)"\s*>')
LEGACY = re.compile(r'(<!doctype html>\s*<html\b[^>]*>)(.*?)(<main\b.*)</html>\s*$', re.DOTALL)
PRIMARY = ("index.html", "review.html", "lineage.html", "trace.html", "source.html")
TITLES = {"index.html": "System", "review.html": "Change review", "lineage.html": "Lineage",
          "trace.html": "Runtime", "source.html": "Source"}


def _with_policy(document, script, landing):
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    match = CSP.search(document)
    policies = unescape(match[1]).split(";") if match else ["default-src 'none'", "style-src 'unsafe-inline'"]
    directives = {}
    for clause in policies:
        if terms := clause.split():
            directives[terms[0]] = terms[1:]
    scripts = directives.setdefault("script-src", [])
    if "'none'" in scripts:
        scripts.remove("'none'")
    scripts.append("'sha256-" + digest + "'")
    if landing:
        directives["frame-src"] = ["'self'", "file:"]
    policy = "; ".join(" ".join([key, *values]) for key, values in directives.items())
    meta = '<meta http-equiv="Content-Security-Policy" content="' + escape(policy, quote=True) + '">'
    if match:
        return document[:match.start()] + meta + document[match.end():]
    return document.replace("<head>", "<head>" + meta, 1)


def apply(docs, related, revision):
    """Add the same report navigation to every page of the bundle."""
    headings = {row["href"]: row["title"] for row in related}
    pages = {name: TITLES.get(name, headings.get(name, name[:-5]))
             for name in docs if name.endswith(".html") and "/" not in name}
    main = [name for name in PRIMARY if name in pages]
    more = [name for name in pages if name not in main]
    script = (ASSETS / "bundle_shell.js").read_text(encoding="utf-8")
    style = (ASSETS / "bundle_shell.css").read_text(encoding="utf-8")
    routes = json.dumps(pages, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    for name in pages:
        landing = name == "index.html"
        def link(path):
            current = ' aria-current="page"' if path == name else ""
            return f'<a href="{escape(path, quote=True)}" data-page="{escape(path, quote=True)}"{current}>{escape(pages[path])}</a>'
        related_links = ""
        if more:
            related_links = ('<details class="atlas-shell-more"><summary>More reports</summary>'
                             '<div class="atlas-shell-menu">' + "".join(link(path) for path in more) + '</div></details>')
        opener = '<a class="atlas-open-separately" target="_blank" rel="noopener" hidden>Open separately</a>' if landing else ""
        nav = ('<header class="atlas-shell"><div class="atlas-shell-inner">'
               '<a class="atlas-shell-name" href="index.html">Q System Atlas</a><nav aria-label="Bundle navigation">'
               + "".join(link(path) for path in main) + related_links +
               f'</nav>{opener}<code title="{escape(revision, quote=True)}">{escape(revision[:12])}</code></div></header>')
        document = docs[name]
        if "</head>" not in document:
            match = LEGACY.fullmatch(document)
            if not match:
                raise ValueError(f"Unrecognized HTML document structure in {name}")
            document = match[1] + "<head>" + match[2] + '</head><body class="atlas-report-legacy">' + match[3] + "</body></html>"
        document = _with_policy(document, script, landing)
        document = document.replace("</head>", "<style>" + style + "</style></head>", 1)
        opening = nav + ('<div id="atlas-explorer">' if landing else "")
        document = re.sub(r"<body(?:\s[^>]*)?>", lambda match: match[0] + opening, document, count=1)
        ending = '</div><div id="atlas-frame" hidden></div>' if landing else ""
        ending += f'<script type="application/json" id="atlas-shell-pages">{routes}</script><script>{script}</script>'
        docs[name] = document.replace("</body>", ending + "</body>", 1)
