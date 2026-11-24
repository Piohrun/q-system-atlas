"""Show changed executable statements outside named q definitions."""
from difflib import SequenceMatcher
from html import escape

MAX_STATEMENTS = 120
MAX_CHARS = 4096


def _hunks(base, head):
    old = [s["text"] for s in base]
    new = [s["text"] for s in head]
    if old == new:
        return []
    if len(old) * len(new) <= 1_000_000:
        return [(i, j, k, m) for tag, i, j, k, m in SequenceMatcher(None, old, new, autojunk=False).get_opcodes()
                if tag != "equal"]
    start = 0
    while start < min(len(old), len(new)) and old[start] == new[start]:
        start += 1
    i, j = len(old), len(new)
    while i > start and j > start and old[i-1] == new[j-1]:
        i -= 1
        j -= 1
    return [(start, i, start, j)]


def startup_changes(base, head, changed_files):
    rows = []
    for f in changed_files:
        path = f["path"]
        if path in base.unavailable or path in head.unavailable:
            continue
        old, new = base.top_level.get(path, []), head.top_level.get(path, [])
        remaining = {"base": MAX_STATEMENTS, "head": MAX_STATEMENTS}
        for i, j, k, m in _hunks(old, new):
            entry = dict(path=path)
            for side, statements, start, end in (("base", old, i, j), ("head", new, k, m)):
                part = []
                for stmt in statements[start:min(end, start + remaining[side])]:
                    source = stmt["text"]
                    part.append(dict(line=stmt["line"], text=source[:MAX_CHARS], truncated=len(source) > MAX_CHARS))
                remaining[side] -= len(part)
                entry[side] = part
                entry[side + "_omitted"] = end - start - len(part)
                if entry[side + "_omitted"]:
                    entry[side + "_omitted_start_line"] = statements[start+len(part)]["line"]
            rows.append(entry)
    return rows


def render_startup_html(rows):
    if not rows:
        return ""
    from .render import safe_text
    from .source_browser import citation
    h = lambda text: escape(safe_text(text))
    out = ['<section id="startup"><h2>Top-level source changes</h2>']
    for index,row in enumerate(rows):
        out.append(f'<details id="startup-change-{index}"><summary><code>{h(row["path"])}</code></summary>')
        for side in ("base", "head"):
            for entry in row[side]:
                site = citation(side, row["path"], entry["line"], f'line {entry["line"]}')
                out.append(f'<p>{side.title()} · {site}</p><pre class="listing">{h(entry["text"])}'
                           + (' … [excerpt]' if entry["truncated"] else '') + '</pre>')
            if row[side + "_omitted"]:
                out.append(f'<p>{row[side + "_omitted"]} further {side} statements exceed the display limit.</p>')
        out.append('</details>')
    return ''.join(out) + '</section>'


def render_startup_text(rows):
    if not rows:
        return []
    lines = ["", "Top-level source changes"]
    for row in rows:
        for side in ("base", "head"):
            for entry in row[side]:
                tail = " … [excerpt]" if entry["truncated"] else ""
                lines.append(f'  {side.title()} · {row["path"]}:{entry["line"]}  {entry["text"]}{tail}')
            if row[side + "_omitted"]:
                lines.append(f'  {row[side + "_omitted"]} further {side} statements exceed the display limit.')
    return lines
