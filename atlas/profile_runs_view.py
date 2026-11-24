"""Local reports for repeated profiles with raw denominators and run identities."""
from html import escape

from .profile_runs import SIDES

NOTES = ("Each run contributes one observation. The middle half spans the inclusive first and third quartiles. "
         "An outlier lies beyond 1.5 times that span and remains in every summary. "
         "The observed median difference does not establish that the code caused a performance change.")


def number(value):
    return "—" if value is None else f"{value:,.3f}".rstrip("0").rstrip(".")


def delta_label(site):
    if site["delta"] is None:
        return "Withheld"
    unit = "percentage points" if site["method"] == "stack-samples" else site["unit"]
    sign = "+" if site["delta"] > 0 else ""
    spread = "middle halves overlap" if site["middle_halves_overlap"] else "middle halves are disjoint"
    return f'{sign}{number(site["delta"])} {unit} · {spread}'


def description(site):
    return " · ".join(str(x) for x in (site["process_label"] + " (" + site["process"] + ")", site["scope"] + " source", site["path"], site["method"],
                                       site["clock"], f'{site["interval_ns"]} ns interval' if site["interval_ns"] else "") if x)


def contexts(report, side):
    return sorted({" · ".join(r[k] for k in ("scenario", "runtime", "producer")) for r in report["runs"][side]})


def render_text(report):
    lines = ["Repeated profile comparison", f'Workload SHA-256  {report["workload_sha256"]}']
    for side in SIDES:
        lines.extend([f'{side.title()}  {report[side]} · {len(report["runs"][side])} runs', *contexts(report, side)])
        for r in report["runs"][side]:
            lines.extend(f'{r["run_id"]} · {message}' for message in r["limitations"])
    if not report["sites"]:
        lines.append("These runs contain no profile measurements.")
    for s in report["sites"]:
        lines.extend(["", s["function"], description(s)])
        for side in SIDES:
            group = s["sides"][side]
            stats = group["summary"]
            if stats:
                lines.append(f'{side.title()} · {stats["runs"]} runs · median {number(stats["median"])} {s["unit"]} · '
                             f'middle half {number(stats["q1"])}–{number(stats["q3"])} · range '
                             f'{number(stats["minimum"])}–{number(stats["maximum"])}')
            for row in group["readings"]:
                flag = " · outlier" if row["run_id"] in group["outlier_run_ids"] else ""
                lines.append(f'  {side} · {row["run_id"]} · line {row["line"]} · {raw_value(row, s)}{flag}')
        lines.append("Head minus base median  " + delta_label(s))
        lines.extend(s["limitations"])
    lines.extend(["", NOTES])
    return "\n".join(lines) + "\n"


def raw_value(row, site):
    if site["method"] == "timed-calls":
        return f'{row["duration_ns"]:,} ns / {row["count"]:,} {"call" if row["count"] == 1 else "calls"}'
    if site["method"] == "stack-samples":
        return f'{row["count"]:,} / {row["samples_taken"]:,} snapshots'
    return f'{row["count"]:,} calls'


def _site_html(site):
    out = [f'<section><h2><code>{escape(site["function"])}</code></h2><p>{escape(description(site))}</p>',
           f'<p class="lead">Head minus base median <strong>{escape(delta_label(site))}</strong></p>',
           '<div class="scroll"><table><thead><tr><th>Revision</th><th>Runs</th><th>Median</th>'
           '<th>Middle half</th><th>Range</th></tr></thead><tbody>']
    details = []
    for side in SIDES:
        group = site["sides"][side]
        stats = group["summary"]
        if stats:
            out.append(f'<tr><th>{side.title()}</th><td>{stats["runs"]}</td>'
                       f'<td>{number(stats["median"])} {site["unit"]}</td>'
                       f'<td>{number(stats["q1"])}–{number(stats["q3"])}</td>'
                       f'<td>{number(stats["minimum"])}–{number(stats["maximum"])}</td></tr>')
        else:
            out.append(f'<tr><th>{side.title()}</th><td colspan="4">See individual readings</td></tr>')
        for row in group["readings"]:
            flag = " · outlier" if row["run_id"] in group["outlier_run_ids"] else ""
            details.append(f'<tr><td>{side.title()}</td><td><code>{escape(row["run_id"])}</code></td>'
                           f'<td>{row["line"]}</td><td>{raw_value(row, site)}{flag}</td></tr>')
        for run in group["missing_runs"]:
            details.append(f'<tr><td>{side.title()}</td><td><code>{escape(run)}</code></td>'
                           '<td>—</td><td>No matching site and method</td></tr>')
    out.append("</tbody></table></div>")
    if site["limitations"]:
        out.append('<ul>' + "".join(f'<li>{escape(note)}</li>' for note in site["limitations"]) + '</ul>')
    out.append('<details><summary>Individual readings</summary><div class="scroll"><table><thead>'
               '<tr><th>Revision</th><th>Run</th><th>Source line</th><th>Recorded measurement</th></tr>'
               '</thead><tbody>' + "".join(details) + '</tbody></table></div></details></section>')
    return "".join(out)


def render_html(report):
    out = ['<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
           'content="width=device-width,initial-scale=1"><meta http-equiv="Content-Security-Policy" '
           'content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;"><title>Repeated profiles · Q System Atlas</title>'
           '<style>body{margin:0;background:#fffefa;color:#213a30;font:16px/1.55 system-ui,sans-serif}main{max-width:960px;'
           'padding:32px 4vw;margin:auto}h1,h2{font-family:Georgia,serif}section{padding:1.2rem 0;border-top:1px solid #bccabe}'
           'h1{margin:0}code{overflow-wrap:anywhere}p,li{overflow-wrap:anywhere}.scroll{overflow:auto}'
           'table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;'
           'padding:.45rem;border-bottom:1px solid #dce5dd}th{color:#335147}.lead{background:#edf4ee;padding:.7rem 1rem}'
           '.lead strong{margin-left:.6rem}summary{cursor:pointer;margin:.7rem 0}details,small{font-size:.92rem}</style>'
           '</head><body><main><small>Q System Atlas</small><h1>Repeated profile comparison</h1>']
    for side in SIDES:
        out.append(f'<p><strong>{side.title()}</strong> · <code>{report[side]}</code> · {len(report["runs"][side])} runs'
                   f'<br>{escape(" / ".join(contexts(report, side)))}</p>')
    out.append(f'<p>Workload SHA-256 · <code>{report["workload_sha256"]}</code></p>')
    out.extend(_site_html(s) for s in report["sites"])
    if not report["sites"]:
        out.append('<p>These runs contain no profile measurements.</p>')
    for side in SIDES:
        for run in report["runs"][side]:
            for note in run["limitations"]:
                out.append(f'<p>{side.title()} · {escape(run["run_id"])} · {escape(note)}</p>')
    out.append(f'<p>{NOTES}</p></main></body></html>\n')
    return "".join(out)
