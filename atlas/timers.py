"""Evidence for top-level q timer declarations in immutable script source."""
from html import escape
import re

from .analyze import COMPOUND_NAME, field, identifier, qualify, syntax_encoding
from .lineage import position


def command_text(source, statement):
    row = int(statement.get("erow"))
    start = source.offsets[int(statement.get("srow"))] + int(statement.get("scol"))
    end = source.offsets[row + 1] - 1 if row + 1 < len(source.offsets) else len(source.data)
    return source.data[start:end].rstrip(b" \t\r").decode("utf-8")


def timer_command(source, statement, raw):
    """The parser can put a trailing comment in a sibling. Native q sees the suffix."""
    if source.text(field(statement, "command")) != r"\t":
        return "timing", None
    if int(statement.get("scol")):
        return "unknown", dict(kind="unresolved-timer-command", target="timer command spacing", **position(statement))
    if statement.get("srow") != statement.get("erow"):
        return "timing", None
    if raw == r"\t":
        return "query", dict(kind="timer-interval-query", target="current interval", **position(statement))
    if match := re.fullmatch(r"\\t ([0-9]+)", raw):
        digits = match[1].lstrip("0") or "0"
        if len(digits) <= 10:
            n = int(digits)
            if n < 2**31 - 1:
                return "set", dict(kind="timer-interval", target=f"{n} ms", milliseconds=n, **position(statement))
            if n == 2**31 - 1:
                return "set", dict(kind="timer-interval-infinity", target="q positive integer infinity", **position(statement))
    if "\t" in raw and re.fullmatch(r"\\t[ \t]+[0-9]+", raw):
        return "unknown", dict(kind="unresolved-timer-command", target="timer command spacing", **position(statement))
    return "timing", None


def timer_handler(source, namespace, rhs):
    site = position(rhs)
    text = source.text(rhs)
    if rhs.tag == "variable" and (identifier(text) or re.fullmatch(rf"\.{COMPOUND_NAME}", text)):
        return dict(kind="timer-handler-reference", target=qualify(namespace, text), **site)
    digest = syntax_encoding(source, rhs)[0]
    if rhs.tag == "func_definition":
        return dict(kind="timer-handler-lambda", target=".z.ts", syntax_sha256=digest, **site)
    return dict(kind="unresolved-timer-handler", target=".z.ts", syntax_sha256=digest, **site)


def changes(base, head):
    """Compare ordered declarations within each script. File execution order is unobserved."""
    result = []
    for path in sorted(base.timer_sites.keys() | head.timer_sites.keys()):
        if path in base.unavailable or path in head.unavailable:
            continue
        sides = {side: snap.timer_sites.get(path, []) for side, snap in (("base", base), ("head", head))}
        def signature(rows):
            return [(r["kind"], r["target"], r.get("syntax_sha256")) for r in rows]
        if signature(sides["base"]) != signature(sides["head"]):
            result.append(dict(path=path, **sides))
    return result


LABELS = {
    "timer-interval": "Configure timer",
    "timer-interval-infinity": "Configure timer",
    "timer-interval-query": "Read configured timer",
    "timer-handler-reference": "Assign .z.ts from binding",
    "timer-handler-lambda": "Assign .z.ts a lambda",
    "unresolved-timer-handler": "Assign .z.ts from an expression",
    "unresolved-timer-command": "Unresolved timer command",
}
LIMIT = ("Declarations are listed in script order. The effective process setting, callback deliveries "
         "and message rate require runtime evidence.")


def summary(fact):
    note = " (disabled)" if fact.get("milliseconds") == 0 else ""
    return f'{LABELS[fact["kind"]]} · {fact["target"]}{note}'


def render_html(rows):
    from .source_browser import citation
    from .render import safe_text
    if not rows:
        return ""
    out = [f'<section id="timers"><h2>Timer configuration changes</h2><p>{LIMIT}</p>']
    for row in rows:
        out.append(f'<h3><code>{escape(safe_text(row["path"]))}</code></h3>')
        for side in ("base", "head"):
            out.append(f'<h4>{side.title()}</h4>')
            if not row[side]:
                out.append('<p>No recognized timer declarations in this script.</p>')
                continue
            out.append("<ol>")
            for fact in row[side]:
                link = citation(side, row["path"], fact["line"], column=fact["column"])
                out.append(f'<li>{escape(safe_text(summary(fact)))} · {link}</li>')
            out.append("</ol>")
    return "".join(out) + "</section>"


def text_lines(rows):
    if not rows:
        return []
    return ["", "Timer configuration changes", LIMIT,
            *(f'  {side.title()} · {summary(f)} · {row["path"]}:{f["line"]}:{f["column"]}'
              for row in rows for side in ("base", "head") for f in row[side])]
