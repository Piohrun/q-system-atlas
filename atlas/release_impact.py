"""Explain process-level differences between two committed, declared deployments."""
from collections import defaultdict
import hashlib
import json

from .index import facts_with_application_gaps, labels


FORMAT = "qatlas-release-v1"
SIDES = ("base", "head")
IPC_CALLBACKS = {".z.pg", ".z.ps", ".z.po", ".z.pc", ".z.pw", ".z.ph", ".z.pp", ".z.ws", ".z.wo", ".z.wc"}
MAX_EXAMPLES = 50

ADVICE = {
    "uncertain": "Verify the missing inputs and runtime bindings against the deployed instance before choosing a release action.",
    "added-process": "Review provisioning, startup configuration and peer compatibility for the new role.",
    "removed-process": "Review traffic, subscriptions and retained state before retiring this role.",
    "restart-review": "Review the restart or migration runbook, including state recovery, subscriptions and compatibility with peers.",
    "reload-review": "A targeted function reload is a candidate. Check live callbacks, projections and dispatch tables for captured values, then validate the reload in staging.",
    "contract-review": "Check compatibility with each affected peer and coordinate rollout order.",
    "layout-only": "Committed bytes changed. Confirm the unchanged indexed syntax and deployment policy before deciding whether to roll out the artifact.",
    "no-known-change": "The declared inputs match. Verify the deployed instance and any runtime changes before deciding to skip a rollout.",
}
KNOWN_ACTIONS = {"restart-review", "contract-review", "added-process", "removed-process"}


def flag_incomplete(row, advice=None):
    row["incomplete_evidence"] = True
    if row["status"] not in KNOWN_ACTIONS:
        row["status"] = "uncertain"
        row["advice"] = advice or ADVICE["uncertain"]


def _json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(kind, value):
    return hashlib.sha256(_json([FORMAT, kind, value]).encode()).hexdigest()


def _location(path, row=None):
    row = row or {}
    return dict(path=path, **{k: row[k] for k in ("line", "column") if row.get(k)})


def _syntax_file(snap, path, definitions):
    """Preserve execution order but keep coordinates out of the digest."""
    events = []
    for stmt in snap.top_level.get(path, ()):
        # System commands can consume the raw suffix, including whitespace.
        signature = stmt.get("syntax_sha256") or stmt["text"]
        events.append((stmt["line"], stmt.get("column", 1), ["startup", signature]))
    for d in definitions:
        is_projection = bool(d.get("projection"))
        kind = "projection" if is_projection else "function"
        events.append((d["line"], d["column"], [kind, d["name"], d.get("assignment_operator", ":"), d["shape_digest"]]))
    sequence = [item for _, _, item in sorted(events, key=lambda item: item[:2])]
    header = next(iter(snap.source_lines.get(path, ())), "")
    if header.startswith("#!"):
        sequence.insert(0, ["interpreter", header])
    # The skeleton keeps declaration order and every executed startup expression.
    # Only direct lambda bodies may vary in a candidate for targeted reload.
    skeleton = [item[:-1] if item[0] == "function" else item for item in sequence]
    return _digest("file syntax", sequence), _digest("file startup", skeleton)


def _table_fields(table):
    return [table["complete_columns"], [
        [column["name"], column["role"], column["ordinal"], column["q_type"], column["attribute"],
         None if column["q_type"] else column["syntax_sha256"]]
        for column in table["columns"]]]


def _startup_names(ctx):
    names = defaultdict(set)
    for binding in ctx.get("bindings", ()):
        for point in binding["declarations"]:
            names[point["path"], point["line"], point["column"]].add(binding["name"])
    return names


def _handler_dependencies(ctx, definitions, add):
    """Follow named applications selected by the declared startup sequence."""
    bindings = {binding["name"]: binding for binding in ctx.get("bindings", ())}
    for handler in sorted(IPC_CALLBACKS & bindings.keys()):
        visited = {handler}
        pending = [handler]
        while pending:
            owner = bindings[pending.pop()]
            for call in owner["applications"]:
                target = call["target"]
                point = call.get("declared_target")
                if target in visited or not point or point["kind"] != "function":
                    continue
                visited.add(target)
                pending.append(target)
                key = point["path"], point["line"], point["column"]
                definition = definitions.get(key)
                if definition:
                    add("IPC handler dependency", f"{handler} → {target}", definition["shape_digest"],
                        point["path"], point)


