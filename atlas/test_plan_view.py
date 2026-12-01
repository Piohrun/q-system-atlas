"""Human views of the revision-specific test plan; all navigation also works offline."""
from hashlib import sha256
from html import escape

from .evidence import VERIFIED_RESQ_BINDINGS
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


def _clip(text, limit):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def test_detail_summary(test, max_len=140):
    if failures := test.get("failure_details"):
        first = failures[0]
        head = f'{first["assertion"]} #{first["ordinal"]}'
        if first.get("summary"):
            head += ": " + first["summary"].splitlines()[0]
        if len(failures) > 1:
            head += f" (+{len(failures) - 1} more)"
        return _clip(head, max_len)
    if err := test.get("error_detail"):
        sig = err.get("signal") or "unknown"
        phase = f' ({err["phase"]})' if err.get("phase") and err["phase"] != "test" else ""
        loc = ""
        for frame in err.get("frames", ()):
            if frame.get("file"):
                loc = f'{frame["file"]}:{frame["line"]}' if frame.get("line") else frame["file"]
                if frame.get("function"):
                    loc += f' in {frame["function"]}'
                break
            if frame.get("function"):
                loc = frame["function"]
                break
        return _clip(f'error {sig}{phase}' + (f' at {loc}' if loc else ""), max_len)
    if reason := test.get("skip_reason"):
        return _clip(f"skip: {reason}", max_len)
    return ""


def test_detail_text(test, indent="      "):
    lines = []
    for item in test.get("failure_details", ()):
        summary = item.get("summary", "").splitlines()
        head = f'{indent}Failure #{item["ordinal"]} ({item["assertion"]})'
        if summary and summary[0]:
            head += f': {summary[0]}'
        lines.append(head)
        for extra in summary[1:4]:
            if extra.strip():
                lines.append(f'{indent}  {extra}')
        if "expected" in item or "actual" in item:
            exp_t = f' ({item["expected_type"]})' if item.get("expected_type") else ""
            act_t = f' ({item["actual_type"]})' if item.get("actual_type") else ""
            if "expected" in item:
                lines.append(f'{indent}  Expected{exp_t}: {_clip(item["expected"], 200)}')
            if "actual" in item:
                lines.append(f'{indent}  Actual{act_t}: {_clip(item["actual"], 200)}')
        if item.get("diff"):
            diff_lines = item["diff"].splitlines()
            lines.append(f'{indent}  Diff:')
            for row in diff_lines[:12]:
                lines.append(f'{indent}    {row}')
            if len(diff_lines) > 12:
                lines.append(f'{indent}    … {len(diff_lines) - 12} more diff lines')
    if err := test.get("error_detail"):
        phase = f' during {err["phase"]}' if err.get("phase") else ""
        where = f' · {err["file"]}' if err.get("file") else ""
        lines.append(f'{indent}Error signal {err.get("signal") or "unknown"}{phase}{where}')
        frames = err.get("frames", ())
        for frame in frames[:12]:
            idx = f'[{frame["index"]}] ' if "index" in frame else ""
            loc = (f'{frame["file"]}:{frame["line"]}' if frame.get("file") and frame.get("line")
                   else frame.get("file", ""))
            code = frame.get("code", "").splitlines()[0] if frame.get("code") else ""
            body = " · ".join(part for part in (loc, frame.get("function", ""), code) if part)
            lines.append(f'{indent}  {idx}{body or "(frame)"}')
        if len(frames) > 12:
            lines.append(f'{indent}  … {len(frames) - 12} more stack frames')
        omitted = []
        if err.get("omitted_runner_frames"):
            omitted.append(f'{err["omitted_runner_frames"]} runner')
        if err.get("omitted_middle_frames"):
            omitted.append(f'{err["omitted_middle_frames"]} middle')
        if err.get("frames_omitted"):
            omitted.append(f'{err["frames_omitted"]} over cap')
        if omitted:
            lines.append(f'{indent}  Omitted frames: {", ".join(omitted)}')
    if reason := test.get("skip_reason"):
        lines.append(f'{indent}Skip reason · {reason}')
    return [_safe(line) for line in lines]


