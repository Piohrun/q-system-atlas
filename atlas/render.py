"""Local review documents built entirely from a single Atlas review payload."""

from collections import defaultdict
from html import escape
import json

from .deployment import change_description
from .startup import render_startup_html, render_startup_text
from .guarded import change_lines as guarded_change_lines
from .query_compare import render_queries_html, render_queries_text
from .evidence import VERIFIED_RESQ_BINDINGS, hit_match, revision_binding_kind
from .text_edits import function_edits, source_lines as _source_lines, token_jump
from .profiles import profile_html, profile_lines


SIDES = ("base", "head")
from .timers import LABELS as TIMER_LABELS

LABELS = {
    **TIMER_LABELS,
    "write-table-by-name": "Possible write to named table",
    "version-dependent-join-write": "Possible in-place join to named table on supporting q versions",
    "q-join-application": "Standard q join application",
    "dotted-column-candidate": "Possible base field of a dotted qSQL selector",
    "qsql-namespace-value": "Namespace value used in qSQL",
    "write-column-by-name": "Possible write to named column",
    "replace-binding-by-name": "Possible replacement of named binding",
    "read-table-name": "Table read in source",
    "read-column-name": "Possible column input",
    "read-table-binding": "Table input through a binding",
    "index-table-binding": "Table index if the declared table is still bound",
    "file-read": "Read of a literal file or directory",
    "file-write": "Write to a literal file or directory",
    "filter-column-name": "Possible filter column",
    "group-column-name": "Possible grouping column",
    "update-table-value": "Update of table value",
    "column-map-candidate": "Possible column mapping",
    "call-candidate": "Possible function call",
    "value-attribute-candidate": "Possible attribute on a value field",
    "unresolved-computed-application": "Call or indexing through a computed value",
    "application-candidate": "Possible application",
    "iterator-application-candidate": "Possible application through a q iterator",
    "function-reference": "Function used as a value",
    "projection-candidate": "Possible function projection",
    "possible-async-ipc": "Possible asynchronous IPC send",
    "unresolved-application": "No indexed function (possible external code, runtime binding or data)",
    "unresolved-application-other-process": "Matching functions appear only in other declared processes",
    "unresolved-system-namespace-application": "q system namespace application with an unverified runtime binding",
    "unresolved-apply-or-index": "Function call or indexing",
    "unresolved-peer": "Unknown IPC peer",
    "unresolved-qsql-operator": "Unqualified qSQL operator",
    "unresolved-conditional-binding": "Conditional startup assignment",
    "unresolved-functional-columns": "Computed qSQL columns",
    "unresolved-update-target": "Update target depends on binding",
    "unresolved-table-input": "Table input depends on binding",
    "unresolved-get": "Computed lookup",
    "unresolved-value": "Dynamic value",
}


def fact_label(kind):
    return LABELS.get(kind, kind.replace("-", " ").capitalize())


# A lambda applied where it is written needs no qualifier. The others do not establish that the site ran.
LAMBDA_SCOPES = {
    "protected": " (inside a protected evaluation)",
    "error-handler": " (inside an error handler, which runs when the protected expression signals)",
    "nested": " (inside a nested function; the source does not show where that function is applied)",
}


def effect_label(site):
    label = fact_label(site["kind"])
    if disk := site.get("file_operand"):
        label += " (" + disk["operation"] + (", table literal" if disk.get("input_form") == "table literal" else "") + ")"
    return label


def site_label(site):
    label = effect_label(site)
    if site.get("resolution") == "qsql-column-or-binding":
        label += " (input columns, locals and the invocation namespace determine lookup)"
    if site.get("guards"):
        label += " when " + " and ".join(g["expression"] for g in site["guards"])
    if site.get("phase") == "projection-construction":
        label += " at projection construction"
    if scope := LAMBDA_SCOPES.get(site.get("lambda_scope")):
        label += scope
    if site.get("other_definitions"):
        places = [d["path"] + " (" + ", ".join(d["processes"]) + ")" for d in site["other_definitions"]]
        label += " · " + ", ".join(places)
    return label


def safe_text(value):
    """Keep terminal escapes and text direction controls visible in review data."""
    value = str(value)
    if value.isprintable() or value.replace("\t", "").replace("\n", "").isprintable():
        return value
    return "".join(
        char if char.isprintable() or char in "\t\n" else ascii(char)[1:-1]
        for char in value
    )


def _h(value):
    return escape(safe_text(value), quote=True)


def _location(path, line):
    return f"{path}:{line}" if line else path


def _count(number, singular, plural=None):
    return f"{number} {singular if number == 1 else plural or singular + 's'}"


def _dec(line):
    return f'<code>{_h(line)}</code>'


def _section_title(title, anchor):
    return f'<h2 id="{anchor}">{title}</h2>'


def _list(items):
    return '<ul>' + "".join(f"<li>{item}</li>" for item in items) + "</ul>"


def _refs(change):
    return [("Capabilities", change.get("capabilities", [])), ("Processes", change.get("processes", []))]


class _Index:
    def __init__(self, review):
        self.lines = {}
        self.symbol_lines = {}
        clipped = set()
        end_columns = {}
        self.table_id = {}
        self.fact_table = {}
        self.test_refs = defaultdict(list)
        self.mutations = defaultdict(list)
        for side, run in review.get("mutation", {}).items():
            for row in run["rows"]:
                if "change_index" in row:
                    self.mutations[row["change_index"]].append((side, row))
        self.test_bindings = {}
        self.observations = defaultdict(list)
        self.excerpts = {}
        for obs in review.get("observations", []):
            self.observations[(obs["path"], obs["name"])].append(obs)
        for i, change in enumerate(review["changes"]):
            for side in SIDES:
                definition = change.get(side)
                if definition:
                    for line in range(definition["line"], definition["end_line"] + 1):
                        key = side, definition["path"], line
                        anchor = f"change-{i}-{side}-L{line}"
                        if key in self.lines or (line == definition["line"] and definition.get("column", 1) > 1):
                            clipped.add(key)
                        if line == definition["end_line"] and "end_column" in definition:
                            end_columns[key] = definition["end_column"]
                        self.lines.setdefault(key, anchor)
                        self.symbol_lines[key + (change["name"],)] = anchor
        for site in review.get("source_sites", []):
            key = site["side"], site["path"], site["line"]
            has_neighbour = key in end_columns and site["source"].encode("utf-8")[end_columns[key] - 1:].strip(b"; \t\r")
            if key not in self.lines or key in clipped or has_neighbour:
                self.lines[key] = f"site-{len(self.excerpts)}"
                self.excerpts[key] = site["source"]
        for i, table in enumerate(review.get("tables", [])):
            self.table_id[table["name"]] = f"table-{i}"
            for site in table["sites"]:
                key = site["side"], site["path"], site["line"], site["kind"], site["target"]
                self.fact_table[key] = table["name"]
        for side in SIDES:
            evidence = review.get("evidence", {}).get(side)
            self.test_bindings[side] = revision_binding_kind(evidence)
            for test in evidence.get("tests", []) if evidence else []:
                for name in set(test["functions"]):
                    self.test_refs[side, name].append(test)


