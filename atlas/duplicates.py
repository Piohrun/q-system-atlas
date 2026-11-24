"""Find whole-function clone candidates from source structure."""
from collections import defaultdict
from html import escape
from pathlib import Path

from .render import safe_text
from .repository import AtlasError
from .workspace import snapshot


def find_duplicates(snap, min_tokens=8):
    if min_tokens < 1:
        raise AtlasError("Minimum token count must be positive")
    buckets = defaultdict(list)
    eligible = 0
    for (path, name), d in sorted(snap.definitions.items()):
        if d["shape_size"] < min_tokens:
            continue
        eligible += 1
        mode, digest = ("parameter-normalized", d.get("clone_digest"))
        if not digest:
            mode, digest = "exact syntax", d["shape_digest"]
        buckets[mode, digest].append(dict(name=name, path=path, line=d["line"], end_line=d["end_line"],
                                          tokens=d["shape_size"], capabilities=d["capabilities"],
                                          processes=d["processes"], source=d["source"]))
    groups = [dict(method=mode, fingerprint=key, members=members)
              for (mode, key), members in buckets.items() if len(members) > 1]
    groups.sort(key=lambda g: (-len(g["members"]), g["members"][0]["path"], g["members"][0]["line"]))
    return dict(schema_version=1, revision=snap.revision, analyzer=snap.analyzer, min_tokens=min_tokens, eligible=eligible,
                indexed=len(snap.definitions), groups=groups, diagnostics=snap.diagnostics)


def render_duplicates(data):
    h = lambda value: escape(safe_text(value), quote=True)
    sections = []
    for i, group in enumerate(data["groups"], 1):
        entries = []
        for d in group["members"]:
            entries.append(f'<details><summary><code>{h(d["name"])}</code> · {h(d["path"])}:{d["line"]}</summary>'
                           f'<p>{h(", ".join(d["processes"]))} · {h(", ".join(d["capabilities"]))}</p>'
                           f'<pre>{h(d["source"])}</pre></details>')
        sections.append(f'<section><h2>Group {i} · {h(group["method"])}</h2>' + "".join(entries) + "</section>")
    diagnostics = "".join(f'<li>{h(d["path"])}:{d["line"]} · {h(d["message"])}</li>' for d in data["diagnostics"])
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Duplicate candidates · Q System Atlas</title><style>body{margin:2em auto;padding:0 1em;max-width:64em;'
            'color:#173b35;background:#f9faf6;font:16px/1.6 system-ui,sans-serif}h1,h2{font-family:Georgia,serif}'
            'section{border-top:1px solid #b7cbbf}summary{cursor:pointer;padding:8px 0}pre{overflow:auto;background:#eef4ec;padding:1em}'
            'code{overflow-wrap:anywhere}</style><main><p>Q System Atlas</p><h1>Duplicate candidates</h1>'
            f'<p>Revision <code>{h(data["revision"])}</code></p><p>{len(data["groups"])} groups across {data["eligible"]} '
            f'eligible functions. Minimum size is {data["min_tokens"]} syntax tokens.</p>'
            '<p>Expand the definitions to compare their source and ownership. Identical expressions can depend on different '
            'global bindings. Parameter normalization is restricted to supported expressions.</p>'
            + ("".join(sections) or "<p>No matching functions at this threshold.</p>")
            + (f'<details><summary>Source diagnostics ({len(data["diagnostics"])})</summary><ul>{diagnostics}</ul></details>' if diagnostics else "")
            + '</main></html>')


def command(args):
    from .cli import canonical, write_file
    if args.cache and args.html and args.html.resolve() == args.cache.resolve():
        raise AtlasError("Use different files for output and the parse cache.")
    data = find_duplicates(snapshot(args.repo, args.ref, args.cache), args.min_tokens)
    if args.html:
        write_file(args.html, render_duplicates(data))
    if args.format == "json":
        print(canonical(data), end="")
    elif args.format == "html":
        print(render_duplicates(data))
    else:
        count = len(data["groups"])
        group_label = "group" if count == 1 else "groups"
        print(f'{count} candidate {group_label} in {data["eligible"]} eligible functions · {data["revision"][:12]}')
        for number, group in enumerate(data["groups"], 1):
            print(f'\nGroup {number} · {group["method"]}')
            for row in group["members"]:
                print(safe_text(f'  {row["name"]}  {row["path"]}:{row["line"]}'))
        if data["diagnostics"]:
            print(f'{len(data["diagnostics"])} source diagnostics. See JSON or HTML for the affected sites.')


def add_commands(sub):
    parser = sub.add_parser("duplicates", help="Compare whole functions by syntax and safe parameter renaming.")
    parser.set_defaults(action=command)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--min-tokens", type=int, default=8)
    parser.add_argument("--format", choices=("text", "json", "html"), default="text")
    parser.add_argument("--html", type=Path, metavar="FILE")
