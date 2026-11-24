"""Trace source evidence for one q name along a bounded first-parent Git history."""
from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sys

from .comparison import captured_projection
from .index import APPLICATION_KINDS, candidate_definitions, labels
from .lineage import collect_lineage
from .repository import AtlasError, git, resolve
from .workspace import iter_snapshots

MAX_COMMITS = 100
MAX_SITES = 1000
EXCERPT = 1536
NAMED = {"binding", "named-table", "named-binding"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def first_parent_range(repo, base, head, limit):
    if not 1 <= limit <= MAX_COMMITS:
        raise AtlasError(f"--max-commits must be from 1 to {MAX_COMMITS}.")
    base, head = resolve(repo, base), resolve(repo, head)
    # The delimiter between fields is NUL; a commit subject can contain tabs.
    records = git(repo, "log", "-z", "--first-parent", "--no-notes", "--no-show-signature",
                  "--no-decorate", "--no-color", "--format=%H%x00%aI%x00%s", f"--max-count={limit+1}", head).split(b"\0")
    commits = []
    for i in range(0, len(records) - 1, 3):
        rev, date, subject = (s.decode("utf-8", "replace") for s in records[i:i+3])
        commits.append(dict(revision=rev, author_date=date, subject=subject))
        if rev == base:
            return list(reversed(commits))
    raise AtlasError(f"The baseline is outside the first {limit} first-parent changes available locally. "
                     "Choose a first-parent baseline, increase --max-commits or stage the missing Git history.")


def source_site(snap, path, span, owner, role, shape, context, text=None, content_digest=None):
    if text is None:
        begin, end = span["line"] - 1, span["end_line"] - 1
        parts = [s.encode() for s in snap.source_lines[path][begin:end+1]]
        parts[-1] = parts[-1][:span["end_column"] - 1]
        parts[0] = parts[0][span["column"] - 1:]
        text = b"\n".join(parts).decode()
    row = dict(path=path, blob=snap.blobs[path], owner=owner, role=role, line=span["line"], column=span.get("column", 1),
               end_line=span.get("end_line", span["line"]), excerpt=text[:EXCERPT], truncated=len(text) > EXCERPT,
               syntax_sha256=shape, context=context, _source=text)
    if content_digest:
        row["content_sha256"] = content_digest
    return row


def function_sites(snap, target, path, *, capability=False):
    sites = []
    pattern = {target: snap.config.get("capabilities", {}).get(target, [])} if capability else {}
    definitions = (d for d in snap.definitions.values() if target in d["capabilities"]) if capability else snap.groups.get(target, [])
    for d in definitions:
        if path and d["path"] != path:
            continue
        apps = []
        for phase, facts in [("body", d["facts"]), *((i["phase"], i["facts"]) for i in d.get("construction_inputs", []))]:
            for f in facts:
                if f["kind"] in APPLICATION_KINDS:
                    candidates = candidate_definitions(snap, d, f["target"])
                    apps.append((phase, f["kind"], f["target"], sorted((c["path"], c["ambiguous"]) for c in candidates)))
        scope = dict(processes=d["processes"], capabilities=[target] if capability else d["capabilities"], ambiguous=d["ambiguous"],
                     applications=[dict(phase=p, kind=k, target=t, candidates=matches) for p,k,t,matches in apps])
        capture = captured_projection(d)
        if capture:
            scope["captured_projection"] = capture
        sites.append(source_site(snap, d["path"], d, d["name"], "definition", d["shape_digest"], scope,
                                 d["source"], d["digest"]))
    for (file, name), records in snap.runtime_bindings.items():
        if (labels(name, pattern) if capability else name == target) and (not path or file == path):
            for r in records:
                guards = r.get("guards", [])
                context = {"guards": [g["syntax_sha256"] for g in guards]} if guards else {}
                site = source_site(snap, file, r, name, "guarded binding" if guards else "runtime binding",
                                   fingerprint(r["source"]), context, r["source"])
                if guards:
                    site["guards"] = guards
                sites.append(site)
    return sites


def data_sites(snap, target, kind, path):
    sites = []
    for file, statements in snap.top_level.items():
        if path and path != file:
            continue
        for stmt in statements:
            decl = stmt.get("table_declaration")
            if not decl:
                continue
            scope = dict(processes=labels(file, snap.config["processes"]))
            if kind == "table" and decl["name"] == target:
                sites.append(source_site(snap, file, decl, "<top level>", "table literal", decl["syntax_sha256"], scope))
            if kind == "field":
                for col in decl["columns"]:
                    if decl["name"] + "." + col["name"] == target:
                        sites.append(source_site(snap, file, col, "<top level>", "declared " + col["role"] + " column",
                                                 col["syntax_sha256"], dict(scope, declaration_ordinal=col["ordinal"])))
    for op in collect_lineage(snap, target)["operations"]:
        if path and path != op["path"]:
            continue
        inputs = [i for i in op["inputs"] if i["kind"] in NAMED]
        dest = op["destination"]
        scope = dict(processes=op["processes"], inputs=inputs, destination=dest, effect=op["effect"],
                     iterator_path=op.get("iterator_path", []), phase=op.get("phase"), construction_of=op.get("construction_of"))
        if kind == "table":
            if not any(i["name"] == target for i in inputs) and not (dest["kind"] in NAMED and dest["name"] == target):
                continue
            sites.append(source_site(snap, op["path"], op, op["function"], op["operation"], op["syntax_sha256"], scope))
        else:
            roles = []
            for c in op["columns"]:
                is_input = target in c["inputs"]
                is_output = (dest["kind"] in NAMED and c["output"] and target == dest["name"] + "." + c["output"])
                if is_input or is_output:
                    roles.append(dict(role=c["role"], output=c["output"], inputs=c["inputs"], syntax_sha256=c["syntax_sha256"],
                                      matches_input=is_input, matches_output=bool(is_output)))
            if roles:
                shape = fingerprint([op.get("selection_sha256", []), roles])
                scope["column_roles"] = [dict(role=r["role"], output=r["output"], inputs=r["inputs"],
                                              matches_input=r["matches_input"], matches_output=r["matches_output"]) for r in roles]
                sites.append(source_site(snap, op["path"], op, op["function"], op["operation"], shape, scope))
    return sites


def target_state(snap, target, kind, path):
    if kind in ("function", "capability"):
        sites = function_sites(snap, target, path, capability=kind == "capability")
    else:
        sites = data_sites(snap, target, kind, path)
    if len(sites) > MAX_SITES:
        raise AtlasError(f"More than {MAX_SITES} sites for {target} at {snap.revision[:12]}. Narrow the history with --path.")
    withheld_bindings = [dict(path=p, name=n) for p, n in sorted(snap.duplicates)
                         if (kind != "function" or n == target) and (not path or p == path)]
    if kind == "capability":
        pattern = {target: snap.config.get("capabilities", {}).get(target, [])}
        withheld_bindings = [r for r in withheld_bindings if labels(r["name"], pattern)]
    duplicate = [r["path"] for r in withheld_bindings] if kind == "function" else []
    unavailable = sorted(p for p in snap.unavailable if not path or p == path)
    sites.sort(key=lambda r: (r["path"], r["owner"], r["line"], r["column"], r["role"]))
    state = dict(revision=snap.revision, sites=sites, withheld_paths=unavailable, repeated_bindings=duplicate,
                 withheld_bindings=withheld_bindings)
    if kind == "capability":
        from .guide_changes import capability_declarations, pointer
        state["declaration"] = dict(manifest=".qatlas.json", blob=snap.manifest_blob,
                                    patterns_pointer=pointer("capabilities", target), catalog_pointer=pointer("catalog", target),
                                    value=capability_declarations(snap).get(target))
    return state


def keyed_sites(state):
    groups = defaultdict(list)
    for site in state["sites"]:
        groups[site["path"], site["owner"]].append(site)
    return groups


def site_signature(row):
    return (row["role"], row["syntax_sha256"], row.get("content_sha256"), row["context"])


def first_edit(left, right):
    """Locate the first differing source character even when it falls beyond the leading excerpt."""
    a, b = left["_source"], right["_source"]
    if a == b:
        return None
    offset = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    def locate(row, text):
        start = text.rfind("\n", 0, offset) + 1
        line = row["line"] + text.count("\n", 0, offset)
        column = (row["column"] if not start else 1) + len(text[start:offset].encode())
        end = text.find("\n", offset)
        end = len(text) if end < 0 else end
        left_edge, right_edge = max(start, offset - 65), min(end, offset + 135)
        excerpt_start_column = column - len(text[left_edge:offset].encode())
        if offset == len(text):
            focus = "end of source site"
        elif offset == end:
            focus = "line break"
        else:
            focus = "character"
        return dict(line=line, column=column, excerpt=text[left_edge:right_edge],
                    excerpt_start_column=excerpt_start_column, focus=focus,
                    clipped_left=left_edge > start, clipped_right=right_edge < end)
    return dict(before=locate(left, a), after=locate(right, b))


def transition(before, after, kind):
    a, b = keyed_sites(before), keyed_sites(after)
    changes = []
    old_gaps, new_gaps = (set(s["withheld_paths"]) | set(s["repeated_bindings"]) for s in (before, after))
    withheld_owners = {(r["path"], r["name"]) for state in (before, after) for r in state["withheld_bindings"]}
    for key in sorted(set(a) | set(b)):
        left, right = a[key], b[key]
        if [site_signature(s) for s in left] == [site_signature(s) for s in right]:
            continue
        uncertain = (key in withheld_owners or key[0] in old_gaps or key[0] in new_gaps or
                     any(s["role"] == "runtime binding" or s["context"].get("ambiguous") for s in left + right))
        if uncertain:
            label = "binding or source uncertain"
        elif not left:
            label = "source joined capability" if kind == "capability" else "source site introduced"
        elif not right:
            label = "source left capability" if kind == "capability" else "source site withdrawn"
        elif [(s["role"], s["syntax_sha256"]) for s in left] != [(s["role"], s["syntax_sha256"]) for s in right]:
            label = "q syntax changed"
        elif [s["context"] for s in left] != [s["context"] for s in right]:
            label = "source resolution or declared context changed"
        else:
            label = "layout or comments changed"
        change = dict(change=label, path=key[0], owner=key[1], before=left, after=right)
        if len(left) == len(right) == 1:
            focus = first_edit(left[0], right[0])
            if focus:
                change["first_edit"] = focus
        changes.append(change)
    if kind == "function" and len(changes) == 2 and len(before["sites"]) == len(after["sites"]) == 1:
        old, new = before["sites"][0], after["sites"][0]
        if (old["role"] == new["role"] == "definition" and old["syntax_sha256"] == new["syntax_sha256"] and
                {c["change"] for c in changes} == {"source site introduced", "source site withdrawn"}):
            changes = [dict(change="possible source move", path=new["path"], owner=new["owner"], before=[old], after=[new])]
    if before["repeated_bindings"] != after["repeated_bindings"]:
        changes.append(dict(change="repeated definitions changed", path=None, owner=None, before=[], after=[],
                            paths_before=before["repeated_bindings"], paths_after=after["repeated_bindings"]))
    if kind == "capability":
        a, b = before["declaration"], after["declaration"]
        if a["value"] != b["value"]:
            changes.insert(0, dict(change="capability declaration changed", path=".qatlas.json", owner=None,
                                   before=[], after=[], declarations=dict(before=a, after=b)))
        if before["withheld_bindings"] != after["withheld_bindings"]:
            def bindings(state):
                return [r["name"] + " in " + r["path"] for r in state["withheld_bindings"]]
            changes.append(dict(change="matching repeated bindings changed", path=None, owner=None, before=[], after=[],
                                paths_before=bindings(before), paths_after=bindings(after)))
    return changes


def build_history(repo, target, base, head="HEAD", *, kind="function", path=None, max_commits=25, cache=None):
    if kind not in {"function", "table", "field", "capability"} or not target:
        raise AtlasError("Supply a target name and a supported history kind.")
    repo = Path(repo).resolve()
    commits = first_parent_range(repo, base, head, max_commits)
    events, coverage = [], []
    first = last = analyzer = None
    with closing(iter_snapshots(repo, (c["revision"] for c in commits), cache)) as stream:
        for i, snap in enumerate(stream):
            commit = commits[i]
            state = target_state(snap, target, kind, path)
            analyzer = snap.analyzer
            if first is None:
                first = state
            else:
                changes = transition(last, state, kind)
                for row in last["sites"]:
                    row.pop("_source")
                if changes:
                    events.append(dict(**commit, parent=last["revision"], changes=changes))
            gaps = ("withheld_paths", "withheld_bindings")
            if last is None or any(state[k] != last[k] for k in gaps):
                coverage.append(dict(revision=snap.revision, **{k: state[k] for k in gaps}))
            last = state
            del snap
    for row in last["sites"]:
        row.pop("_source")
    return dict(schema_version=1, analyzer=analyzer, target=target, kind=kind, path=path,
                first_parent=True, transitions_examined=len(commits)-1, base=commits[0]["revision"],
                head=commits[-1]["revision"], commits=commits, baseline=first, head_state=last, events=events,
                coverage=coverage, limitations=[
                    "Comparisons cover committed source on the first-parent path. A merge is compared with its first parent.",
                    "Dynamic evaluation, deployment and data contents require runtime evidence. Source sites are candidates.",
                    "Unavailable source and repeated definitions can conceal changes. The baseline is the start of the selected range.",
                ] + (["Table and field histories cover direct named table literals and recognized q queries. "
                      "Dynamic schemas, computed columns, implicit fields and arbitrary writes can be absent. "
                      "Unqualified table-name symbols depend on the invocation namespace."] if kind in ("table","field") else []) +
                (["Capabilities use the catalog name and q name patterns declared at each revision. Membership can change through a source edit or a manifest edit.",
                  "Listed tests are declared identifiers. This source history does not establish that they ran or passed."] if kind == "capability" else []))


def add_commands(sub):
    from .cli import canonical, write_file
    from .history_view import render_html, render_text
    cmd = sub.add_parser("history", help="Follow a business capability, q function, dataset or field through committed source history.")
    cmd.add_argument("target", help="Exact capability name, q function, named dataset or qualified field.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--base", required=True, help="Inclusive first-parent baseline.")
    cmd.add_argument("--head", default="HEAD")
    cmd.add_argument("--kind", choices=("function", "table", "field", "capability"), default="function")
    cmd.add_argument("--path", help="Restrict source sites to this exact repository-relative q path.")
    cmd.add_argument("--max-commits", type=int, default=25, help="Maximum number of parent-to-child comparisons (1–100).")
    cmd.add_argument("--format", choices=("text", "html", "json"), default="text")
    cmd.add_argument("--html", type=Path)
    cmd.add_argument("--json", type=Path)
    def run(args):
        dests = [p.resolve() for p in (args.html, args.json, args.cache) if p]
        if len(set(dests)) != len(dests):
            raise AtlasError("Use distinct paths for outputs and the parse cache.")
        result = build_history(args.repo, args.target, args.base, args.head, kind=args.kind, path=args.path,
                               max_commits=args.max_commits, cache=args.cache)
        if args.html:
            write_file(args.html, render_html(result))
        if args.json:
            write_file(args.json, canonical(result))
        sys.stdout.write({"text":render_text, "html":render_html, "json":canonical}[args.format](result))
    cmd.set_defaults(action=run)
