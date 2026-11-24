"""Show which authored guide entries and source anchors deserve a second read."""
from collections import defaultdict
from html import escape
import json

from .comparison import captured_projection
from .guide import resolve_step_site


def pointer(section, name):
    return "/" + section + "/" + name.replace("~", "~0").replace("/", "~1")


def step_index(tour):
    entries = defaultdict(list)
    for ordinal, step in enumerate((tour or {}).get("steps", []), 1):
        site = step.get("site", {})
        entries[step["path"], step["symbol"], site.get("kind", ""), site.get("target", "")].append(ordinal)
    return entries


def anchor(snap, key, ordinals):
    if not ordinals:
        return None
    path, symbol, rule, target = key
    binding = path, symbol
    d = snap.definitions.get(binding)
    if path in snap.unavailable:
        status = "file withheld"
    elif binding in snap.duplicates:
        status = "multiple definitions in this file"
    elif d:
        status = ("another assignment can change the active binding"
                  if d.get("reassigned_in_file") or d.get("conditionally_reassigned") else "source located")
    elif binding in snap.runtime_bindings:
        status = "runtime assignment"
    else:
        status = "symbol missing from file" if path in snap.blobs else "file missing"
    row = dict(steps=ordinals, status=status, path=path, symbol=symbol, blob=snap.blobs.get(path))
    if rule:
        row["selector"] = dict(kind=rule, target=target)
    if d:
        site = resolve_step_site(d, row.get("selector"))
        if site["line"] is not None:
            row.update(line=site["line"], column=site["column"])
        if rule:
            row.update(candidates=site["candidates"], definition_line=d["line"], definition_end_line=d["end_line"])
            if site["status"] != "source located":
                row["status"] = site["status"]
        if not rule:
            row["end_line"] = d["end_line"]
        row.update(body_sha256=d.get("digest"),
                   syntax_sha256=d.get("shape_digest"), projection=captured_projection(d))
    return row


def guide_row(kind, label, section, base, head):
    return dict(kind=kind, name=label, pointer=pointer(section, label), manifest=".qatlas.json",
                base_manifest_blob=base.manifest_blob, head_manifest_blob=head.manifest_blob)


def tour_changes(base, head):
    old, new = (s.config.get("tours", {}) for s in (base, head))
    for label in sorted(old.keys() | new.keys()):
        before, after = old.get(label), new.get(label)
        if before != after:
            reason = "walkthrough added" if before is None else "walkthrough removed" if after is None else "ordered steps or description changed"
            yield dict(guide_row("walkthrough declaration", label, "tours", base, head),
                       base=before, head=after, reason=reason)
        left, right = step_index(before), step_index(after)
        for key in sorted(right):
            a, b = anchor(base, key, left.get(key)), anchor(head, key, right[key])
            if (not a or a["status"] != b["status"]) and b["status"] != "source located":
                reason = "check source anchor"
            elif a and a["status"] != b["status"]:
                reason = "source anchor recovered"
            elif a and "line" in a and "line" in b:
                if (a["syntax_sha256"] or a["body_sha256"]) != (b["syntax_sha256"] or b["body_sha256"]):
                    reason = "referenced q syntax changed"
                elif a["projection"] != b["projection"]:
                    reason = "referenced projection captures different source"
                else:
                    continue
            else:
                continue
            for site, tour in ((a, before), (b, after)):
                if site is not None:
                    site["instructions"] = [tour["steps"][n-1]["description"] for n in site["steps"]]
            yield dict(guide_row("walkthrough anchor", label, "tours", base, head),
                       base=a, head=b, reason=reason)


def capability_members(snap):
    members = defaultdict(dict)
    for key, d in snap.definitions.items():
        for label in d["capabilities"]:
            members[label][key] = dict(path=key[0], symbol=key[1], line=d["line"], blob=snap.blobs.get(key[0]))
    return members


def capability_declarations(snap):
    patterns, catalog = snap.config.get("capabilities", {}), snap.config.get("catalog", {})
    return {label: dict(patterns=sorted(set(patterns.get(label, []))), catalog=catalog.get(label))
            for label in patterns.keys() | catalog.keys()}


def changes(base, head):
    output = list(tour_changes(base, head))
    old, new = capability_declarations(base), capability_declarations(head)
    left, right = capability_members(base), capability_members(head)
    for label in sorted(old.keys() | new.keys()):
        before, after = old.get(label), new.get(label)
        removed = [left[label][key] for key in sorted(left[label].keys() - right[label].keys())]
        added = [right[label][key] for key in sorted(right[label].keys() - left[label].keys())]
        if before == after and not added and not removed:
            continue
        reason = "capability declaration changed" if before != after else "indexed capability membership changed"
        row = guide_row("capability", label, "capabilities", base, head)
        if before is None:
            reason = "capability added"
        elif after is None:
            reason = "capability removed"
        output.append(dict(row, catalog_pointer=pointer("catalog", label), reason=reason, base=before, head=after,
                           base_members=len(left[label]), head_members=len(right[label]),
                           newly_indexed=added, no_longer_indexed=removed))
    return output


def summary(row):
    title = row["name"] + " · " + row["reason"]
    if row["kind"] == "walkthrough anchor":
        site = row["head"]
        steps = ", ".join(str(n) for n in site["steps"])
        return f'{title} · step {steps} · {site["symbol"]} in {site["path"]} · {site["status"]}'
    if row["kind"] == "capability":
        return f'{title} · {row["base_members"]} → {row["head_members"]} indexed members'
    return title


def render_html(rows):
    if not rows:
        return ""
    from .render import safe_text
    from .source_browser import citation
    h = lambda value: escape(safe_text(value))
    parts = ['<section id="guide-changes"><h2>Capabilities and walkthroughs to review</h2>']
    for row in rows:
        parts.append('<details><summary>' + h(summary(row)) + '</summary>')
        pointers = [row["pointer"]]
        if "catalog_pointer" in row:
            pointers.append(row["catalog_pointer"])
        parts.append('<p>' + ' · '.join(h(".qatlas.json#" + p) for p in pointers) + '</p>')
        if row["kind"] == "walkthrough anchor":
            for n, text in zip(row["head"]["steps"], row["head"]["instructions"]):
                parts.append(f'<blockquote>Step {n} · {h(text)}</blockquote>')
        for side in ("base", "head"):
            item = row[side]
            if item is None:
                continue
            if row["kind"] == "walkthrough anchor":
                site = citation(side, item["path"], item["line"]) if "line" in item else h(item["path"])
                parts.append(f'<p>{side.title()} · {site} · {h(item["status"])}</p>')
            elif row["base"] != row["head"]:
                parts.append(f'<details><summary>{side.title()} declaration</summary><pre class="listing">' +
                             h(json.dumps(item, indent=2, ensure_ascii=False, sort_keys=True)) + '</pre></details>')
        for key, side, caption in (("newly_indexed", "head", "Newly indexed"), ("no_longer_indexed", "base", "Previously indexed")):
            members = row.get(key, [])
            for item in members[:30]:
                site = citation(side, item["path"], item["line"])
                parts.append(f'<p>{caption} · {h(item["symbol"])} · {site}</p>')
            if len(members) > 30:
                parts.append(f'<p>{len(members)-30} additional {caption.lower()} members in the JSON review.</p>')
        parts.append('</details>')
    return ''.join([*parts, '</section>'])