def _where(index, side, path, line, column=None, owner=None):
    from .source_browser import available_link
    label = _h(_location(path, line))
    if column:
        label += f":{_h(column)}"
    source = available_link(side, path, line, column)
    if source:
        return f'<a class="loc" href="{_h(source)}">{label}</a>'
    anchor = index.symbol_lines.get((side, path, line, owner)) or index.lines.get((side, path, line))
    return f'<a class="loc" href="#{anchor}">{label}</a>' if anchor else f'<span class="loc">{label}</span>'


def changed_offsets(edits, side, definition):
    if not definition or edits["coarse"]:
        return set()
    first = definition["line"]
    return {n-first for pair in edits["regions"] if side in pair
            for n in range(pair[side]["line"],pair[side]["end_line"]+1)}


def _source_panels(change, i):
    old, new = (_source_lines(change.get(s)) for s in SIDES)
    edits = change.get("source_edits") or function_edits(change.get("base"),change.get("head"))
    from .source_browser import available_link
    from .resq_sites import annotations
    panels = []
    for side, lines in (("base", old), ("head", new)):
        definition = change.get(side)
        if not definition:
            continue
        readings = annotations(change, side)
        source = []
        altered = changed_offsets(edits,side,definition)
        executable = edits.get("executable", {})
        jump = token_jump(executable, side)
        token_anchor = f"change-{i}-{side}-token"
        for offset, line in enumerate(lines):
            n = definition["line"] + offset
            anchor = f"change-{i}-{side}-L{n}"
            tone = ' difference' if offset in altered else ''
            code = _h(line)
            if jump and n == jump[1]["line"]:
                point = jump[1]
                first_column = definition["column"] if offset == 0 else 1
                raw = line.encode("utf-8")
                start = point["column"] - first_column
                end = point["end_column"] - first_column if n == point["end_line"] else len(raw)
                code = (_h(raw[:start].decode()) + f'<mark id="{token_anchor}" title="{_h(jump[0])}">'
                        + _h(raw[start:end].decode()) + '</mark>' + _h(raw[end:].decode()))
            source.append(
                f'<span id="{anchor}" class="code-line{tone}"><a href="#{anchor}" '
                f'aria-label="{side.title()} line {n}" class="ln">{n}</a>'
                f'<code>{code}</code>{"".join(readings.get(n, ()))}</span>'
            )
        locations = [pair[side] for pair in edits["regions"] if side in pair]
        jumps = []
        for point in locations[:6]:
            first, last = point["line"], point["end_line"]
            label = f"Line {first}" if first == last else f"Lines {first}–{last}"
            if "column" in point:
                label += f', column {point["column"]}'
            href = available_link(side, definition["path"], first, point.get("column")) or f"#change-{i}-{side}-L{first}"
            jumps.append(f'<a href="{_h(href)}">{label}</a>')
        lead = ""
        if jumps:
            extra = f' · {len(locations)-6} more regions' if len(locations)>6 else ""
            lead = '<p class="locations">' + " · ".join(jumps) + extra + '</p>'
        if edits["coarse"]:
            lead += '<p>Large changed region. Some lines inside it may be identical.</p>'
        if jump:
            label, point = jump
            line, column = point["line"], point["column"]
            href = available_link(side, definition["path"], line, column) or f"#{token_anchor}"
            lead = f'<p><a href="{_h(href)}">{_h(label.capitalize())} · line {line}, column {column}</a></p>' + lead
        elif executable.get("status") == "same-syntax":
            lead += '<p>Both revisions have the same indexed q syntax in this definition.</p>'
        elif executable.get("reason"):
            lead += f'<p>{_h(executable["reason"])}</p>'
        panels.append(f'<section class="source {side}"><h4>{side.title()} <span>{_h(definition["path"])}</span></h4>{lead}'
                      f'<div class="listing" tabindex="0" aria-label="{side.title()} source">{"".join(source)}</div></section>')
    if not panels:
        return ""
    legend = ('<p>resQ counts apply to the marked statement or branch outcome on a changed line. '
              'Lines without a reading have unknown coverage here.</p>' if change.get("changed_line_coverage") else "")
    return '<details class="source-toggle"><summary>Compare source</summary>' + legend + '<div class="panels">' + "".join(panels) + '</div></details>'


def _effects(change, index):
    groups = []
    for key, side, marker in (("added", "head", "+"), ("removed", "base", "−")):
        definition = change.get(side)
        for fact in change.get(key, []):
            path = definition["path"] if definition else change["path"]
            target = _dec(fact["target"])
            table = index.fact_table.get((side, path, fact["line"], fact["kind"], fact["target"]))
            if table is not None:
                target = f'<a href="#{index.table_id[table]}">{target}</a>'
            groups.append(
                f'<li class="effect {side}"><span class="effect-badge"><b aria-hidden="true">{marker}</b> '
                f'{key.title()}</span><span>{_h(effect_label(fact))} {target}</span>'
                f'{_where(index, side, path, fact["line"], fact["column"], change["name"])}</li>'
            )
    if groups:
        return '<ul class="effects">' + "".join(groups) + '</ul>'
    if change["status"] == "uncertain":
        return '<p class="hint">Source coverage is incomplete for this comparison.</p>'
    return '<p class="hint">The compared definitions have no added or removed effects among the supported rules.</p>'


def _new_writes(change):
    if change["status"] == "uncertain":
        return []
    # A second use of an existing write target is an added site, not a newly possible outcome.
    before = {(f["kind"], f["target"]) for f in (change.get("base") or {}).get("facts", [])}
    fresh = {(f["kind"], f["target"]) for f in change["added"]} - before
    columns = sorted(t for k, t in fresh if k == "write-column-by-name")
    tables = sorted(t for k, t in fresh if k == "write-table-by-name" and not any(
        col.rpartition(".")[0] == t for col in columns))
    return tables + columns


