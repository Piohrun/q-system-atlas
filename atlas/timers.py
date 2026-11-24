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
        if fact := interval(match[1], statement):
            return "set", fact
    if "\t" in raw and re.fullmatch(r"\\t[ \t]+[0-9]+", raw):
        return "unknown", dict(kind="unresolved-timer-command", target="timer command spacing", **position(statement))
    return "timing", None


def interval(digits, node):
    digits = digits.lstrip("0") or "0"
    if len(digits) > 10:
        return None
    n = int(digits)
    if n < 2**31 - 1:
        return dict(kind="timer-interval", target=f"{n} ms", milliseconds=n, **position(node))
    if n == 2**31 - 1:
        return dict(kind="timer-interval-infinity", target="q positive integer infinity", **position(node))
    return None


def system_literal(source, name, operands):
    if len(operands) != 1 or operands[0] is None or operands[0].tag not in {"char", "string"}:
        return None
    node = operands[0]
    match = re.fullmatch(r'"t(?: ([0-9]+))?"', source.text(node))
    if not match:
        return None
    fact = (interval(match[1], node) if match[1] else
            dict(kind="timer-interval-query", target="current interval", **position(node)))
    return dict(fact, primitive=name) if fact else None


def timer_handler(source, namespace, rhs):
    site = position(rhs)
    text = source.text(rhs)
    if rhs.tag == "variable" and (identifier(text) or re.fullmatch(rf"\.{COMPOUND_NAME}", text)):
        return dict(kind="timer-handler-reference", target=qualify(namespace, text), **site)
    digest = syntax_encoding(source, rhs)[0]
    if rhs.tag == "func_definition":
        return dict(kind="timer-handler-lambda", target=".z.ts", syntax_sha256=digest, **site)
    return dict(kind="unresolved-timer-handler", target=".z.ts", syntax_sha256=digest, **site)


def with_candidates(snapshot, path, fact):
    if fact["kind"] != "timer-handler-reference":
        return fact
    from .index import candidate_definitions, labels
    caller = dict(processes=labels(path, snapshot.config.get("processes", {})))
    candidates = candidate_definitions(snapshot, caller, fact["target"])
    return dict(fact, candidates=[dict(name=d["name"], path=d["path"], line=d["line"]) for d in candidates])


def source_sites(snapshot, path):
    rows = [with_candidates(snapshot, path, fact) for fact in snapshot.timer_sites.get(path, [])]
    rows.extend(with_candidates(snapshot, path, f) for stmt in snapshot.top_level.get(path, [])
                for f in stmt.get("startup_facts", []) if f["kind"] in LABELS)
    return sorted(rows, key=lambda r: (r["line"], r["column"]))


def signature(rows):
    return [(r["kind"], r["target"], r.get("syntax_sha256"),
             [(g["form"], g["branch"], g["syntax_sha256"]) for g in r.get("guards", [])])
            for r in rows]


def changes(base, head, changed_files):
    """Compare source declarations in each edited script. Execution order is unobserved."""
    result = []
    for edited in changed_files:
        path = edited["path"]
        if path in base.unavailable or path in head.unavailable:
            continue
        sides = {side: source_sites(snap, path) for side, snap in (("base", base), ("head", head))}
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
LIMIT = ("Locations follow source order. Assignment copies the value then bound to the callback name. "
         "Its active body, deliveries and message rate require runtime evidence.")


def summary(fact):
    note = " (disabled)" if fact.get("milliseconds") == 0 else ""
    guards = "".join(f' · {g["form"]} {g["expression"]} ({g["branch"]})' for g in fact.get("guards", []))
    return f'{LABELS[fact["kind"]]} · {fact["target"]}{note}{guards}'


def render_html(rows):
    from .source_browser import citation
    from .render import safe_text
    if not rows:
        return ""
    out = [f'<section id="timers"><h2>Timer configuration changes</h2><p>{LIMIT}</p>']
    for index,row in enumerate(rows):
        out.append(f'<h3 id="timer-change-{index}"><code>{escape(safe_text(row["path"]))}</code></h3>')
        for side in ("base", "head"):
            out.append(f'<h4>{side.title()}</h4>')
            if not row[side]:
                out.append('<p>No recognized timer declarations in this script.</p>')
                continue
            out.append("<ol>")
            for fact in row[side]:
                link = citation(side, row["path"], fact["line"], column=fact["column"])
                targets = [citation(side, d["path"], d["line"], f'possible body at {d["path"]}:{d["line"]}')
                           for d in fact.get("candidates", [])]
                for observed in fact.get("observed_windows", []):
                    if not re.fullmatch(r"(?:trace|replay-[1-9][0-9]*)\.html#at-timer-window-[0-9]+", observed["href"]):
                        continue
                    text = f'{observed["process"]} · {observed["deliveries_seen"]} observed entries · run {observed["run_id"]}'
                    targets.append(f'<a href="{escape(observed["href"], quote=True)}">{escape(safe_text(text))}</a>')
                out.append(f'<li>{escape(safe_text(summary(fact)))} · ' + " · ".join([link, *targets]) + '</li>')
            out.append("</ol>")
    return "".join(out) + "</section>"


def entries(rows):
    for row in rows:
        for side in ("base", "head"):
            for fact in row[side]:
                yield f'{side.title()} · {summary(fact)} · {row["path"]}:{fact["line"]}:{fact["column"]}'
                for d in fact.get("candidates", []):
                    yield f'  Possible body for {d["name"]} · {d["path"]}:{d["line"]}'


def text_lines(rows):
    return ["", "Timer configuration changes", LIMIT, *entries(rows)] if rows else []