def _contracts(snap, process, paths, definitions, ctx, wires, startup_names):
    """Candidate interfaces in source, without assuming the message's runtime schema."""
    values, sites = defaultdict(set), {}
    def add(kind, name, value, path, position=None):
        values[kind, name].add(_json(value))
        sites.setdefault((kind, name), _location(path, position))

    deploy = snap.config.get("deployment", {})
    for name, spec in deploy.get("tables", {}).get(process, {}).items():
        add("declared table", name, spec, ".qatlas.json")
    for name, peer in deploy.get("ipc_aliases", {}).get(process, {}).items():
        add("declared IPC peer", name, peer, ".qatlas.json")

    for name, wire in sorted(wires.items()):
        add("wire contract", name, [wire["path"], wire.get("sha256"), wire["consumers"]], wire["path"])

    by_position = {}
    for path in sorted(paths):
        for stmt in snap.top_level.get(path, ()):
            table = stmt.get("table_declaration")
            if table:
                names = startup_names[path, stmt["line"], stmt.get("column", 1)] or {table["name"]}
                for name in sorted(names):
                    add("table schema", name, _table_fields(table), path, table)
        for d in definitions.get(path, ()):
            key = path, d["line"], d["column"]
            by_position[key] = d
            names = startup_names[key] or {d["name"]}
            for name in sorted(names & IPC_CALLBACKS):
                # Arbitrary q handlers have no static wire type; the body change
                # is a reason to review compatibility, not proof it broke.
                add("IPC handler source", name, d["shape_digest"], path, d)
            for fact in d["facts"]:
                if fact["kind"] == "possible-async-ipc":
                    add("possible IPC method", fact["target"], True, path, fact)
    _handler_dependencies(ctx, by_position, add)
    return {key: sorted(items) for key, items in values.items()}, sites


