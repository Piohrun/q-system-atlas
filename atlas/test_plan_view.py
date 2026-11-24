"""Human views of the revision-specific test plan; all navigation also works offline."""
from hashlib import sha256
from html import escape

from .test_plan import SIDES

__test__ = False


STATE_LABEL = {
    "reported-hit": "Function entry observed",
    "no-attributed-hit": "No attributable function hit in the supplied evidence",
    "absent": "No named definition at this path",
    "no-run": "No test run attached",
    "ambiguous": "Source binding ambiguous",
    "source-unresolved": "Source binding unresolved",
    "unverified-hit": "Recorded hit could not be attributed to this committed body",
}


def _safe(value):
    from .render import safe_text
    return safe_text(value)


def _h(value):
    return escape(_safe(value))


def _anchor(side, kind, value):
    return "plan-" + side + "-" + kind + "-" + sha256(value.encode("utf-8")).hexdigest()


def _test_label(test):
    parts = [test["label"] or test["id"]]
    if test["status"]:
        parts.append(test["status"])
    elif test["label"] is None:
        parts.append("no verdict supplied")
    return " · ".join(parts)


def _relationship(site):
    if site["kind"] == "consumer":
        target = site["dataset"] + ("." + site["field"] if site["field"] else "")
        label = f'possible {site["role"]} reader of {target}'
        if site["invocation_namespace"]:
            label += " if both names resolve to the same dataset"
    elif site["kind"] == "indirect-caller":
        label = "possible call chain " + " → ".join(
            [site["name"]] + [step["callee"] for step in reversed(site["chain"])])
    else:
        label = "possible caller"
    return f'{label} · {site["scope_kind"]} {site["scope"]}'


def _test_indices(plan):
    return {s: {t["id"]: t for t in plan["runs"][s]["tests"]} for s in SIDES}


def _observations(row, side):
    selection = row[side]
    for t in selection["direct"]:
        yield "Recorded hit", [t], None
    for d in selection["declarations"]:
        yield (f'.qatlas.json · {d["id"]} declared for ' + ", ".join(d["capabilities"]),
               d["executions"] or [d["id"]], None)
    for r in selection["related"]:
        yield f'{r["name"]} · {_relationship(r)}', r["tests"], r
    for r in selection["consumers_without_attribution"]:
        yield f'Check {r["name"]} · {_relationship(r)} · no attributable test for this consumer', [], r
    for u in selection["unresolved_hits"]:
        yield "Unresolved hit · " + u["reason"], [u["id"]], None


def test_plan_text(plan):
    if not plan["bindings"]:
        return []
    index = _test_indices(plan)
    result = ["", "Test plan", "A function-entry hit leaves the tested assertion open. Inspect the cited test before rerunning it."]
    for side in SIDES:
        run = plan["runs"][side]
        result.append(f'{side.title()} {run["revision"][:12]} · {run["binding"] or "no run attached"}')
        result.extend(f'  {s}' for s in run["limitations"] + run["diagnostics"])
    result.extend("  Impact scope · " + s for s in plan["limitations"])
    for row in plan["bindings"]:
        result.append(f'{row["name"]} · {row["path"]}')
        for side in SIDES:
            selection = row[side]
            at = f' · {row["path"]}:{selection["line"]}' if selection["line"] else ""
            result.append(f'  {side.title()} · {STATE_LABEL[selection["state"]]}{at}')
            for reason, ids, site in _observations(row, side):
                location = f' at {site["path"]}:{site["line"]}' if site else ""
                if not ids:
                    result.append(f'    {reason}{location}')
                for test_id in ids:
                    test = index[side][test_id]
                    where = f' · {test["file"]}' if test["file"] else ""
                    result.append(f'    {reason}{location} · {_test_label(test)} · {test_id}{where}')
            result.extend(f'    {limit}' for limit in selection["limitations"])
    return [_safe(line) for line in result]