def test_detail_html(test, side, *, verified=False):
    from .source_browser import citation

    chunks = []
    if failures := test.get("failure_details"):
        items = []
        for item in failures:
            head = f'<strong>{_h(item["assertion"])}</strong> <span class="muted">#{item["ordinal"]}</span>'
            if item.get("summary"):
                head += f' · {_h(item["summary"])}'
            body = [f'<p>{head}</p>']
            if "expected" in item or "actual" in item:
                meta = []
                if "expected" in item:
                    exp_t = f' <span class="muted">({_h(item["expected_type"])})</span>' if item.get("expected_type") else ""
                    meta.append(f'Expected{exp_t}: <code>{_h(item["expected"])}</code>')
                if "actual" in item:
                    act_t = f' <span class="muted">({_h(item["actual_type"])})</span>' if item.get("actual_type") else ""
                    meta.append(f'Actual{act_t}: <code>{_h(item["actual"])}</code>')
                body.append('<p class="meta">' + " · ".join(meta) + '</p>')
            if item.get("diff"):
                body.append(f'<details><summary>Assertion diff</summary><pre class="listing">{_h(item["diff"])}</pre></details>')
            items.append("<li>" + "".join(body) + "</li>")
        chunks.append('<ul class="failure-details">' + "".join(items) + '</ul>')
    if err := test.get("error_detail"):
        sig = f'<code>{_h(err.get("signal") or "unknown")}</code>'
        phase = f' <span class="muted">during {_h(err["phase"])}</span>' if err.get("phase") else ""
        where = ""
        if err.get("file"):
            link = citation(side, err["file"], 1, label=err["file"]) if verified else _h(err["file"])
            where = f' · <span class="loc">{link}</span>'
        parts = [f'<p><strong>Error signal</strong> {sig}{phase}{where}</p>']
        if frames := err.get("frames"):
            rows = []
            for frame in frames:
                pieces = []
                if "index" in frame:
                    pieces.append(f'<code>[{frame["index"]}]</code>')
                if frame.get("file"):
                    if verified and frame.get("line"):
                        pieces.append(citation(side, frame["file"], frame["line"]))
                    elif verified:
                        pieces.append(citation(side, frame["file"], 1, label=frame["file"]))
                    else:
                        loc = f'{frame["file"]}:{frame["line"]}' if frame.get("line") else frame["file"]
                        pieces.append(f'<span class="loc">{_h(loc)}</span>')
                elif frame.get("line"):
                    pieces.append(f'<span class="loc">line {frame["line"]}</span>')
                if frame.get("function"):
                    pieces.append(f'<code>{_h(frame["function"])}</code>')
                row = " · ".join(pieces) if pieces else '<span class="muted">(frame)</span>'
                if frame.get("code"):
                    row += f'<pre class="listing">{_h(frame["code"])}</pre>'
                rows.append(f'<li>{row}</li>')
            count = f'{len(frames)} frame' + ("" if len(frames) == 1 else "s")
            parts.append(f'<details open><summary>Backtrace · {count}</summary><ul class="backtrace">'
                         + "".join(rows) + '</ul></details>')
        omitted = []
        if err.get("omitted_runner_frames"):
            omitted.append(f'{err["omitted_runner_frames"]} runner')
        if err.get("omitted_middle_frames"):
            omitted.append(f'{err["omitted_middle_frames"]} middle')
        if err.get("frames_omitted"):
            omitted.append(f'{err["frames_omitted"]} over cap')
        if omitted:
            parts.append(f'<p class="hint">Omitted frames: {_h(", ".join(omitted))}.</p>')
        chunks.append('<div class="error-detail">' + "".join(parts) + '</div>')
    if reason := test.get("skip_reason"):
        chunks.append(f'<p class="hint"><strong>Skip reason</strong> · {_h(reason)}</p>')
    return '<div class="test-detail">' + "".join(chunks) + '</div>' if chunks else ""


def _case_summary(test):
    evidence = test.get("case_source")
    if not evidence:
        return ""
    count = evidence.get("reported_assertions")
    parts = []
    if count is not None:
        parts.append("1 assertion recorded" if count == 1 else f"{count} assertions recorded")
    if evidence["state"] == "candidate":
        point = evidence["declaration"]
        n = len(evidence["assertions"])
        parts.append(f'declaration {test["file"]}:{point["line"]}:{point["column"]}')
        parts.append(f"{n} assertion source candidates" if n != 1 else "1 assertion source candidate")
    else:
        parts.append("case source withheld · " + evidence["reason"])
    return " · ".join(parts)


def _case_html(test, side):
    from .source_browser import citation

    evidence = test.get("case_source")
    if not evidence:
        return ""
    count = evidence.get("reported_assertions")
    label = ""
    if count is not None:
        quantity = "one assertion" if count == 1 else f"{count} assertions"
        label = f"<p>resQ recorded {quantity} for this execution.</p>"
    if evidence["state"] != "candidate":
        return label + "<p>Case source withheld · " + _h(evidence["reason"]) + "</p>"
    decl = evidence["declaration"]
    path = test["file"]
    label += "<p>Case declaration candidate · " + citation(side,path,decl["line"],column=decl["column"]) + (
        f' · {_h(evidence["basis"])} · <code>{_h(decl["constructor"])}</code></p>')
    if evidence["assertions"]:
        label += "<details><summary>Assertion source candidates</summary><p>The run supplies a case count. "
        label += "Individual lines below are possible assertion sites in the committed body.</p><ul>"
        for item in evidence["assertions"]:
            contexts = "".join(" · " + _h(c) for c in item["context"])
            src = _h(item["expression"]) + (" …" if item["excerpt_truncated"] else "")
            label += "<li>" + citation(side,path,item["line"],column=item["column"]) + contexts + f' · <code>{src}</code></li>'
        label += "</ul></details>"
    elif not evidence["assertions_truncated"]:
        label += "<p>No supported direct assertion syntax was identified in this body. Inspect helpers and hooks.</p>"
    if evidence["assertions_truncated"]:
        label += "<p>Additional assertion candidates exceeded the case or report budget.</p>"
    return label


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
                    result.extend(test_detail_text(test, indent="      "))
                    case = _case_summary(test)
                    if case:
                        result.append("      " + case)
                        for assertion in test["case_source"].get("assertions", []):
                            result.append(f'      Possible assertion at {test["file"]}:{assertion["line"]}:{assertion["column"]} · {assertion["expression"]}')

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
            if detail := test_detail_summary(test, max_len=100):
                text += " · " + detail
            if case := _case_summary(test):
                text += " · " + case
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
            verified = run.get("revision_binding") in VERIFIED_RESQ_BINDINGS
            parts.append("<ul>")
            for test in run["tests"]:
                label = _h(_test_label(test))
                parts.append(f'<li id="{_anchor(side, "test", test["id"])}">{label} · <code>{_h(test["id"])}</code>')
                if test["file"]:
                    parts.append(f' · <a href="#{_anchor(side, "file", test["file"])}">{_h(test["file"])}</a>')
                parts.append(test_detail_html(test, side, verified=verified) + _case_html(test, side) + "</li>")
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