def _headline(change, html=False):
    targets = _new_writes(change)
    if not targets:
        return ""
    fmt = _dec if html else str
    verb = "can write to"
    previous = change.get("base")
    # Unknown update targets may already have written to the same table.
    if previous and not any(f["kind"].startswith("unresolved-") for f in previous["facts"]):
        verb = "has a new explicit write to"
    return f'{fmt(change["name"])} {verb} {", ".join(fmt(t) for t in targets)} by name.'


def _matched(index, change, side):
    definition = change.get(side)
    if not definition or definition.get("reassigned_in_file"):
        return []
    matches = []
    for test in index.test_refs.get((side, change["name"]), []):
        paths = test.get("locations", {}).get(change["name"], [])
        if hit_match(index.test_bindings[side], definition, paths):
            matches.append(test)
    return matches


def _measurements(obs):
    base, head = obs.get("base") or {}, obs.get("head") or {}
    for key in sorted(base.keys() | head.keys()):
        values = [json.dumps(d[key], ensure_ascii=False, sort_keys=True) if key in d else "Unobserved"
                  for d in (base, head)]
        yield key, *values


def _observation_lines(obs):
    for key, base, head in _measurements(obs):
        if obs.get("pairing") == "input identity mismatch":
            yield f'    {key} · Base {base} · Head {head}'
        else:
            yield f'    {key}  {base} → {head}'


def _observation_html(obs):
    rows = ''.join(f'<tr><th scope="row">{_h(k)}</th><td>{_dec(a)}</td><td>{_dec(b)}</td></tr>'
                   for k, a, b in _measurements(obs))
    return (f'<section class="observation"><h4>Observed in scenario · {_h(obs["scenario"])}</h4>'
            '<div class="scroll"><table><thead><tr><th>Measurement</th><th>Base</th><th>Head</th></tr>'
            f'</thead><tbody>{rows}</tbody></table></div>'
            f'<p class="hint">Source blobs matched. {_h(obs.get("pairing", "matched by scenario name").capitalize())}.</p></section>')


def _standalone_observations(review, index):
    listed = {(c["path"], c["name"]) for c in review["changes"]}
    return [o for key, rows in index.observations.items() if key not in listed for o in rows]


def _construction_lines(definition):
    projection = definition.get("projection") or {}
    if projection.get("target"):
        yield (f'Captures {projection["target"]} from {definition["path"]}:{projection["target_line"]}:'
               f'{projection["target_column"]} with remaining arguments ' + ", ".join(projection["remaining"]))
    for arg in definition.get("construction_inputs", []):
        yield f'Startup input {arg["parameter"]} ← {arg["expression"]} [{definition["path"]}:{arg["line"]}:{arg["column"]}]'
        for fact in arg["facts"]:
            matches = ", ".join(f'{d["path"]}:{d["line"]}' for d in fact.get("candidates", []))
            yield f'{site_label(fact)} {fact["target"]}' + (f' · candidate source {matches}' if matches else "")


def _change_html(change, i, index, investigation=None):
    details = [f'<article class="change" id="change-{i}"><header class="change-head">'
               f'<span class="status">{_h(change["status"])}</span><h3>{_dec(change["name"])}</h3></header>']
    locations = []
    for side in SIDES:
        d = change.get(side)
        if d:
            locations.append(f'{side.title()} {_where(index, side, d["path"], d["line"], d.get("column"), change["name"])}')
    details.append('<p class="locations">' + ' <span aria-hidden="true">·</span> '.join(locations) + '</p>')
    for label, values in _refs(change):
        if values:
            details.append(f'<p class="meta"><strong>{label}</strong> {_h(", ".join(values))}</p>')
    if groups := change.get("matching_source"):
        links = [f'<a href="#clone-change-{r["group"]}">{_h(r["label"])} (group {r["group"]+1})</a>' for r in groups]
        details.append('<p>Inspect matching source · ' + " · ".join(links) + '</p>')
    if change.get("basis"):
        details.append(f'<p class="meta">{_h(change["basis"])}</p>')
    headline = _headline(change, html=True)
    if headline:
        details.append(f'<p class="headline">{headline}</p>')
    for side, statements in change.get("runtime_bindings", {}).items():
        for stmt in statements:
            details.append(f'<p>{_h(side.title())} runtime assignment · {_h(stmt["path"])}:{stmt["line"]}</p>'
                           f'<pre>{_h(stmt["source"])}</pre>')
    for side in SIDES:
        rows = list(_construction_lines(change.get(side) or {}))
        if rows:
            details.append('<details class="context"><summary>' + side.title() + ' projection construction</summary>' +
                           _list(_h(row) for row in rows) + '</details>')
    from .return_keys import delta_labels, evidence_lines as return_key_lines
    results = [_h(label) for label in delta_labels(change.get("return_key_changes"))]
    for side in SIDES:
        for label, points in return_key_lines(change.get(side)):
            refs = [f'{_h(p["label"])} {_where(index, side, p["path"], p["line"], p["column"], p["name"])}' for p in points]
            results.append(_h(side.title() + " · " + label) + (" · " + " · ".join(refs) if refs else ""))
    if results:
        details.append('<details class="context"><summary>Returned dictionary keys and possible caller uses</summary>'
                       '<p>Each mapping belongs to a particular return site. Execution and the value received by a caller require a capture.</p>'
                       + _list(results) + '</details>')
    from .amend import SCOPE as amend_scope, summary as amend_summary
    amend_rows = []
    for side in SIDES:
        for site in (change.get(side) or {}).get("amend_sites", []):
            ref = _where(index, side, change["path"], site["line"], site["column"], change["name"])
            if col := site.get("field_candidate", {}).get("declaration"):
                ref += " · column declaration " + _where(index, side, change["path"], col["line"], col["column"])
            amend_rows.append(_h(side.title() + " · " + amend_summary(site)) + " · " + ref)
    if amend_rows:
        details.append('<details class="context"><summary>Amend and indexed assignment</summary><p>'
                       + _h(amend_scope) + '</p>' + _list(amend_rows) + '</details>')
    details.append(_effects(change, index))
    details.extend(_observation_html(obs) for obs in index.observations[(change["path"], change["name"])])
    if change.get("callers"):
        sites = []
        for caller in change["callers"]:
            side = caller.get("side", "head" if change.get("head") else "base")
            sites.append(f'{_dec(caller["name"])} <span class="muted">{_h(side.title())}</span> '
                         f'{_where(index, side, caller["path"], caller["line"], owner=caller["name"])}')
        details.append('<details class="context"><summary>Possible callers · ' + str(len(sites)) +
                       '</summary>' + _list(sites) + '</details>')
    matches = []
    from .test_plan_view import test_detail_summary
    for side in SIDES:
        for test in _matched(index, change, side):
            detail = test_detail_summary(test, max_len=120)
            note = f' · <span class="hint">{_h(detail)}</span>' if detail else ""
            matches.append(f'{side.title()} · {_h(test["label"])} <strong>{_h(test["status"])}</strong> '
                           f'<span class="loc">{_h(test["id"])}</span>{note}')
    if matches:
        details.append('<details class="context" open><summary>Tests with attributed function hits</summary>' +
                       _list(matches) + '</details>')
    if any(change.get(s) and (change[s].get("reassigned_in_file") or change[s].get("conditionally_reassigned")) for s in SIDES):
        details.append('<p class="hint">The same file also assigns another value to this name. Path-level test hits cannot select this body.</p>')
    elif any(change.get(s) and change[s].get("ambiguous") for s in SIDES):
        details.append('<p class="hint">Multiple definitions share this name. Only file-specific hits can be attributed here.</p>')
    if investigation is not None:
        from .investigation import render_investigation
        details.append(render_investigation(investigation))
    if survivors := index.mutations.get(i):
        from .resq_quality import mutation_cards
        details.append('<details class="context" open><summary>Surviving mutants · ' + str(len(survivors))
                       + '</summary>' + mutation_cards(survivors, index) + '</details>')
    details.extend([_source_panels(change, i), '</article>'])
    return "".join(details)


