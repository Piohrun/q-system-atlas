"""Model literal q startup bindings under an authored, revision-specific launch context."""
from collections import defaultdict
import hashlib
from pathlib import Path, PurePosixPath
import re

from .analyze import PASSIVE_LITERALS, Source, analyze_file, extract, field, line, qualify
from .index import APPLICATION_KINDS
from .repository import AtlasError

NAMESPACE = re.compile(r"(?:\.|(?:\.[A-Za-z][A-Za-z0-9_]*)+)")
TRIVIA = {"semicolon", "comment", "comment_block", "newline_extra", "shebang"}
MAX_LOADS = 256
MAX_ACTIONS = 20000


def _path(value, *, script):
    if not isinstance(value, str) or not value or not value.isprintable():
        raise AtlasError("Load contexts need printable repository-relative paths")
    path = PurePosixPath(value)
    if (path.is_absolute() or str(path) != value or ".." in path.parts or "\\" in value or ":" in value
            or (script and not value.endswith(".q"))):
        raise AtlasError(f"Invalid load context path {value!r}")
    return value


def validate_contexts(contexts, processes):
    if not isinstance(contexts, dict) or set(contexts) - processes.keys():
        raise AtlasError("Each load context must name a declared process")
    result = {}
    for process, config in sorted(contexts.items()):
        if not isinstance(config, dict) or set(config) - {"entrypoint", "preloads", "cwd", "namespace"}:
            raise AtlasError(f"Unexpected load context configuration for {process}")
        preloads = config.get("preloads", [])
        namespace = config.get("namespace", ".")
        if not isinstance(preloads, list) or len(preloads) >= MAX_LOADS:
            raise AtlasError("Process preloads must be a bounded ordered list of q files")
        if not isinstance(namespace, str) or not NAMESPACE.fullmatch(namespace):
            raise AtlasError(f"Invalid initial q namespace for {process}")
        result[process] = dict(entrypoint=_path(config.get("entrypoint"), script=True),
                               preloads=[_path(p, script=True) for p in preloads],
                               cwd=_path(config.get("cwd", "."), script=False), namespace=namespace)
    return result


def _program(data, root, namespace):
    """Read top-level statements in source order. Nested loads execute in their caller's namespace."""
    parsed = extract(data, root, initial_namespace=namespace)
    if parsed["withheld"]:
        return parsed
    source = Source(data)
    definitions = {(d["line"], d["column"]): d for d in parsed["definitions"]}
    actions = []
    for statement in root:
        nodes = list(statement) if statement.tag == "progn" else [statement]
        for node in nodes:
            if node.tag in TRIVIA:
                continue
            text = source.text(node)
            action = dict(line=line(node), column=int(node.get("scol")) + 1)
            actions.append(action)
            if node.tag == "system_command":
                command = source.text(field(node, "command"))
                arg = text[len(command):].strip()
                if command == "\\d" and NAMESPACE.fullmatch(arg):
                    namespace = arg
                    action.update(kind="namespace", namespace=arg)
                    continue
                if command == "\\l" and re.fullmatch(r"(?:\./)?[A-Za-z0-9_./+-]+\.q", arg):
                    action.update(kind="load", target=arg, namespace=namespace)
                    continue
            lhs, rhs = field(node, "parameter1"), field(node, "parameter2")
            if lhs is not None and lhs.tag == "variable" and rhs is not None and source.text(field(node, "function")) == ":":
                name = qualify(namespace, source.text(lhs))
                if rhs.tag == "func_definition":
                    definition = definitions.get((line(lhs), int(lhs.get("scol")) + 1))
                    if definition:
                        calls = [{k: f[k] for k in ("target", "line", "column", "resolution") if k in f} for f in definition["facts"]
                                 if f["kind"] in APPLICATION_KINDS]
                        action.update(kind="function", name=name, digest=definition["digest"], applications=calls)
                        continue
                passive_table = False
                if rhs.tag == "table_definition":
                    from .schema_literals import literal_declaration
                    shape = literal_declaration(source, name, rhs)
                    cols = shape["columns"]
                    passive_table = (shape["complete_columns"] and bool(cols) and
                                     len({c["name"] for c in cols}) == len(cols) and all(c["q_type"] for c in cols))
                if rhs.tag in PASSIVE_LITERALS or passive_table:
                    action.update(kind="data", name=name, digest=hashlib.sha256(source.text(rhs).encode()).hexdigest())
                    continue
            action.update(kind="stop", expression=text[:320], truncated=len(text) > 320,
                          reason="This startup expression can change bindings, the working directory or control flow.")
    return {"actions": actions, "withheld": False}


