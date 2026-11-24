"""Index checked foreign-key windows by revision and source selector in an offline bundle."""
from collections import Counter, defaultdict
from html import escape

from .lookup_observations import detail, direct_projection, reports
from .render import safe_text
from .source_browser import citation

SIDES = ("base","head")


def build(snapshots, inputs):
    captures, cases = {}, []
    for side, snap in zip(SIDES, snapshots):
        captures[side] = sorted(reports(inputs[side],snap,None), key=lambda r:(r["run_id"],r["instance"],r["receipt"]["sha256"]))
        observed = defaultdict(list)
        for capture, report in enumerate(captures[side]):
            for index, row in enumerate(report["windows"]):
                site = row["site"]
                observed[site["path"],site["function"]].append(dict(capture=capture,index=index,window=row["window"],status=row["status"]))
        for key, definition in sorted(snap.definitions.items()):
            if projection := direct_projection(definition):
                path,name = key
                windows = observed.get(key,[])
                if not windows:
                    reason = ("No process role declared for this function." if not definition["processes"] else
                              "No lookup capture supplied for this revision." if not captures[side] else
                              "No matching window in the attached captures for this revision.")
                else:
                    reason = None
                cases.append(dict(id=f"lookup-{side}-{len(cases)+1}", side=side,revision=snap.revision,
                                  path=path,function=name,source_sha256=snap.hashes[path],body_sha256=definition["digest"],
                                  processes=definition["processes"],windows=windows,unmeasured=reason,**projection))
    return dict(schema_version=1,base=snapshots[0].revision,head=snapshots[1].revision,captures=captures,cases=cases)


def label(case):
    if not case["windows"]:
        return "Unmeasured"
    totals = Counter(row["status"] for row in case["windows"])
    return ", ".join(f'{n} {status}' for status,n in sorted(totals.items()))


def connect(model, project, investigations):
    funcs = {(d["path"],d["name"]):d for d in project["functions"]}
    changes = {(d["path"],d["name"]):d for d in investigations}
    links = defaultdict(list)
    case_index = {(c["side"],c["path"],c["function"]):c["id"] for c in model["cases"]}
    for case in model["cases"]:
        side, key = case["side"], (case["path"],case["function"])
        other = "base" if side == "head" else "head"
        if sibling := case_index.get((other, *key)):
            case["other_case"] = sibling
        href = "lookups.html#" + case["id"]
        status = label(case)
        if side == "head" and key in funcs:
            case["head_function"] = funcs[key]["id"]
            funcs[key]["lookup_case"] = dict(id=case["id"],status=status)
        if key in changes:
            case["review_change"] = changes[key]["change"]
            links[key].append(dict(label=f'{side.title()} · {case["selector"]} · {status}',href=href))
    for key,items in links.items():
        changes[key]["sections"].append(dict(title="Foreign-key lookup observations",links=items,total=len(items),empty=None))


def render(model):
    def h(value):
        return escape(safe_text(value), quote=True)
    parts = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
             '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">',
             '<title>Observed q field lookups · Q System Atlas</title><style>body{font:1rem/1.55 system-ui,sans-serif;max-width:68rem;margin:auto;padding:1.2rem}',
             'article{border-top:1px solid #b9c8c0;margin:2rem 0}article:target{border-left:4px solid #08694a;padding-left:1rem}',
             'small{color:#4e6056}code{overflow-wrap:anywhere}li{margin:.6rem 0}</style><main><h1>Observed q field lookups</h1>',
             '<p>Each result compares the returned values with an independent key lookup in one q process during one capture window.</p>']
    for side in SIDES:
        parts.append(f'<h2>{side.title()} · <code>{h(model[side])}</code></h2>')
        for case in (c for c in model["cases"] if c["side"]==side):
            parts.append(f'<article id="{case["id"]}"><h3>{h(case["function"])} · <code>{h(case["selector"])}</code></h3>')
            site = citation(side,case["path"],case["line"],f'{side.title()} source · {case["path"]}:{case["line"]}:{case["column"]}',column=case["column"])
            parts.append(f'<p>{site} · {h(case["table"])} → {h(case["output"])}</p>')
            navigation = []
            if "review_change" in case:
                navigation.append(f'<a href="review.html#investigate-{case["review_change"]}">Review this change</a>')
            if "head_function" in case:
                navigation.append(f'<a href="index.html#function/{case["head_function"]}">Inspect this head function</a>')
            if "other_case" in case:
                other = "head" if side == "base" else "base"
                navigation.append(f'<a href="#{case["other_case"]}">Inspect the {other} occurrence</a>')
            if navigation:
                parts.append('<p>' + ' · '.join(navigation) + '</p>')
            if not case["windows"]:
                parts.append('<p><strong>Unmeasured.</strong> ' + h(case["unmeasured"]) + '</p>')
            else:
                parts.append('<ul>')
                for item in case["windows"]:
                    report = model["captures"][side][item["capture"]]
                    row = report["windows"][item["index"]]
                    parts.append(f'<li><strong>{h(detail(row))}</strong><br>{h(report["process"])} · {h(report["run_id"])} · '
                                 f'instance {h(report["instance"])} · window {row["window"]}<br><small>{h(row["start"])} to {h(row["end"])} UTC · '
                                 f'<a href="#receipt-{side}-{item["capture"]}">Capture receipt</a></small></li>')
                parts.append('</ul>')
            parts.append('</article>')
    parts.append('<h2>Capture receipts</h2>')
    for side in SIDES:
        for i, report in enumerate(model["captures"][side]):
            r = report["receipt"]
            parts.append(f'<p id="receipt-{side}-{i}">{side.title()} · {h(report["run_id"])} · {r["bytes"]} bytes · '
                         f'SHA-256 <code>{h(r["sha256"])}</code></p>')
    return "".join(parts) + "</main></html>"