def _table_sites(table):
    head = [s for s in table["sites"] if s["side"] == "head"]
    return ("head", head) if head else ("base", [s for s in table["sites"] if s["side"] == "base"])


def _tables_html(review, index):
    tables = review.get("tables", [])
    chunks = [_section_title("Table access", "tables")]
    if not tables:
        return "".join(chunks) + '<p class="empty">No table access identified by the supported rules.</p>'
    chunks.append('<p class="hint">Recognized source sites for named tables. Open a table to inspect its readers and possible writers.</p>')
    if any(not t["name"].startswith(".") and any(f["kind"] in {"write-table-by-name", "version-dependent-join-write"} for f in t["sites"]) for t in tables):
        chunks.append('<p class="hint">Unqualified symbol targets depend on the active q namespace at invocation. '
                      'Matching spellings can refer to different tables.</p>')
    for table in tables:
        side, sites = _table_sites(table)
        rows = [f'{_h(fact_label(s["kind"]))} {_dec(s["target"])} <span class="muted">in</span> {_dec(s["name"])} '
                + _where(index, side, s["path"], s["line"], owner=s["name"]) for s in sites]
        chunks.append(f'<details class="table-record"><summary>{_dec(table["name"])} '
                      f'<span>{side.title()} · {_count(len(rows), "site")}</span></summary>'
                      f'<div id="{index.table_id[table["name"]]}">{_list(rows)}</div></details>')
    return "".join(chunks)


def _artifact_lines(review):
    names = {"resq_report": "resQ results", "resq_coverage": "resQ coverage", "junit": "JUnit",
             "state": "Scenario state", "trace": "Runtime trace"}
    lines = []
    for side in SIDES:
        for role, receipt in sorted(review.get("artifacts", {}).get(side, {}).items()):
            lines.append(f'{side.title()} · {names.get(role, role)} · {receipt["bytes"]} bytes · SHA-256 {receipt["sha256"]}')
    return lines


def _evidence_html(review):
    from .test_plan_view import test_detail_html
    chunks = [_section_title("Test evidence", "evidence")]
    verdicts = review.get("verdict_changes", [])
    if verdicts:
        chunks.append("<h3>Changed test outcomes</h3>" + _list(
            f'{_h(v["label"])} · {_h(v["base"] or "unobserved")} → {_h(v["head"] or "unobserved")}' for v in verdicts))
    if not any(review.get("evidence", {}).values()):
        return "".join(chunks) + '<p class="empty">No test run was attached to either revision.</p>'
    for side in SIDES:
        run = review["evidence"].get(side)
        chunks.append(f'<section class="run"><h3>{side.title()} run</h3>')
        if run is None:
            chunks.append('<p class="hint">No test run attached.</p></section>')
            continue
        chunks.append(f'<p>{_h(run["binding"])}</p>')
        tests = run["tests"]
        if tests:
            verified = revision_binding_kind(run) in VERIFIED_RESQ_BINDINGS
            rows = [f'<tr><td>{_h(t["label"])}<small class="loc">{_h(t["id"])}</small>'
                    f'{test_detail_html(t, side, verified=verified)}</td>'
                    f'<td>{_h(t["status"])}</td><td>{_h(", ".join(t["functions"])) or "—"}</td></tr>' for t in tests]
            opened = " open" if any(t.get("status") in {"fail", "error"} for t in tests) else ""
            chunks.append(f'<details{opened}><summary>{_count(len(tests), "test result")}</summary>'
                          '<div class="scroll"><table><thead><tr><th>Test</th><th>Result</th><th>Function hits reported by the run</th>'
                          '</tr></thead><tbody>' + "".join(rows) + '</tbody></table></div></details>')
        else:
            chunks.append('<p class="hint">This artifact contains no test results.</p>')
        for key, label in (("diagnostics", "Run diagnostics"), ("limitations", "Evidence limitations")):
            if run[key]:
                chunks.append(f'<h4>{label}</h4>' + _list(_h(x) for x in run[key]))
        chunks.append('</section>')
    return "".join(chunks)


def _resolution_lines(review):
    def describe(side):
        if side is None:
            return "No recognized application at this target"
        if side["candidates"]:
            return ", ".join(side["candidates"])
        return fact_label(side["gap"]) if side["gap"] else "No source match"

    for row in review.get("resolution_changes", []):
        site = (row["head"] or row["base"])["sites"][0]
        yield (f'{row["caller"]} ({row["path"]}:{site["line"]}) · {row["target"]} · '
               f'{describe(row["base"])} → {describe(row["head"])}')


def _changed_files_html(review):
    files = review.get("changed_files", [])
    if not files:
        return ""
    rows = _list(f'{_h(f["status"].capitalize())} · {_dec(f["path"])}' for f in files)
    moves = _list(f'{_dec(m["name"])} · {_h(m["base_path"])} → {_h(m["head_path"])}'
                  for m in review.get("source_moves", [])) if review.get("source_moves") else ""
    if moves:
        moves = "<p>Possible source moves with matching names and syntax</p>" + moves
    return f'<details class="context"><summary>{_count(len(files), "changed q file")}</summary>{rows}{moves}</details>'