class _Revision:
    def __init__(self, snap, inventories):
        self.snap = snap
        self.inventories = inventories
        self.by_path = defaultdict(list)
        self.paths = defaultdict(set)
        self.syntax = {}
        self.first_diagnostic = {}
        for note in snap.diagnostics:
            self.first_diagnostic.setdefault(note["path"], note)
        self.duplicates = defaultdict(list)
        for path, name in sorted(snap.duplicates):
            self.duplicates[path].append(name)
        for (path, _), definition in sorted(snap.definitions.items()):
            self.by_path[path].append(definition)
        for path in sorted(snap.blobs):
            for process in labels(path, snap.config.get("processes", {})):
                self.paths[process].add(path)

    def process(self, name, mapping):
        snap = self.snap
        if name not in snap.config.get("processes", {}):
            return None
        extra = self.inventories.get(name, {})
        ctx = snap.load_contexts.get(name, {})
        gaps = list(extra.get("gaps", ()))
        analysis_gaps = []
        if not extra.get("declared_complete"):
            gaps.append({"reason": "Deployment input inventory has not been declared complete."})
        if not ctx:
            gaps.append({"reason": "This process has no declared startup context.", "path": ".qatlas.json"})
        gaps.extend(ctx.get("gaps", ()))
        loads = [{k: row[k] for k in ("path", "namespace")} for row in ctx.get("loads", ())]
        known_load_sites = {(via["path"], via["line"], via["column"]) for row in ctx.get("loads", ()) if isinstance(via := row.get("via"), dict)}
        qpaths = self.paths[name] | {row["path"] for row in loads}
        files, syntax, skeleton = {}, {}, {}
        captures = defaultdict(list)
        for path in sorted(qpaths):
            raw = snap.hashes.get(path)
            files["q", path] = {"sha256": raw, "mode": getattr(snap, "modes", {}).get(path)}
            if raw is None:
                files["q", path]["unread_blob"] = snap.blobs.get(path)
            if path in snap.unavailable or raw is None:
                note = self.first_diagnostic.get(path, {})
                gaps.append(dict(reason=note.get("message", "Selected q source is absent or unavailable for analysis."),
                                 **_location(path, note)))
                continue
            if path in self.duplicates:
                analysis_gaps.append(dict(reason="Repeated definitions are withheld from the file syntax index.", path=path))
            if path not in self.syntax:
                self.syntax[path] = _syntax_file(snap, path, self.by_path[path])
            syntax[path], skeleton[path] = self.syntax[path]
            for d in self.by_path[path]:
                target = (d.get("projection") or {}).get("target")
                if target:
                    captures[target].append((d["name"], _location(path, d), "captures"))
                if not mapping and path not in self.paths[name]:
                    for fact in facts_with_application_gaps(d):
                        if fact["kind"].startswith("unresolved-"):
                            analysis_gaps.append(dict(reason=f'Loaded function {d["name"]} has a {fact["kind"]} site for {fact["target"]}.',
                                                      **_location(path, fact)))
            for stmt in snap.top_level.get(path, ()):
                binding = stmt.get("runtime_binding")
                if binding:
                    target = stmt.get("possible_projection_target")
                    if target:
                        captures[target].append((binding, _location(path, stmt), "may capture"))
                    for fact in stmt.get("startup_facts", ()):
                        if fact["kind"] == "binding-reference":
                            captures[fact["target"]].append((binding, _location(path, fact), "may capture"))
            for site in snap.load_sites.get(path, ()):
                if (path, site["line"], site["column"]) not in known_load_sites:
                    gaps.append(dict(reason="This load or system expression is outside the resolved startup sequence.",
                                     **_location(path, site)))
        for path, record in sorted(extra.get("assets", {}).items()):
            files["asset", path] = record

        wires = extra.get("contracts", {})
        startup_names = _startup_names(ctx)
        contracts, contract_sites = _contracts(snap, name, qpaths, self.by_path, ctx, wires, startup_names)
        for wire_name, wire in sorted(wires.items()):
            if not wire.get("sha256"):
                gaps.append(dict(reason=f"The declared wire contract {wire_name} has no content digest.", path=wire["path"]))
        if mapping.get("limited"):
            analysis_gaps.append(dict(reason="The process dependency map exceeded its analysis bound."))
        unique = list({_json(row): row for row in gaps}.values())
        analysis_gap_count = len(analysis_gaps) + mapping.get("gap_count", 0)
        for evidence in mapping.get("gaps", ()):
            description = evidence["kind"]
            if evidence.get("target"):
                description += f' ({evidence["target"]})'
            analysis_gaps.append(dict(reason=f'{description}. {evidence["reason"]}',
                                     **{k: evidence[k] for k in ("path", "line", "column", "pointer") if k in evidence}))
        options = dict(launch_flags=extra.get("launch_flags", []), runtime_id=extra.get("runtime_id"))
        startup = dict(config=ctx.get("config"), loads=loads)
        fingerprint_options = dict(options)
        pins = snap.config.get("release_inputs", {}).get(name, {}).get("external_contracts", {})
        if pins:
            fingerprint_options["external_contracts"] = pins
            for alias, pin in pins.items():
                contracts["external contract pin", alias] = [_json(pin)]
                contract_sites["external contract pin", alias] = {"path": ".qatlas.json"}
        assets = [[kind, path, val] for (kind, path), val in sorted(files.items())]
        side = dict(revision=snap.revision, path_count=len(files), complete=not unique and bool(ctx.get("complete")),
                    startup_complete=bool(ctx.get("complete")), declared_complete=bool(extra.get("declared_complete")),
                    gaps=unique[:MAX_EXAMPLES], gap_count=len(unique), load_order=loads, **options,
                    analysis_gaps=analysis_gaps[:MAX_EXAMPLES], analysis_gap_count=analysis_gap_count,
                    semantic_sha256=_digest("q syntax and startup", [name, startup, syntax]),
                    release_sha256=_digest("declared deployment", [name, startup, fingerprint_options, assets]),
                    contract_sha256=_digest("candidate interfaces", [[*key, val] for key, val in sorted(contracts.items())]),
                    topology_sha256=mapping.get("sha256"))
        return dict(side=side, files=files, syntax=syntax, skeleton=skeleton, startup=startup,
                    contracts=contracts, sites=contract_sites, options=options, wires=wires, ctx=ctx,
                    captures=captures, startup_names=startup_names)


