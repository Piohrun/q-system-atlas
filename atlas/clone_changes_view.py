"""Render the bounded copy comparisons in the ordinary change review."""

from html import escape

from .render import safe_text
from .source_browser import citation


def _h(value):
    return escape(safe_text(str(value)), quote=True)


def _tests(item):
    if not item:
        return ""
    labels = [f"{v['id']} ({v['status'] or 'no verdict'})" for v in item["direct"]]
    out = ["Function-level test hits · " + ", ".join(labels)] if labels else []
    if item["declared"]:
        out.append("Declared tests · " + ", ".join(v["id"] for v in item["declared"]))
    if item["unresolved"]:
        out.append(
            "Unattributed hits · " + ", ".join(v["id"] + " (" + v["reason"] + ")" for v in item["unresolved"])
        )
    if item["omitted"]:
        out.append(f"{item['omitted']} further test associations omitted")
    return " · ".join(out) or (
        "No attached test run" if item["state"] == "no-run" else "No attributed function hit"
    )


def _where(member, row):
    return f"{member['path']}:{row['line']}:{row['column']}–{row['end_line']}:{row['end_column']}"


def render(data):
    if not data:
        return ""
    out = [
        '<section id="clone-changes"><h2>Changes to matching q source</h2><p>Inspect siblings when a shared '
        "source pattern gains or loses a member. A test hit identifies its containing function. "
        "Each group compares syntax at the two revisions.</p>"
    ]
    for i, g in enumerate(data["groups"]):
        out.append(
            f"<details><summary>{_h(g['change'].capitalize())} · {_h(g['method'])}"
            f' · {g["owners_base"]} → {g["owners_head"]} source bindings · {_h(g["members"][0]["name"])}</summary><div id="clone-change-{i}">'
        )
        if g["coverage_uncertain"]:
            out.append(
                "<p>At least one counterpart lacks comparable source. Counts describe indexed sites.</p>"
            )
        for m in g["members"]:
            out.append(f"<h4>{_h(m['name'])} · {_h(m['path'])} · {_h(m['disposition'])}</h4>")
            for side in ("base", "head"):
                item = m[side]
                info = [side.capitalize(), *item.get("processes", []), *item.get("capabilities", [])]
                out.append("<p>" + _h(" · ".join(info)) + " · " + _h(item["state"]) + "</p>")
                for row in item["ranges"]:
                    loc = citation(side, m["path"], row["line"], _where(m, row), column=row["column"])
                    out.append(
                        f"<p>{_h(row['kind'])} · {loc}</p><pre>{_h(row['excerpt'])}"
                        + (" … [excerpt]" if row["excerpt_truncated"] else "")
                        + "</pre>"
                    )
                if item.get("omitted_ranges"):
                    out.append(f"<p>{item['omitted_ranges']} more matching ranges in this function.</p>")
                notes = [*item["limitations"]]
                if "tests" in item:
                    notes.append(_tests(item["tests"]))
                if notes:
                    out.append("<p>" + _h(" · ".join(notes)) + "</p>")
        if g["omitted_owners"]:
            out.append(f"<p>{g['omitted_owners']} further source bindings omitted.</p>")
        out.append("</div></details>")
    if data["omitted_groups"]:
        out.append(f"<p>{data['omitted_groups']} further changed groups omitted.</p>")
    return "".join(out) + "".join("<p>" + _h(reason) + "</p>" for reason in data["limits"]) + "</section>"


def text(data):
    if not data:
        return []
    lines = ["", "Changes to matching q source"]
    for g in data["groups"]:
        lines.append(f"{g['change']} · {g['method']} · {g['owners_base']} → {g['owners_head']} bindings")
        for m in g["members"]:
            lines.append(f"  {m['name']} ({m['path']}) · {m['disposition']}")
            for side in ("base", "head"):
                v = m[side]
                lines.extend(f"    {side} · {r['kind']} · {_where(m, r)}" for r in v["ranges"])
                if v.get("tests") and (
                    v["tests"]["direct"] or v["tests"]["declared"] or v["tests"]["unresolved"]
                ):
                    lines.append(f"    {side} · {_tests(v['tests'])}")
        if g["omitted_owners"]:
            lines.append(f"  {g['omitted_owners']} further source bindings omitted.")
    if data["omitted_groups"]:
        lines.append(f"{data['omitted_groups']} further changed groups omitted.")
    return [*lines, *data["limits"]]