def _source_sites_html(index):
    if not index.excerpts:
        return ""
    pieces = [_section_title("Referenced source", "referenced-source")]
    files = defaultdict(list)
    for (side, path, line), source in index.excerpts.items():
        files[side, path].append((line, source))
    for (side, path), rows in sorted(files.items()):
        pieces.append(f'<details class="context"><summary>{side.title()} · {_dec(path)}</summary>'
                      '<div class="listing" tabindex="0" aria-label="Referenced source lines">')
        for line, source in sorted(rows):
            anchor = index.lines[side, path, line]
            pieces.append(f'<span id="{anchor}" class="code-line"><a href="#{anchor}" class="ln" '
                          f'aria-label="{side.title()} line {line}">{line}</a><code>{_h(source)}</code></span>')
        pieces.append('</div></details>')
    return "".join(pieces)


def _unresolved_html(sites, index):
    from .gaps import guidance
    if not sites:
        return ""
    items = (
        f'{_h(site_label(site))} {_dec(site["target"])} in {_dec(site["name"])} · '
        + _where(index, "head", site["path"], site["line"], site["column"], site["name"])
        + f'<small class="loc">{_h(guidance(site["kind"]))}</small>' for site in sites
    )
    return ('<details class="context"><summary>Unresolved at the head revision · '
            + _count(len(sites), "site") + '</summary>' + _list(items) + '</details>')


STYLE = """
:root{color-scheme:light;--ink:#152b2a;--soft:#4e625e;--ident:#14594d;--edge:#c6d1ca;--page:#f8f8f3;--paper:#fffefa;--mono:ui-monospace,SFMono-Regular,Consolas,monospace}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--page);font:15px/1.55 system-ui,sans-serif}a{color:var(--ident);text-underline-offset:3px}a:hover{text-decoration-thickness:2px}a:focus-visible,summary:focus-visible,.listing:focus-visible{outline:3px solid #ae6027;outline-offset:2px}
.top{background:#173a34;color:#f9fbf5}.wrap,main{max-width:1140px;margin:auto;padding:0 clamp(18px,5vw,64px)}.top .wrap{display:flex;align-items:center;justify-content:space-between;gap:16px;padding-block:14px}.brand{font-weight:700;letter-spacing:.01em}.top nav{display:flex;gap:16px;flex-wrap:wrap}.top a{color:#eef6eb;font-size:.87rem}
main{padding-bottom:55px}.intro{padding:32px 0 22px;border-bottom:2px solid var(--ink)}h1,h2,h3,h4,p{margin:0}h1,h2{font-family:Georgia,serif;font-weight:500;line-height:1.2}h1{font-size:clamp(2.3rem,6vw,3.8rem);letter-spacing:-.035em}h2{font-size:clamp(1.55rem,3vw,2.05rem);margin:34px 0 9px}h3{font-size:1.08rem}h4{font-size:.92rem;margin-top:10px}.intro p{margin-top:8px}.headline{margin:12px 0 6px;font:500 clamp(1.12rem,2.3vw,1.48rem)/1.35 Georgia,serif}.headline code{font-size:.85em;color:#214f40}.revs{color:var(--soft);font-size:.87rem}.revs code{color:var(--ink)}code,.loc,.ln{font-family:var(--mono)}code{font-size:.93em;overflow-wrap:anywhere}.loc{font-size:.8rem;overflow-wrap:anywhere}.muted,.hint,.locations,.meta,.empty{color:var(--soft)}.hint,.empty,.locations,.meta{font-size:.9rem}.hint,.empty{margin:8px 0}.locations{display:flex;flex-wrap:wrap;gap:5px 8px}.meta{margin-top:4px}.meta strong{margin-right:.4em}.change{background:var(--paper);border:1px solid var(--edge);border-top:3px solid #748b7e;padding:16px 19px;margin:14px 0}.change-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap}.status{font-size:.76rem;font-weight:600;padding:2px 7px;border:1px solid #b7c5bb;border-radius:2px;text-transform:capitalize}.change-head h3{overflow-wrap:anywhere}.locations{margin:5px 0 9px}.effects{padding:0;list-style:none;margin:14px 0}.effect{display:grid;grid-template-columns:84px 1fr auto;align-items:baseline;gap:9px;padding:6px 9px;border-left:3px solid}.effect.head{background:#eaf2e9;border-color:#538264}.effect.base{background:#faf0e7;border-color:#ad7751}.effect-badge{font-size:.8rem;font-weight:650}.effect-badge b{margin-right:.25em}.effect .loc{font-size:.75rem}summary{cursor:pointer;font-weight:600;padding:6px 0}summary::marker{color:#55786d}.context,.source-toggle{border-top:1px solid var(--edge);font-size:.9rem}.panels{display:flex;gap:8px;align-items:flex-start}.source{min-width:0;flex:1;background:#f3f4ee;border:1px solid var(--edge);margin:4px 0}.source h4{margin:0;padding:6px 9px;font-size:.78rem}.source h4 span{font-weight:400;color:var(--soft);margin-left:6px;overflow-wrap:anywhere}.listing{overflow:auto;font-family:var(--mono);font-size:.82rem;line-height:1.6;padding-block:5px;border-top:1px solid var(--edge)}.code-line{display:flex;width:max-content;min-width:100%;white-space:pre}.code-line code{white-space:pre;font:inherit;padding-right:8px}.ln{display:inline-block;text-align:right;margin-right:10px;padding-left:6px;min-width:3em;color:#50645b;text-decoration:none;user-select:none}.base .difference{background:#fae8d9}.head .difference{background:#dfeee1}.code-line:target{outline:2px solid #99632c;outline-offset:-2px}.table-record,.run{border-bottom:1px solid var(--edge);padding:6px 0}.table-record summary span{font-weight:400;color:var(--soft);margin-left:8px;font-size:.84rem}.table-record:has(:target){background:#e9f1e6}ul{margin:5px 0 9px;padding-left:22px}.run h4{margin-top:9px}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;font-size:.9rem}td,th{text-align:left;vertical-align:top;padding:5px;border-bottom:1px solid var(--edge)}td small{display:block}.run{overflow-wrap:anywhere}.run th:nth-child(2),.run td:nth-child(2){white-space:nowrap;width:1%}.test-detail{margin-top:6px;padding-left:10px;border-left:2px solid var(--edge);font-size:.88rem}.test-detail pre{margin:4px 0;padding:6px 8px;background:#f3f4ee;border:1px solid var(--edge);max-height:18rem;white-space:pre-wrap;overflow-wrap:anywhere}.test-detail ul{margin:4px 0}
@media(max-width:690px){.top .wrap{align-items:flex-start;flex-direction:column;gap:5px}.top nav{gap:12px}.intro{padding-top:22px}.change{padding:13px 12px}.effect{grid-template-columns:70px 1fr}.effect .loc{grid-column:2}.panels{flex-direction:column}.source{width:100%}}
@media print{.top nav{display:none}body,.change{background:white}main,.wrap{max-width:none;padding:0}.top{color:var(--ink);background:white}.change{break-inside:avoid}.panels{display:block}.listing{overflow:visible}.code-line{white-space:pre-wrap;width:auto}.code-line code{white-space:pre-wrap}.intro{padding:10px 0}h1{font-size:26pt}}
"""