def _reason(kind, message, base=None, head=None, **other):
    row = dict(kind=kind, message=message, **other)
    if base:
        row["base"] = base
    if head:
        row["head"] = head
    return row


def _file_changes(old, new):
    rows = []
    for kind, path in sorted(old.keys() | new.keys()):
        left, right = old.get((kind, path), {}), new.get((kind, path), {})
        if left != right:
            rows.append(dict(kind=kind, path=path, base=left.get("sha256"), head=right.get("sha256"),
                             base_mode=left.get("mode"), head_mode=right.get("mode"),
                             base_unread_blob=left.get("unread_blob"), head_unread_blob=right.get("unread_blob")))
    return rows


def _point_in_file(snap, path, definitions):
    entries = [*definitions.get(path, ()), *snap.top_level.get(path, ())]
    return _location(path, min(entries, key=lambda row: (row["line"], row.get("column", 1)), default=None))


def _reload_hazards(path, changed, models):
    hazards = []
    for side, model in zip(SIDES, models):
        for target in sorted(changed):
            for owner, site, certainty in model["captures"][target]:
                hazards.append(_reason("captured-function", f'{owner} {certainty} {target} during startup. Check whether this binding must be rebuilt.',
                                       **{side: site}))
        for binding in model["ctx"].get("bindings", ()):
            history = binding["declarations"]
            touched = [point for point in history if point["path"] == path and point["kind"] == "function"]
            if len(history) > 1 and touched:
                hazards.append(_reason("redefined-binding", f'{binding["name"]} is defined more than once during startup. Reloading one file can change which definition wins.',
                                       **{side: _location(path, touched[-1])}))
    return hazards


