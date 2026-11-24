"""Offline qprof report showing native group counts, signed elapsed times and verified source."""
from collections import defaultdict
from html import escape

from .qprof import SCOPE
from .render import safe_text
from .source_browser import citation


def h(text):
    return escape(safe_text(str(text)),quote=True)


def attach(model, project, investigations):
    head={(f["path"],f["name"]):f for f in project["functions"]}
    groups=defaultdict(list)
    for side,runs in model["captures"].items():
        for i,run in enumerate(runs,1):
            for j,func in enumerate(run["functions"],1):
                ident=func["id"]=f"qprof-{side}-{i}-{j}"
                source=func.get("source")
                if source is None:
                    continue
                key=source["path"],func["name"]
                label=f'{side.title()} · {run["run_id"]} · {func["reported_groups"]} reported groups'
                groups[key].append(dict(label=label,href="qprof.html#"+ident))
                if side=="head" and key in head:
                    head[key].setdefault("qprof_cases",[]).append(dict(id=ident,label=label))
    for investigation in investigations:
        links=groups.get((investigation["path"],investigation["name"]))
        if links:
            investigation["sections"].append(dict(title="qprof statement groups",links=links,total=len(links),empty=None))


def source_location(site, side, html):
    label=f'{site["path"]}:{site["line"]}:{site["column"]}'
    if html and side:
        return citation(side,site["path"],site["line"],label,column=site["column"])
    return h(label) if html else label


def detail(run, side, html):
    def txt(value):
        return h(value) if html else str(value)
    def paragraph(value):
        return "<p>"+txt(value)+"</p>" if html else str(value)
    heading=run.get("run_id","Raw qprof export")
    if side:
        heading=side.title()+" · "+heading
    parts=["<section><h2>"+h(heading)+"</h2>" if html else heading]
    if "revision" in run:
        parts.append(paragraph(" · ".join(run[k] for k in ("process","scenario","runtime","revision"))))
    parts.append(paragraph("Raw .prof.data · {bytes} bytes · SHA-256 {sha256}".format(**run["artifacts"]["rows"])))
    if meta:=run["artifacts"].get("metadata"):
        parts.append(paragraph("Original identity metadata · {bytes} bytes · SHA-256 {sha256}".format(**meta)))
    by_name=defaultdict(list)
    for row in run["groups"]:
        by_name[row["name"]].append(row)
    for func in run["functions"]:
        title=f'{func["name"]} · {func["reported_groups"]} reported groups'
        ident=' id="'+h(func["id"])+'"' if "id" in func else ""
        parts.append("<article"+ident+"><h3>"+h(title)+"</h3>" if html else "\n"+title)
        parts.append(paragraph(func["status"]))
        if site:=func.get("source"):
            where = source_location(site,side,html)
            parts.append(f"<p>Original function · {where}</p>" if html else "Original function · "+where)
            parts.append(paragraph(f'{site["identity_match"]} · file {site["source_sha256"]} · runtime lambda {site["runtime_text_sha256"]}'))
        for note in func["notes"]:
            parts.append(paragraph(note))
        rows=sorted(by_name[func["name"]],key=lambda r:(r["timing_status"]!="recorded elapsed times",-r["own_ns"],r["native_line"]))
        if not rows:
            parts.append(paragraph("No native completion rows were supplied for this function."))
        elif html:
            parts.append("<table><thead><tr><th>Closed group</th><th>Count</th><th>Total elapsed (ns)</th><th>Own elapsed (ns)</th><th>Source</th></tr></thead><tbody>")
        for row in rows:
            source=row.get("source")
            if source:
                parts_of_group=len(source["statements"])
                where=source_location(source,side,html)
                if parts_of_group>1:
                    where+=f" · {parts_of_group} outer expressions share this count"
                if source["end_line"]>source["line"]:
                    where+=f' · through line {source["end_line"]}'
            else:
                where=txt(row["status"])
            if row["timing_status"]!="recorded elapsed times":
                where+=" · "+txt(row["timing_status"])
            if html:
                parts.append(f'<tr><td>{row["native_line"]} · <code>{h(row["statement"])}</code></td><td>{row["count"]}</td>'
                             f'<td>{row["total_ns"]:,}</td><td>{row["own_ns"]:,}</td><td>{where}</td></tr>')
            else:
                parts.append(f'  native {row["native_line"]} {row["statement"]} · count {row["count"]} · '
                             f'total {row["total_ns"]} ns · own {row["own_ns"]} ns · {where}')
        if html:
            if rows:
                parts.append("</tbody></table>")
            parts.append("</article>")
    if html:
        parts.append("</section>")
    return "\n".join(parts)


def page(body):
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;;style-src &apos;unsafe-inline&apos;">'
            '<title>Native qprof statement groups · Q System Atlas</title><style>body{max-width:78rem;margin:auto;padding:1rem;'
            'font:1rem/1.5 system-ui,sans-serif}table{width:100%;border-collapse:collapse}td,th{text-align:left;border-bottom:1px solid #cbd5d0;'
            'padding:.3rem;vertical-align:top}article{border-top:1px solid #9daea5;padding:.7rem 0}article:target{border-left:4px solid #17614e;'
            'padding-left:.7rem}p,td,code{overflow-wrap:anywhere}</style><main><h1>Native qprof statement groups</h1><p>'
            +h(SCOPE)+'</p>'+body+'</main></html>\n')


def render(run, html=False):
    body=detail(run,None,html)
    return page(body) if html else "Native qprof statement groups\n"+SCOPE+"\n"+body+"\n"


def document(model):
    return page("\n".join(detail(r,side,True) for side in ("base","head") for r in model["captures"][side]))