def render_html(review: dict, investigations=None) -> str:
    from .test_plan_view import test_plan_html
    from .review_overview import STYLE as OVERVIEW_STYLE, overview_html
    from .map_release_view import STYLE as MAP_STYLE, render_map_delta, render_release_impact
    from .resq_quality import render_quality
    quality = render_quality(review)
    from .contract_pins import render as render_contracts
    contract_model = review.get("release_impact", {}).get("upstream_contracts")
    contracts = render_contracts(contract_model) if contract_model else ""
    from .guide_evidence import render as render_guides
    from .test_suggestions import render as render_suggestions
    guides = render_guides(review["guide_evidence"]) if review.get("guide_evidence") else ""
    suggestions = render_suggestions(review["test_suggestions"]) if review.get("test_suggestions") else ""
    index = _Index(review)
    changes, gaps = review["changes"], review["diagnostics"]
    files = review["files"]
    nav = [("review-takeaway", "Overview"), ("changes", "Functions")]
    if "map_delta" in review:
        nav.insert(1, ("map-delta", "Map changes"))
    if "release_impact" in review:
        nav.insert(2, ("release-impact", "Release impact"))
    if (review.get("test_plan") or {}).get("bindings"):
        nav.append(("test-plan", "Test plan"))
    if contracts:
        nav.append(("external-contracts", "Contract pins"))
    if guides:
        nav.append(("guide-evidence", "Guide freshness"))
    if suggestions:
        nav.append(("test-suggestions", "Test suggestions"))
    if quality:
        nav.append(("test-quality", "Mutation and benchmarks"))
    if review.get("clone_changes"):
        nav.append(("clone-changes", "Matching source"))
    if review.get("guide_changes"):
        nav.append(("guide-changes", "Guides"))
    if review.get("deployment_changes"):
        nav.append(("deployment", "Deployment"))
    if review.get("timer_changes"):
        nav.append(("timers", "Timers"))
    if review.get("startup_changes"):
        nav.append(("startup", "Top-level code"))
    if review.get("schema_changes"):
        nav.append(("schema-changes", "Schemas"))
    if review.get("query_changes"):
        nav.append(("query-changes", "Queries"))
    if review.get("impact", {}).get("groups"):
        nav.append(("impact", "Impact"))
    nav.extend([("tables", "Tables"), ("evidence", "Test evidence"), ("gaps", "Analysis gaps")])
    primary = {"review-takeaway", "map-delta", "release-impact", "changes", "test-plan"}
    main_links, detail_links = [], []
    for anchor, name in nav:
        (main_links if anchor in primary else detail_links).append(f'<a href="#{anchor}">{name}</a>')
    more = '<details class="report-more"><summary>More sections</summary><div>' + "".join(detail_links) + '</div></details>'
    section_style = (".report-more{position:relative;font-size:inherit}.report-more summary{padding:0}"
                     ".report-more div{position:absolute;z-index:4;right:0;background:#234438;border-radius:4px;"
                     "min-width:12rem;padding:.4rem .8rem}.report-more a{display:block;padding:.25rem 0}"
                     "@media(max-width:690px){.report-more div{position:static}}")
    header = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
              '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">'
              '<title>Change review · Q System Atlas</title><style>' + STYLE + OVERVIEW_STYLE + MAP_STYLE + section_style + '</style></head><body>'
              '<header class="top"><div class="wrap"><span class="brand">Q System Atlas</span><nav aria-label="Report sections">'
              + "".join(main_links) + more + '</nav></div></header>')
    ids = ' &nbsp;→&nbsp; '.join(f'{s.title()} <code title="{_h(review[s])}">{_h(review[s][:12])}</code>' for s in SIDES)
    from .scenarios import support_line
    support = review.get("scenario_support", {})
    from .load_context import change_lines
    launch = change_lines(review.get("load_context_changes", []))
    pieces = [header, '<main><div class="intro"><h1>Change review</h1>',
              f'<p class="revs">{ids}</p><p>{_count(len(changes), "function change")} · '
              f'Base {_count(files["base"], "q file")} · Head {_count(files["head"], "q file")}</p></div>',
              overview_html(review, index),
              render_map_delta(review["map_delta"]) if "map_delta" in review else "",
              render_release_impact(review["release_impact"]) if "release_impact" in review else "",
              _changed_files_html(review),
              ('<p>' + _h(support_line(support)) + '</p>') if support.get("total") else "",
              ('<section><h2>Process startup changes</h2>' + _list(_h(item) for item in launch) + '</section>') if launch else "",
              _section_title("Function changes", "changes")]
    if changes:
        pieces.extend(_change_html(c, i, index, investigations[i] if investigations is not None else None)
                      for i, c in enumerate(changes))
    else:
        pieces.append('<p class="empty">No changes to supported named functions were identified.</p>')
    if review.get("deployment_changes"):
        pieces.append('<section id="deployment"><h2>Deployment declaration changes</h2>' +
                      _list(_h(change_description(row)) for row in review["deployment_changes"]) + '</section>')
    from .guide_changes import render_html as guide_html
    pieces.append(guide_html(review.get("guide_changes", [])))
    from .clone_changes_view import render as render_clone_changes
    pieces.append(render_clone_changes(review.get("clone_changes")))
    from .timers import render_html as render_timers
    pieces.append(render_timers(review.get("timer_changes", [])))
    pieces.append(render_startup_html(review.get("startup_changes", [])))
    if review.get("schema_changes"):
        from .schema_analysis import render_changes
        pieces.append(render_changes(review["schema_changes"]))
    if changes := review.get("amend_declaration_changes"):
        from .amend import change_label
        items = []
        for row in changes:
            refs = []
            for side in SIDES:
                site = row[side]
                refs.append(side.title() + " site " + _where(index, side, row["path"], site["line"], site["column"]))
                if col := site["declaration"]:
                    refs.append(side.title() + " declaration " + _where(index, side, row["path"], col["line"], col["column"]))
            items.append(_h(change_label(row)) + " · " + " · ".join(refs))
        pieces.append('<section><h2>Field evidence in unchanged amend sites</h2><p>'
                      'The function body is byte-identical. Each candidate depends on its earlier same-file table binding.'
                      '</p>' + _list(items) + '</section>')
    pieces.append(render_queries_html(review.get("query_changes", [])))
    if review.get("test_plan"):
        pieces.append(test_plan_html(review["test_plan"]))
    if review.get("resolution_changes"):
        pieces.append('<section><h2>Source resolution in unchanged callers</h2>' +
                      _list(_h(line) for line in _resolution_lines(review)) + '</section>')
    if "impact" in review and (review["impact"]["groups"] or review["impact"].get("skipped_changes") or review["impact"].get("truncated_groups")):
        from .impact import render_impact_html
        pieces.append(render_impact_html(review["impact"]))
    standalone = _standalone_observations(review, index)
    if standalone:
        pieces.append('<section><h2>Scenario observations</h2>')
        for obs in standalone:
            pieces.append(f'<h3>{_dec(obs["name"])} · {_dec(obs["path"])}</h3>' + _observation_html(obs))
        pieces.append('</section>')
    if "profiles" in review:
        pieces.append(profile_html(review["profiles"]))
    pieces.extend([suggestions, quality, contracts, guides, _tables_html(review, index), _evidence_html(review)])
    artifacts = _artifact_lines(review)
    if artifacts:
        pieces.append('<details><summary>Original evidence checksums</summary>' +
                      _list(_h(item) for item in artifacts) + '</details>')
    if review.get("guarded_changes"):
        pieces.append('<section><h2>Conditional startup assignments</h2>' +
                      _list(_h(row) for row in guarded_change_lines(review)) + '</section>')
    pieces.append(_section_title("Analysis gaps", "gaps"))
    if any(review.get("partial_sources", {}).values()):
        pieces.append(_list(_h(s) for s in _source_counts(review)))
    if gaps:
        pieces.append(_list(f'{_h(g["side"].title())} · {_where(index, g["side"], g["path"], g["line"])} '
                            f'{_h(g["message"])}' for g in gaps))
    else:
        pieces.append('<p class="empty">No source diagnostics were reported.</p>')
    pieces.append(_unresolved_html(review.get("unresolved_sites", []), index))
    pieces.append('<p class="hint">Source rules cover selected q constructs. Dynamic targets and unexecuted paths can remain unknown.</p>')
    pieces.extend([_source_sites_html(index), '</main></body></html>'])
    return "".join(pieces)