def _changes(old, new, revisions, files):
    reasons = []
    if old is None or new is None:
        status = "added-process" if new else "removed-process"
        return status, [_reason(status, f"Process declaration {'added in head' if new else 'removed at head'}.")]
    if old["startup"] != new["startup"]:
        reasons.append(_reason("startup-order", "The declared launch configuration or ordered q loads changed.",
                               {"path": ".qatlas.json"}, {"path": ".qatlas.json"}))
    for key in ("launch_flags", "runtime_id"):
        if old["options"][key] != new["options"][key]:
            reasons.append(_reason("runtime", f"Declared {key.replace('_', ' ')} changed.", {"path": ".qatlas.json"}, {"path": ".qatlas.json"}))
    wire_paths = {wire["path"] for model in (old, new) for wire in model["wires"].values()}
    for file in files:
        kind, path = file["kind"], file["path"]
        file_key = kind, path
        base = _point_in_file(revisions[0].snap, path, revisions[0].by_path) if file_key in old["files"] else None
        head = _point_in_file(revisions[1].snap, path, revisions[1].by_path) if file_key in new["files"] else None
        if kind == "asset":
            if file["base_mode"] and file["head_mode"] and file["base_mode"] != file["head_mode"]:
                reasons.append(_reason("deployment-input", f"Git mode changed for declared deployment input {path}.", base, head))
            else:
                kind = "contract-artifact" if path in wire_paths else "deployment-input"
                reasons.append(_reason(kind, f"Declared deployment input changed in {path}.", base, head))
        elif file_key not in old["files"] or file_key not in new["files"] or file["base_mode"] != file["head_mode"]:
            reasons.append(_reason("source-set", f"Selected q path or its Git mode changed: {path}.", base, head))
        elif (path not in old["syntax"] or path not in new["syntax"]
              or any(path in rev.duplicates for rev in revisions)):
            reasons.append(_reason("unavailable-source", f"Changed q bytes could not be compared as syntax in {path}.", base, head))
        elif old["syntax"][path] == new["syntax"][path]:
            reasons.append(_reason("layout", f"Bytes changed in {path}. Indexed q syntax stayed the same.", base, head))
        elif old["skeleton"][path] != new["skeleton"][path]:
            reasons.append(_reason("startup-source", f"Startup expressions or the ordered function declarations changed in {path}.", base, head))
        else:
            changed = set()
            baseline = {d["name"]: d for d in revisions[0].by_path[path]}
            for target in revisions[1].by_path[path]:
                prior = baseline.get(target["name"])
                if prior and prior["shape_digest"] != target["shape_digest"]:
                    names = {target["name"]}
                    for model, definition in ((old, prior), (new, target)):
                        names.update(model["startup_names"].get((path, definition["line"], definition["column"]), ()))
                    changed.update(names)
                    callbacks = sorted(name for name in names if name.startswith(".z."))
                    label = ", ".join(callbacks) if callbacks else target["name"]
                    hook = bool(callbacks)
                    reasons.append(_reason("handler" if hook else "function-body",
                                           f'{"Callback" if hook else "Function"} {label} changed in {path}.',
                                           _location(path, prior), _location(path, target)))
            reasons.extend(_reload_hazards(path, changed, (old, new)))
            # Evaluating a whole q file can reinitialise live state even when
            # every top-level expression except a single lambda stayed identical.
            if any(any(not s["text"].startswith("\\d ") for s in rev.snap.top_level.get(path, ())) for rev in revisions):
                reasons.append(_reason("reload-side-effects", f"Reloading {path} would also evaluate its other startup expressions.", base, head))

    for key in sorted(old["contracts"].keys() | new["contracts"].keys()):
        if old["contracts"].get(key) == new["contracts"].get(key):
            continue
        before, after = old["sites"].get(key), new["sites"].get(key)
        if key[0] == "wire contract":
            a, b = old["wires"].get(key[1]), new["wires"].get(key[1])
            if a and b and a["path"] == b["path"] and a["consumers"] == b["consumers"] and not (a["sha256"] and b["sha256"]):
                continue
        if key[0] == "IPC handler dependency" and not all(model["ctx"].get("complete") for model in (old, new)):
            continue
        if bool(before) != bool(after):
            visible = before or after
            other = revisions[1 if before else 0]
            if visible["path"] in other.snap.unavailable or visible["path"] in other.duplicates:
                continue
        reasons.append(_reason("interface", f'{key[0].capitalize()} {key[1]} changed.', before, after))
    status = _status(reasons)
    if (status == "no-known-change" and old["side"]["complete"] and new["side"]["complete"]
            and old["side"]["release_sha256"] != new["side"]["release_sha256"]):
        reasons.append(_reason("deployment-input", "The declared deployment fingerprint changed. Inspect the modeled inputs and changed files."))
        status = "restart-review"
    return status, reasons


def _status(reasons):
    kinds = {row["kind"] for row in reasons}
    if kinds & {"startup-order", "runtime", "deployment-input", "source-set", "startup-source", "handler",
                "reload-side-effects", "captured-function", "redefined-binding"}:
        return "restart-review"
    if kinds & {"interface", "peer-interface"}:
        return "contract-review"
    if "unavailable-source" in kinds:
        return "uncertain"
    if "function-body" in kinds:
        return "reload-review"
    return "layout-only" if "layout" in kinds else "no-known-change"


