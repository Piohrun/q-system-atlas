"""Offline source and disk-checkpoint navigation for native q partition saves."""
from collections import defaultdict
from html import escape
import json

from .eod import SCOPE, sites, summary
from .eod_observation import reports
from .render import safe_text
from .source_browser import citation


def anchor(site):
    return site["path"],site["line"],site["column"],site["helper"]


def subset(captures, source_sites, target):
    if target is None:
        return captures
    keys={anchor(s) for s in source_sites}
    selected=[]
    for run in captures:
        rows=[w for w in run["windows"] if anchor(w["site"]) in keys or target==run["root"]["id"] or
              any(target in {t["table"],t["partition"]+"/"+t["table"]} for t in w["watch"])]
        if rows:
            selected.append(dict(run,windows=rows))
    return selected


def cases(source_sites, captures, side):
    measured=defaultdict(list)
    for i,run in enumerate(captures):
        for j,window in enumerate(run["windows"]):
            measured[anchor(window["site"])].append(dict(capture=i,window=j))
    return [dict(id=f"eod-{side}-{i+1}",side=side,source=s,observations=measured[anchor(s)])
            for i,s in enumerate(source_sites)]


def build(snapshots, files, head_sites):
    model=dict(schema_version=1,base=snapshots[0].revision,head=snapshots[1].revision,captures={},cases=[])
    for side,snap,source in (("base",snapshots[0],sites(snapshots[0])),("head",snapshots[1],head_sites)):
        group=reports(files[side],snap) if files[side] else []
        model["captures"][side]=group
        model["cases"].extend(cases(source,group,side))
    return model


def connect(model, project, investigations):
    head_functions={(f["path"],f["name"]):f for f in project["functions"]}
    groups=defaultdict(list)
    for case in model["cases"]:
        s=case["source"]
        key=s["path"],s["function"]
        if case["side"]=="head" and key in head_functions:
            head_functions[key].setdefault("eod_cases",[]).append(dict(id=case["id"],helper=s["helper"],line=s["line"],windows=len(case["observations"])))
        count = len(case["observations"])
        label = f"{count} captured window" + ("" if count == 1 else "s")
        groups[key].append(dict(label=f'{case["side"].title()} · {s["helper"]} at line {s["line"]} · {label}',
                                href="eod.html#"+case["id"]))
    for investigation in investigations:
        links=groups.get((investigation["path"],investigation["name"]))
        if links:
            investigation["sections"].append(dict(title="End-of-day persistence",links=links,total=len(links),empty=None))


def h(value):
    return escape(safe_text(str(value)),quote=True)


def reading(info):
    label=h(info["partition"]+"/"+info["table"])
    if info["status"]!="readable":
        return f'<li><strong>{label}</strong> · {h(info["status"])} · {h(info["reason"])}</li>'
    cols=[]
    for c in info["physical_columns"]:
        details=f'q type {c["q_type"]}'
        if c["attribute"]:
            details+=f' · {c["attribute"]}#'
        if c["enum_domain"]:
            details+=f' · enum {c["enum_domain"]}'
            if not c["domain_file_observed"]:
                details+=" (domain file outside this checkpoint)"
        cols.append(f'<code>{h(c["name"])}</code> ({h(details)})')
    virtual=", ".join(info["virtual_columns"]) or "none"
    sample="<details><summary>Cold-reader sample</summary><pre>"+h(json.dumps(info["samples"],ensure_ascii=False,indent=2))+"</pre></details>" if info["samples"] else ""
    return (f'<li><strong>{label}</strong> · {info["row_count"]} cold-read rows · virtual fields {h(virtual)}'
            f'<p>Physical columns in .d order · {", ".join(cols)}</p>{sample}</li>')