def model_contexts(snap, read, library):
    """Compile each distinct (blob, starting namespace) at most once in this revision."""
    programs = {}
    results = {}
    for process, config in snap.config.get("load_contexts", {}).items():
        loads, gaps = [], []
        timeline = defaultdict(list)
        actions_seen = 0
        def visit(path, namespace, stack, via):
            nonlocal actions_seen
            load = dict(path=path, namespace=namespace, via=via)
            if path in snap.partial_sources:
                load["partial_source"] = snap.partial_sources[path]
            loads.append(load)
            if path in stack:
                reason = "Literal load cycle."
            elif len(loads) > MAX_LOADS:
                reason = "Declared startup exceeds the load limit."
            elif path not in snap.blobs or path in snap.unavailable:
                reason = "Script absent or unavailable in this revision."
            else:
                reason = None
            if reason:
                gaps.append(dict(path=path, line=1, reason=reason, via=via))
                return
            key = snap.blobs[path], namespace
            if key not in programs:
                programs[key] = analyze_file(read(key[0]), library, extractor=lambda data, root: _program(data, root, namespace))
            program = programs[key]
            if program.get("withheld"):
                gaps.extend(dict(path=path, line=n["line"], reason=n["message"]) for n in program["diagnostics"])
                return
            for action in program["actions"]:
                actions_seen += 1
                loc = dict(path=path, line=action["line"], column=action["column"])
                if actions_seen > MAX_ACTIONS:
                    gaps.append(dict(loc, reason="Declared startup exceeds the statement limit."))
                    return
                kind = action["kind"]
                if kind == "load":
                    target = PurePosixPath(action["target"])
                    if target.is_absolute() or ".." in target.parts:
                        gaps.append(dict(loc, expression=action["target"], reason="Load path depends on deployment path mapping."))
                    else:
                        visit(str(PurePosixPath(config["cwd"]) / target), action["namespace"], stack + (path,), loc)
                elif kind in {"function", "data"}:
                    item = dict(action, path=path, blob=snap.blobs[path])
                    timeline[item.pop("name")].append(item)
                elif kind == "stop":
                    gaps.append(dict(loc, expression=action["expression"], truncated=action["truncated"], reason=action["reason"]))
                if gaps:
                    return
        for path in [*config["preloads"], config["entrypoint"]]:
            visit(path, config["namespace"], (), None)
            if gaps:
                break
        bindings = []
        for name, items in sorted(timeline.items()):
            last = items[-1]
            sites = [{k: v for k, v in item.items() if k != "applications"} for item in items]
            applications = []
            if not gaps:
                for call in last.get("applications", []):
                    target = timeline.get(call["target"])
                    dest = target[-1] if target else None
                    candidate = ({k: dest[k] for k in ("path", "line", "column", "kind")} if dest else None)
                    if call.get("resolution") == "qsql-column-or-binding":
                        applications.append(dict(call, declared_target=None, candidate_binding=candidate))
                    else:
                        applications.append(dict(call, declared_target=candidate))
            bindings.append(dict(name=name, declarations=sites, selected=sites[-1] if not gaps else None,
                                 applications=applications))
        results[process] = dict(config=config, manifest_blob=snap.manifest_blob, loads=loads, bindings=bindings, gaps=gaps, complete=not gaps)
    return results