def _source_counts(review):
    for side, counts in review["source_coverage"].items():
        yield (f'{side.title()} · {counts["fully_indexed"]} fully indexed q files · '
               f'{counts["prefix_indexed"]} indexed through the script terminator · {counts["withheld"]} withheld')


def render_text(review: dict) -> str:
    from .test_plan_view import test_plan_text
    index = _Index(review)
    files = review["files"]
    lines = ["Q System Atlas · Change review", f'Base {review["base"]} → Head {review["head"]}',
             f'{_count(len(review["changes"]), "function change")} · Base {_count(files["base"], "q file")} · Head {_count(files["head"], "q file")}']
    from .brief import evidence_summary, map_release_summary
    lines.extend(map_release_summary(review, 30))
    lines.extend(evidence_summary(review))
    if review.get("scenario_support", {}).get("total"):
        from .scenarios import support_line
        lines.append(support_line(review["scenario_support"]))
    if review.get("load_context_changes"):
        from .load_context import change_lines
        lines.extend(["", "Process startup changes", *change_lines(review["load_context_changes"])])
    if review.get("guarded_changes"):
        lines.extend(["", "Conditional startup assignments", *guarded_change_lines(review)])
    if not review["changes"] and not review.get("guarded_changes"):
        lines.append("No changes to supported named functions were identified.")
    if review.get("schema_changes"):
        from .schema_analysis import describe
        lines.extend(["", "Table declarations"])
        lines.extend(text for change in review["schema_changes"] for text in describe(change))
    for f in review.get("changed_files", []):
        lines.append(f'  {f["status"].capitalize()} q file  {f["path"]}')
    for change in review["changes"]:
        lines.extend(["", f'{change["name"]} · {change["status"]}'])
        if change.get("basis"):
            lines.append(f'  {change["basis"]}')
        for side, statements in change.get("runtime_bindings", {}).items():
            for stmt in statements:
                lines.append(f'  {side.title()} runtime assignment · {stmt["path"]}:{stmt["line"]}  {stmt["source"]}')
        headline = _headline(change)
        if headline:
            lines.append(f"  {headline}")
        for label, values in _refs(change):
            if values:
                lines.append(f'  {label}  {", ".join(values)}')
        sources = {side: _source_lines(change.get(side)) for side in SIDES}
        edits = change.get("source_edits") or function_edits(change.get("base"),change.get("head"))
        if edits["coarse"]:
            lines.append("  Large changed region. Some lines inside it may be identical.")
        for key, side in (("removed", "base"), ("added", "head")):
            d = change.get(side)
            if not d:
                continue
            lines.append(f'  {side.title()}  {_location(d["path"], d["line"])}')
            executable = edits.get("executable", {})
            if jump := token_jump(executable, side):
                label, point = jump
                lines.append(f'    {label.capitalize()} · {d["path"]}:{point["line"]}:{point["column"]}')
            elif side == "head" and executable.get("reason"):
                lines.append(f'    {executable["reason"]}')
            elif side == "head" and executable.get("status") == "same-syntax":
                lines.append("    Both revisions have the same indexed q syntax in this definition.")
            for fact in change.get(key, []):
                lines.append(f'    {key.title()}  {effect_label(fact)} {fact["target"]}'
                             f'  [{_location(d["path"], fact["line"])}:{fact["column"]}]')
            lines.extend(f"    {row}" for row in _construction_lines(d))
            changed_lines = sorted(changed_offsets(edits,side,d))
            for pos in changed_lines[:6]:
                lines.append(f'      {pos + d["line"]:>4} │ {sources[side][pos]}')
            if len(changed_lines) > 6:
                lines.append(f'           … {_count(len(changed_lines) - 6, "more changed line")}')
            from .test_plan_view import test_detail_summary
            for test in _matched(index, change, side):
                detail = test_detail_summary(test, max_len=120)
                lines.append(f'    Test  {test["status"]}  {test["label"]} [{test["id"]}]' + (f' · {detail}' if detail else ""))
            if d.get("reassigned_in_file") or d.get("conditionally_reassigned"):
                lines.append("    Another assignment in the same file makes the active binding uncertain.")
            elif d.get("ambiguous"):
                lines.append("    Multiple definitions share this name. Only file-specific hits can be attributed here.")
        from .return_keys import delta_labels, evidence_lines as return_key_lines
        lines.extend("  " + label for label in delta_labels(change.get("return_key_changes")))
        for side in SIDES:
            for label, points in return_key_lines(change.get(side)):
                refs = ", ".join(f'{p["label"]} {p["path"]}:{p["line"]}:{p["column"]}' for p in points)
                lines.append(f'    {side.title()} · {label}' + (" · " + refs if refs else ""))
        from .amend import summary as amend_summary
        for side in SIDES:
            for site in (change.get(side) or {}).get("amend_sites", []):
                loc = f'{change["path"]}:{site["line"]}:{site["column"]}'
                lines.append(f'    {side.title()} · {amend_summary(site)} · {loc}')
        for caller in change.get("callers", []):
            side = caller.get("side", "head" if change.get("head") else "base").title()
            lines.append(f'  Possible caller  {side}  {caller["name"]}  {_location(caller["path"], caller["line"])}')
            caller_source = index.excerpts.get((side.lower(), caller["path"], caller["line"]))
            if caller_source is not None:
                lines.append(f'      {caller_source}')
        for obs in index.observations[(change["path"], change["name"])]:
            lines.append(f'  Observed in scenario · {obs["scenario"]} · source blobs matched · {obs.get("pairing", "matched by scenario name")}')
            lines.extend(_observation_lines(obs))
    if review.get("deployment_changes"):
        lines.extend(["", "Deployment declaration changes", *(change_description(row) for row in review["deployment_changes"])])
    if review.get("guide_changes"):
        from .guide_changes import summary as guide_summary
        lines.extend(["", "Capabilities and walkthroughs to review", *(guide_summary(r) for r in review["guide_changes"])])
    from .timers import text_lines as timer_text
    from .clone_changes_view import text as clone_change_text
    lines.extend(clone_change_text(review.get("clone_changes")))
    lines.extend(timer_text(review.get("timer_changes", [])))
    lines.extend(render_startup_text(review.get("startup_changes", [])))
    if changes := review.get("amend_declaration_changes"):
        from .amend import change_label
        lines.extend(["", "Field evidence in unchanged amend sites"])
        for row in changes:
            lines.append(change_label(row))
            for side in SIDES:
                site = row[side]
                lines.append(f'  {side.title()} {row["path"]}:{site["line"]}:{site["column"]}')
                if col := site["declaration"]:
                    lines.append(f'  {side.title()} declaration {row["path"]}:{col["line"]}:{col["column"]}')
    lines.extend(render_queries_text(review.get("query_changes", [])))
    if review.get("test_plan"):
        lines.extend(test_plan_text(review["test_plan"]))
    if review.get("resolution_changes"):
        lines.extend(["", "Source resolution in unchanged callers", *_resolution_lines(review)])
    if "impact" in review and (review["impact"]["groups"] or review["impact"].get("skipped_changes") or review["impact"].get("truncated_groups")):
        from .impact import render_impact_text
        lines.extend(["", render_impact_text(review["impact"]).rstrip()])
    for obs in _standalone_observations(review, index):
        lines.append(f'  Observed in scenario · {obs["scenario"]} · {obs["name"]} in {obs["path"]} · source blobs matched · {obs.get("pairing", "matched by scenario name")}')
        lines.extend(_observation_lines(obs))
    lines.extend(["", "Table access"])
    if not review.get("tables"):
        lines.append("  No table access identified by the supported rules.")
    for table in review.get("tables", []):
        side, sites = _table_sites(table)
        lines.append(f'  {table["name"]} · {side.title()}')
        for site in sites:
            lines.append(f'    {fact_label(site["kind"])} {site["target"]} in {site["name"]}  {_location(site["path"], site["line"])}')
    for move in review.get("source_moves", []):
        lines.append(f'  Matching source across paths: {move["name"]}  {move["base_path"]} → {move["head_path"]}')
    lines.extend(["", "Test evidence"])
    for v in review.get("verdict_changes", []):
        lines.append(f'  Changed test outcome: {v["label"]}  {v["base"] or "unobserved"} → {v["head"] or "unobserved"}')
    for side in SIDES:
        run = review.get("evidence", {}).get(side)
        if not run:
            lines.append(f'  {side.title()} · No test run attached.')
            continue
        lines.append(f'  {side.title()} · {run["binding"]}')
        from .test_plan_view import test_detail_text
        for test in run["tests"]:
            lines.append(f'    {test["status"]}  {test["label"]} [{test["id"]}]')
            lines.extend(test_detail_text(test, indent="      "))
        for note in run["diagnostics"]:
            lines.append(f'    Run diagnostic  {note}')
        for note in run["limitations"]:
            lines.append(f'    Evidence limitation  {note}')
    if "profiles" in review:
        lines.extend(["", "Measured profiles", *profile_lines(review["profiles"])])
    artifacts = _artifact_lines(review)
    if artifacts:
        lines.extend(["", "Original evidence checksums", *artifacts])
    lines.extend(["", "Analysis gaps"])
    if any(review.get("partial_sources", {}).values()):
        lines.extend(_source_counts(review))
    if not review["diagnostics"]:
        lines.append("  No source diagnostics were reported.")
    for g in review["diagnostics"]:
        lines.append(f'  {g["side"].title()}  {_location(g["path"], g["line"])}  {g["message"]}')
    sites = review.get("unresolved_sites", [])
    if sites:
        lines.append(f'  Unresolved at the head revision · {_count(len(sites), "site")}')
        for site in sites[:5]:
            lines.append(f'    {site_label(site)} {site["target"]} in {site["name"]}  '
                         f'{_location(site["path"], site["line"])}:{site["column"]}')
        if len(sites) > 5:
            lines.append('    First five shown. The JSON report includes every unresolved site.')
    lines.append("  Source rules cover selected q constructs. Dynamic targets and unexecuted paths can remain unknown.")
    return safe_text("\n".join(lines)) + "\n"