def window_html(run, window):
    root=run["root"]
    evidence=window["evidence"]
    parts=[f'<section><h4>{h(root["id"])} · {h(window["id"])}</h4>',
           f'<p>Writer {h(run["process"])} · instance {h(run["instance"])} · run {h(run["run_id"])} · {h(window["process_scope"])}</p>',
           f'<p>Declared directory operand <code>{h(root["directory"])}</code> · {h(root["basis"])}</p>',
           f'<p>Enclosing q expression {h(window["outcome"]["status"])} · {h(window["outcome"]["detail"])}</p>']
    for status,paths in evidence["files"].items():
        if not paths: continue
        parts.append(f'<details><summary>{len(paths)} {h(status.replace("_"," "))} files</summary><ul>')
        for path in paths[:80]:
            old=window["before"]["files"].get(path)
            new=window["after"]["files"].get(path)
            def size(receipt):
                return f'{receipt["bytes"]} bytes · {receipt["sha256"]}' if receipt else "absent"
            parts.append(f'<li><code>{h(path)}</code> · before {h(size(old))} · after {h(size(new))}</li>')
        if len(paths)>80:
            parts.append(f'<li>{len(paths)-80} more entries in the JSON report.</li>')
        parts.append("</ul></details>")
    if previous:=evidence["previous_column_files_outside_new_schema"]:
        parts.append("<p>Previous column files still present outside the new .d schema · "+h(", ".join(previous))+"</p>")
    for key in ("before","after"):
        parts.append(f'<details><summary>{key.title()} · independent table readback</summary><ul>')
        parts.extend(reading(t) for t in window[key]["tables"])
        parts.append("</ul></details>")
    if not any(evidence["files"][k] for k in ("added","changed","removed")):
        parts.append("<p>No observed content or file-presence change in this watch.</p>")
    parts.append(f'<p>Original capture · {run["receipt"]["bytes"]} bytes · SHA-256 <code>{h(run["receipt"]["sha256"])}</code></p></section>')
    return "".join(parts)


def section(entries, captures):
    if not entries: return ""
    out=["<h2>End-of-day persistence</h2><p>"+h(SCOPE)+"</p>",
         "<p>Checkpoints describe files in the producer-selected watch. Other writers and writes that recreate identical bytes can be indistinguishable.</p>"]
    for case in entries:
        s=case["source"]
        loc=citation(case["side"],s["path"],s["line"],f'{s["path"]}:{s["line"]}:{s["column"]}',column=s["column"])
        out.extend([f'<article id="{case["id"]}"><h3>{h(s["function"])} · {h(s["helper"])}</h3>',
                    f'<p>{h(case["side"])} · {loc} · {h(s["phase"])} · {h(s["form"])} · {h(s["table_selection"])}</p><ul>'])
        for k,v in s["operands"].items():
            out.append(f'<li>{h(k)} · <code>{h(v.get("expression","(open)"))}</code> · {h(v["form"])}</li>')
        out.append('</ul>')
        for guard in s.get("guards",[]):
            out.append(f'<p>Source guard · {h(guard["form"])} · {h(guard["expression"])} · requires {h(guard["branch"])}</p>')
        if s.get("inactive_branch"):
            out.append("<p>The recorded literal control condition leaves this expression inactive.</p>")
        for key in ("additional_effects","binding_note"):
            if s.get(key): out.append("<p>"+h(s[key])+"</p>")
        if not case["observations"]:
            out.append("<p>No disk observation is attached to this source site.</p>")
        for ref in case["observations"]:
            run=captures[case["side"]][ref["capture"]]
            out.append(window_html(run,run["windows"][ref["window"]]))
        out.append("</article>")
    return "".join(out)


def lineage_section(data):
    runs=data.get("eod_observations",[])
    visible={anchor(s):s for s in data.get("eod_sites",[])}
    for run in runs:
        for w in run["windows"]:
            visible[anchor(w["site"])]=w["site"]
    return section(cases(list(visible.values()),runs,"head"),{"head":runs})


def document(model):
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;;style-src &apos;unsafe-inline&apos;">'
            '<title>End-of-day persistence · Q System Atlas</title><style>body{max-width:70rem;margin:auto;padding:1rem;font:1rem/1.5 system-ui,sans-serif}'
            'article{border-top:1px solid #abc;padding:.75rem 0}article:target{border-left:4px solid #08694a;padding-left:1rem}'
            'details,li,p{margin:.4rem 0}summary{cursor:pointer}code,pre{overflow-wrap:anywhere;white-space:pre-wrap}</style>'
            '<main><h1>Partition writes across the review</h1><p>Base '+h(model["base"])+' · Head '+h(model["head"])+'</p>'
            +section(model["cases"],model["captures"])+'</main></html>')


def lines(data):
    lines=[summary(s) for s in data.get("eod_sites",[])]
    for r in data.get("eod_observations",[]):
        for w in r["windows"]:
            f=w["evidence"]["files"]
            lines.append(f'{r["root"]["id"]} · {r["process"]}/{r["instance"]} · {r["run_id"]}/{w["id"]} · q {w["outcome"]["status"]} '
                         f'· {len(f["added"])} added, {len(f["changed"])} byte-changed, {len(f["removed"])} removed, {len(f["same_bytes"])} identical')
            for t in w["after"]["tables"]:
                tail=", ".join(x["name"] for x in t["physical_columns"]) if t["status"]=="readable" else t["reason"]
                lines.append(f'  {t["partition"]}/{t["table"]} · {t["status"]} · {tail}')
    return lines