def compare(base, head, map_delta, inputs=None):
    """Describe committed source changes; the caller may attach instance receipts separately."""
    inputs = inputs or {}
    revisions = [_Revision(snapshot, inputs.get(side, {})) for snapshot, side in zip((base, head), SIDES)]
    mappings = {row["name"]: row for row in map_delta.get("scopes", ()) if row["scope_kind"] == "process"}
    names = sorted(base.config.get("processes", {}).keys() | head.config.get("processes", {}).keys())
    rows, interfaces = {}, set()
    wires = [dict(), dict()]
    for name in names:
        mapping = mappings.get(name, {})
        old, new = [rev.process(name, mapping.get(side, {})) for side, rev in zip(SIDES, revisions)]
        for registry, model in zip(wires, (old, new)):
            if model:
                for wire_name, spec in model["wires"].items():
                    registry[name, wire_name] = spec
        files = _file_changes(old["files"] if old else {}, new["files"] if new else {})
        status, reasons = _changes(old, new, revisions, files)
        if any(row["kind"] == "interface" for row in reasons) or (status in {"added-process", "removed-process"} and (old or new)["contracts"]):
            interfaces.add(name)
        rows[name] = dict(process=name, status=status, advice=ADVICE[status], reasons=reasons, changed_files=files,
                          base=old and old["side"], head=new and new["side"], peers=[])
    # An alias says that two roles may exchange messages. Either end can
    # introduce a compatibility change, even when the other role's bytes match.
    connections = set()
    for snap in (base, head):
        for process, aliases in snap.config.get("deployment", {}).get("ipc_aliases", {}).items():
            connections.update((process, peer) for peer in aliases.values() if process != peer)
    for a, b in sorted(connections):
        for name, peer in ((a, b), (b, a)):
            row = rows[name]
            if peer in interfaces and peer not in row["peers"]:
                row["peers"].append(peer)
                row["reasons"].append(_reason("peer-interface", f"Declared IPC peer {peer} has a candidate interface change. Check compatibility.", peer=peer))
                if row["status"] in {"no-known-change", "layout-only", "reload-review"}:
                    row["status"] = "contract-review"
    for publisher, wire_name in sorted(wires[0].keys() | wires[1].keys()):
        old, new = [registry.get((publisher, wire_name), {}) for registry in wires]
        for side, wire in (("base", old), ("head", new)):
            if wire and not wire.get("sha256"):
                for consumer in set(wire["consumers"]) - {publisher}:
                    model = rows[consumer][side]
                    model["complete"] = False
                    model["gap_count"] += 1
                    if len(model["gaps"]) < MAX_EXAMPLES:
                        model["gaps"].append(dict(path=wire["path"], reason=f"Peer {publisher} has no verified artifact for {wire_name}."))
        if old == new:
            continue
        previous, current = set(old.get("consumers", ())), set(new.get("consumers", ()))
        changed_artifact = (old.get("path") != new.get("path") or
                            (old.get("sha256") and new.get("sha256") and old["sha256"] != new["sha256"]))
        affected = previous | current if changed_artifact else previous ^ current
        for consumer in sorted(affected):
            if consumer == publisher:
                continue
            row = rows[consumer]
            if publisher not in row["peers"]:
                row["peers"].append(publisher)
            row["reasons"].append(_reason("peer-interface", f"{publisher} changed the declared wire contract {wire_name} or its consumer list.",
                                          _location(old["path"]) if old else None,
                                          _location(new["path"]) if new else None, peer=publisher))
            if row["status"] in {"no-known-change", "layout-only", "reload-review"}:
                row["status"] = "contract-review"
    for row in rows.values():
        row["peers"].sort()
        row["source_status"] = row["status"]
        row["advice"] = ADVICE[row["status"]]
        models = [row[side] for side in SIDES if row[side]]
        closure_gap = any(not model["complete"] for model in models)
        row["incomplete_evidence"] = closure_gap or any(model["analysis_gap_count"] for model in models)
        if closure_gap:
            flag_incomplete(row)
    wire_artifacts = {side: [dict(process=process, contract=contract, path=value["path"], sha256=value.get("sha256"))
                             for (process, contract), value in sorted(registry.items())]
                      for side, registry in zip(SIDES, wires)}
    return dict(schema_version=1, algorithm=FORMAT, base=base.revision, head=head.revision, advisory=True,
                wire_artifacts=wire_artifacts,
                scope_note="Fingerprints cover committed source, declared inputs and candidate interfaces. Live bindings, state and the deployment actually running need instance evidence.",
                processes=list(rows.values()))
