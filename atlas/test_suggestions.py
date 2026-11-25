"""Export a CI-friendly candidate list from the source-backed test plan."""
from collections import defaultdict


def build(review, base, head):
    suggestions = defaultdict(set)
    plan = review["test_plan"]
    binding_states = {"ci-commit", "resq-commit"}
    for side in ("base", "head"):
        run = plan["runs"].get(side) or {}
        if run.get("revision_binding") not in binding_states:
            continue
        tests = {row["id"]: row for row in run["tests"] if row.get("file") in head.blobs}
        for change in plan["bindings"]:
            detail = change.get(side) or {}
            refs = [(test, "executed changed function") for test in detail.get("direct", ())]
            refs.extend((test, f'executed possible {edge["kind"]}') for edge in detail.get("related", ())
                        for test in edge["tests"])
            refs.extend((test, "declared capability case") for decl in detail.get("declarations", ())
                        for test in decl["executions"])
            for test, reason in refs:
                if test in tests:
                    suggestions[tests[test]["file"]].add((side, test, reason, change["name"]))
    paths = sorted({row["path"] for row in review["changes"] if row.get("head")
                    and row["basis"] != "Layout or comments changed" and row["status"] != "uncertain"})
    files = [dict(path=path, source_changed=base.blobs.get(path) != head.blobs[path],
                  reasons=[dict(side=side, test_id=tid, reason=why, function=name)
                           for side, tid, why, name in sorted(reasons)])
             for path, reasons in sorted(suggestions.items())]
    return dict(schema_version=1, base=base.revision, head=head.revision, advisory=True, test_files=files,
                mutation_source_files=paths, full_suite="Retain the existing full-suite gate. Run these files first for faster feedback.")


def render(model):
    from .render import _h
    files = model["test_files"]
    if not files:
        return ""
    rows = []
    for row in files[:30]:
        why = ", ".join(sorted({entry["reason"] for entry in row["reasons"]}))
        edited = " · test file edited since base" if row["source_changed"] else ""
        rows.append(f'<li><code>{_h(row["path"])}</code> · {_h(why)}{edited}</li>')
    extra = f'<p>Showing 30 of {len(files)} suggested files. See review JSON for the complete list.</p>' if len(files) > 30 else ""
    return '<section id="test-suggestions"><h2>Test files to run first</h2><p>' + _h(model["full_suite"]) + '</p><ul>' + "".join(rows) + '</ul>' + extra + '</section>'