def test_plan_brief(plan):
    index = _test_indices(plan)
    entries = []
    for row in plan["bindings"]:
        side = "base" if row["head"]["state"] == "absent" else "head"
        selection = row[side]
        direct = selection["direct"]
        declared = [test_id for d in selection["declarations"] for test_id in (d["executions"] or [d["id"]])]
        nearby = sorted({t for r in selection["related"] for t in r["tests"]})
        ids = sorted(set(direct + nearby + declared))
        failing = [t for t in ids if index[side][t]["status"] in {"fail", "error"}]
        test_id = next(iter(failing or direct or nearby or declared), None)
        if test_id:
            test = index[side][test_id]
            reason = "function hit" if test_id in direct else "related source" if test_id in nearby else "capability declaration"
            text = f'{reason} · {_test_label(test)} · {test["file"] or test_id}'
        else:
            text = STATE_LABEL[selection["state"]]
        readers = {(r["path"], r["name"]) for r in selection["consumers_without_attribution"]}
        if readers:
            text += (f' · {len(readers)} possible reader' + ("" if len(readers) == 1 else "s")
                     + " without an attributed test")
        entries.append((not bool(failing), row["name"], row["path"], f'{side} · {row["name"]} · {text}'))
    return [_safe(entry[-1]) for entry in sorted(entries)]


def test_plan_html(plan):
    from .source_browser import citation
    if not plan["bindings"]:
        return ""
    index = _test_indices(plan)
    parts = ['<section id="test-plan"><h2>Test plan</h2>',
             '<p>Choose tests to rerun and inspect their assertions. A recorded function hit shows entry, '
             'and source connections suggest additional tests to investigate.</p>']
    if plan["limitations"]:
        parts.append("<details><summary>Impact scope</summary><ul>")
        parts.extend(f'<li>{_h(s)}</li>' for s in plan["limitations"])
        parts.append("</ul></details>")
    for row in plan["bindings"]:
        parts.append(f'<details><summary>{_h(row["name"])} · {_h(row["path"])} · {STATE_LABEL[row["head"]["state"]]}</summary>')
        parts.append(f'<p><a href="#change-{row["change_index"]}">Open changed definition</a></p>')
        for side in SIDES:
            selection = row[side]
            where = " · " + citation(side, row["path"], selection["line"]) if selection["line"] else ""
            parts.append(f'<h3>{side.title()} · {STATE_LABEL[selection["state"]]}</h3><p>'
                         f'{_h(plan["runs"][side]["revision"][:12])}{where}</p>')
            observations = list(_observations(row, side))
            if observations or selection["limitations"]:
                parts.append("<ul>")
                for reason, ids, site in observations:
                    where = " · " + citation(side, site["path"], site["line"]) if site else ""
                    links = [f'<a href="#{_anchor(side, "test", t)}">{_h(_test_label(index[side][t]))}</a>' for t in ids]
                    tests = " · " + ", ".join(links) if links else ""
                    parts.append(f'<li>{_h(reason)}{where}{tests}</li>')
                parts.extend(f'<li>{_h(limit)}</li>' for limit in selection["limitations"])
                parts.append("</ul>")
        parts.append("</details>")
    for side in SIDES:
        run = plan["runs"][side]
        parts.append(f'<h3>{side.title()} test evidence</h3><p>{_h(run["binding"] or "No run attached")} · '
                     f'{_h(run["revision"][:12])}</p>')
        if run["limitations"] or run["diagnostics"]:
            parts.append("<ul>")
            parts.extend(f'<li>{_h(t)}</li>' for t in run["limitations"] + run["diagnostics"])
            parts.append("</ul>")
        if run["tests"]:
            parts.append("<ul>")
            for test in run["tests"]:
                label = _h(_test_label(test))
                parts.append(f'<li id="{_anchor(side, "test", test["id"])}">{label} · <code>{_h(test["id"])}</code>')
                if test["file"]:
                    parts.append(f' · <a href="#{_anchor(side, "file", test["file"])}">{_h(test["file"])}</a>')
                parts.append("</li>")
            parts.append("</ul>")
        for path, file in run["files"].items():
            parts.append(f'<details id="{_anchor(side,"file",path)}"><summary>{_h(path)} · {side} test source</summary>')
            if file["state"] == "unavailable":
                parts.append('<p>Readable test source is unavailable at this revision.</p>')
            else:
                parts.append('<p>' + citation(side, path, 1) + f' · {_h(run["revision"][:12])}</p>')
                if file["source"]:
                    parts.append(f'<pre class="listing">{_h(file["source"])}</pre>')
                if file["state"] == "excerpt":
                    parts.append('<p>The report reached its source excerpt limit. Inspect the full file at this revision.</p>')
            parts.append("</details>")
    return "".join(parts) + "</section>"
