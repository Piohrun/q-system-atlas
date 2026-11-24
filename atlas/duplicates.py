"""Compare whole q functions and runs of complete statements."""
from collections import defaultdict
from html import escape
from pathlib import Path

from .duplicate_blocks import find_duplicate_blocks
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
    from .source_browser import available_link
    h = lambda value: escape(safe_text(value), quote=True)
    blocks = data.get("mode") == "blocks"
    sections = []
    for i, group in enumerate(data["groups"], 1):
        entries = []
        for d in group["members"]:
            where = f'{d["path"]}:{d["line"]}'
            if blocks:
                where += f':{d["column"]}–{d["end_line"]}:{d["end_column"]}'
            target = available_link("head", d["path"], d["line"])
            link = f'<a href="{h(target)}">Open source at line {d["line"]}</a>' if target else ""
            labels = [h(", ".join(d[key])) for key in ("processes", "capabilities") if d[key]]
            if link:
                labels.append(link)
            context = " · ".join(labels)
            clipped = " … [excerpt]" if d.get("source_truncated") else ""
            entries.append(f'<details><summary><code>{h(d["name"])}</code> · {h(where)}</summary>'
                           + (f'<p>{context}</p>' if context else "")
                           + f'<pre>{h(d["source"] + clipped)}</pre></details>')
        details = ""
        if blocks:
            hidden = f' {group["omitted_members"]} additional members hidden.' if group["omitted_members"] else ""
            details = (f'<p>{group["statements"]} statements · {group["tokens"]} tokens · {group["occurrences"]} '
                       f'disjoint occurrences.{hidden}</p>')
        sections.append(f'<section><h2>Group {i} · {h(group["method"])}</h2>' + details + "".join(entries) + "</section>")
    diagnostics = "".join(f'<li>{h(d["path"])}:{d["line"]} · {h(d["message"])}</li>' for d in data["diagnostics"])
    if blocks:
        explanation = (f'Each candidate contains at least {data["min_statements"]} consecutive outer-body statements. '
                       'Names, operators, operands and literal values match. Inspect the original sites to compare their '
                       'bindings, side effects and runtime inputs.')
        notes = list(data["search_limits"])
        if data["omitted_groups"]:
            notes.append(f'{data["omitted_groups"]} additional groups exceeded the display limit.')
        if notes:
            diagnostics += "".join(f'<li>{h(note)}</li>' for note in notes)
    else:
        explanation = ('Expand the definitions to compare their source and ownership. Identical expressions can depend '
                       'on different global bindings. Parameter normalization is restricted to supported expressions.')
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Duplicate candidates · Q System Atlas</title><style>body{margin:2em auto;padding:0 1em;max-width:64em;'
            'color:#173b35;background:#f9faf6;font:16px/1.6 system-ui,sans-serif}h1,h2{font-family:Georgia,serif}'
            'section{border-top:1px solid #b7cbbf}summary{cursor:pointer;padding:8px 0}pre{overflow:auto;background:#eef4ec;padding:1em}'
            'code{overflow-wrap:anywhere}</style><main><p>Q System Atlas</p><h1>Duplicate candidates</h1>'
            f'<p>Revision <code>{h(data["revision"])}</code></p><p>{len(data["groups"])} groups across {data["eligible"]} '
            f'eligible functions. Minimum size is {data["min_tokens"]} syntax tokens.</p>'
            f'<p>{explanation}</p>'
            + ("".join(sections) or "<p>No matching candidates at this threshold.</p>")
            + (f'<details><summary>Source coverage and limits</summary><ul>{diagnostics}</ul></details>' if diagnostics else "")
            + '</main></html>')


def command(args):
    from .cli import canonical, write_file
    if args.cache and args.html and args.html.resolve() == args.cache.resolve():
        raise AtlasError("Use different files for output and the parse cache.")
    if args.mode == "functions" and args.min_statements is not None:
        raise AtlasError("--min-statements requires --mode blocks.")
    snap = snapshot(args.repo, args.ref, args.cache)
    if args.mode == "blocks":
        data = find_duplicate_blocks(snap, 3 if args.min_statements is None else args.min_statements,
                                     16 if args.min_tokens is None else args.min_tokens)
    else:
        data = find_duplicates(snap, 8 if args.min_tokens is None else args.min_tokens)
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
            if args.mode == "blocks":
                print(f'  {group["statements"]} statements · {group["tokens"]} syntax tokens · {group["occurrences"]} sites')
            for row in group["members"]:
                where = f'{row["path"]}:{row["line"]}'
                if args.mode == "blocks":
                    where += f':{row["column"]}–{row["end_line"]}:{row["end_column"]}'
                print(safe_text(f'  {row["name"]}  {where}'))
            if group.get("omitted_members"):
                print(f'  {group["omitted_members"]} further members hidden.')
        for reason in data.get("search_limits", []):
            print("Analysis limit · " + reason)
        if data.get("omitted_groups"):
            print(f'{data["omitted_groups"]} further groups hidden.')
        if data["diagnostics"]:
            print(f'{len(data["diagnostics"])} source diagnostics. See JSON or HTML for the affected sites.')


def add_commands(sub):
    parser = sub.add_parser("duplicates", help="Compare whole functions or contiguous blocks of q statements.")
    parser.set_defaults(action=command)
    parser.add_argument("--repo", type=Path, default=Path("."))
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--mode", choices=["functions", "blocks"], default="functions")
    parser.add_argument("--min-statements", type=int, help="Minimum block length, 2 to 32 (default 3).")
    parser.add_argument("--min-tokens", type=int, help="Minimum syntax tokens (default 8 for functions, 16 for blocks).")
    parser.add_argument("--format", choices=("text", "json", "html"), default="text")
    parser.add_argument("--html", type=Path, metavar="FILE")