def context_diff(base, head):
    rows = []
    for process in sorted(base.keys() | head.keys()):
        before, after = base.get(process), head.get(process)
        if before == after:
            continue
        def choices(context):
            return {b["name"]: b["selected"] for b in context["bindings"]} if context else {}
        old, new = choices(before), choices(after)
        def identity(entry):
            return tuple(entry[k] for k in ("path", "kind", "digest")) if entry else None
        changes = [dict(name=name, base=old.get(name), head=new.get(name))
                   for name in sorted(old.keys() | new.keys()) if identity(old.get(name)) != identity(new.get(name))]
        old_config, new_config = before and before["config"], after and after["config"]
        old_gaps, new_gaps = before and before["gaps"], after and after["gaps"]
        orders = [[(load["path"], load["namespace"]) for load in ctx["loads"]] if ctx else [] for ctx in (before, after)]
        if changes or old_config != new_config or old_gaps != new_gaps or orders[0] != orders[1]:
            rows.append(dict(process=process, base_config=old_config, head_config=new_config,
                             base_manifest=before and before["manifest_blob"], head_manifest=after and after["manifest_blob"],
                             base_gaps=old_gaps, head_gaps=new_gaps, base_order=orders[0], head_order=orders[1], bindings=changes))
    return rows


def context_lines(contexts):
    lines = []
    for process, ctx in sorted(contexts.items()):
        lines.append(f'{process} · entrypoint {ctx["config"]["entrypoint"]} · cwd {ctx["config"]["cwd"]}')
        for load in ctx["loads"]:
            lines.append(f'  Load {load["path"]} in {load["namespace"]}')
            if load.get("partial_source"):
                from .script_text import prefix_message
                lines.append("    " + prefix_message(load["partial_source"]))
        for binding in ctx["bindings"]:
            last = binding["selected"]
            if last:
                lines.append(f'  {binding["name"]} · {last["kind"]} · {last["path"]}:{last["line"]}')
                for call in binding["applications"]:
                    if call.get("resolution") == "qsql-column-or-binding":
                        possible = call["candidate_binding"]
                        location = f' at {possible["path"]}:{possible["line"]}' if possible else ""
                        lines.append(f'    qSQL operator at line {call["line"]} · table column or {call["target"]}{location}')
                        continue
                    dest = call["declared_target"]
                    loc = f'{dest["kind"]} in {dest["path"]}:{dest["line"]}' if dest else "unknown in this context"
                    lines.append(f'    Application at line {call["line"]} · {call["target"]} · {loc}')
        lines.extend(f'  Stopped at {gap["path"]}:{gap["line"]} · {gap["reason"]}' for gap in ctx["gaps"])
    return lines


def command(args):
    from .cli import canonical
    from .render import safe_text
    from .workspace import snapshot
    snap = snapshot(args.repo, args.ref, args.cache)
    contexts = snap.load_contexts
    if args.process:
        if args.process not in contexts:
            raise AtlasError(f"No declared load context for {args.process}")
        contexts = {args.process: contexts[args.process]}
    if args.format == "json":
        print(canonical(dict(revision=snap.revision, contexts=contexts)), end="")
    else:
        lines = context_lines(contexts) or ["No process launch context was declared at this revision."]
        print(safe_text("\n".join(["Conditional on the declared startup and working directory.", *lines])))


def add_commands(sub):
    cmd = sub.add_parser("load-context", help="Follow a process's declared q startup in source order.")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--process", help="Show one declared process.")
    cmd.add_argument("--format", choices=("text", "json"), default="text")
    cmd.set_defaults(action=command)


def change_lines(rows):
    lines = []
    for row in rows:
        process = row["process"]
        for side in ("base", "head"):
            order = row[side + "_order"]
            paths = " → ".join(f"{path} ({ns})" for path, ns in order)
            lines.append(f'{process} · {side} startup · {paths or "no declaration"}')
            for gap in row[side + "_gaps"] or []:
                lines.append(f'  {side} stopped at {gap["path"]}:{gap["line"]} · {gap["reason"]}')
        for item in row["bindings"]:
            labels = []
            for side in ("base", "head"):
                site = item[side]
                labels.append(f'{site["path"]}:{site["line"]} ({site["kind"]})' if site else "no selected declaration")
            lines.append(f'  {item["name"]} · {labels[0]} → {labels[1]}')
    return lines
