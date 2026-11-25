"""Compare the relationships Atlas can identify at two committed revisions."""
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import chain
import json
from typing import NamedTuple

from .dependencies import script_dependencies
from .deployment import _identity
from .gaps import guidance
from .guarded import grouped
from .index import APPLICATION_KINDS, labels
from .lineage_walk import endpoints
from .review import TABLE_FACTS
from .startup_facts import sites as startup_sites


SCHEMA = "atlas.source-map.v1"
MAX_EDGES = 32768       # Unique relationships retained in one scope at one revision.
MAX_ROWS = 120          # Change rows per category per scope in the portable review.
MAX_GAPS = 32
MAX_SITES = 3


class Node(NamedTuple):
    kind: str
    name: str
    path: str = ""
    owner: str = ""


class Edge(NamedTuple):
    kind: str
    source: Node
    target: Node
    basis: str
    phase: str = ""
    resolution: str = ""
    via: str = ""
    via_path: str = ""


def location(path, point):
    return dict(path=path, **{k: point[k] for k in ("line", "column", "end_line", "end_column", "pointer") if k in point})


def declaration(*parts):
    return dict(path=".qatlas.json", pointer="/" + "/".join(p.replace("~", "~0").replace("/", "~1") for p in parts))


class Scope:
    def __init__(self):
        self.edges = {}
        self.gaps = []
        self.more_sites = set()
        self.gap_counts = Counter()
        self.limited = False

    def edge(self, edge, site):
        sites = self.edges.get(edge)
        if sites is None:
            if len(self.edges) >= MAX_EDGES:
                self.limited = True
                return
            self.edges[edge] = [site]
        elif site not in sites:
            if len(sites) < MAX_SITES:
                sites.append(site)
            else:
                self.more_sites.add(edge)

    def gap(self, kind, reason, site, **info):
        self.gap_counts[kind] += 1
        if len(self.gaps) < MAX_GAPS:
            self.gaps.append(dict(kind=kind, reason=reason, **site, **info))

    def snapshot(self, scope_id, present):
        digest = None
        if present and not self.limited:
            h = sha256()
            for item in chain([(SCHEMA, scope_id)], sorted(self.edges)):
                h.update(json.dumps(item, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
            digest = h.hexdigest()
        return dict(present=present, sha256=digest, edge_count=len(self.edges), limited=self.limited,
                    gap_counts=dict(sorted(self.gap_counts.items())), gap_count=sum(self.gap_counts.values()), gaps=self.gaps)


def query_node(endpoint, owner):
    kind, name, column = endpoint
    label = name if column is None else name + "." + column
    if kind == "dataset":
        return Node("table" if column is None else "column", label)
    return Node(kind if column is None else kind + " field", label, owner.path)


class Inventory:
    def __init__(self, snap):
        self.snap = snap
        self.scopes = defaultdict(Scope)
        self.owners = {path: labels(path, snap.config.get("processes", {})) for path in snap.blobs}
        self.processes_by_path = {path: set(owners) for path, owners in self.owners.items()}
        for process, context in snap.load_contexts.items():
            for load in context["loads"]:
                if load["path"] in self.processes_by_path:
                    self.processes_by_path[load["path"]].add(process)
        self.aliases = snap.config.get("deployment", {}).get("ipc_aliases", {})
        self.first_diagnostic = {}
        for diagnostic in snap.diagnostics:
            self.first_diagnostic.setdefault(diagnostic["path"], diagnostic)
        self.guarded = grouped(snap)
        self.guarded_paths = defaultdict(set)
        for (path, name), rows in self.guarded.items():
            if any(row["kind"] == "function" for row in rows):
                self.guarded_paths[name].add(path)

    def scope_ids(self, path):
        return [("process", p) for p in sorted(self.processes_by_path[path])] or [("file", path)]

    def fact(self, scope_id, owner, fact, phase):
        scope = self.scopes[scope_id]
        kind, target = fact["kind"], fact["target"]
        site = location(owner.path, fact)
        qualifier = fact.get("resolution", "")
        phase = fact.get("phase", phase)
        if fact.get("guards"):
            phase += " (conditional)"
        if fact.get("inactive_branch"):
            phase += " (statically inactive)"

        def relation(role, node, basis="source candidate"):
            scope.edge(Edge(role, owner, node, basis, phase, qualifier), site)

        peer = fact.get("peer_binding") if kind == "unresolved-peer" else target if kind in APPLICATION_KINDS else None
        if scope_id[0] == "process" and peer in self.aliases.get(scope_id[1], {}):
            relation("possible IPC alias use", Node("IPC alias", peer))
        if kind.startswith("unresolved-"):
            scope.gap(kind, guidance(kind), site, target=target, owner=owner.name)
        elif kind in APPLICATION_KINDS or kind in {"function-reference", "projection-candidate", "timer-handler-reference"}:
            role = "possible call" if kind in APPLICATION_KINDS else kind.replace("-", " ")
            paths = {d["path"] for d in self.snap.groups.get(target, ())} | self.guarded_paths.get(target, set())
            compatible = [path for path in sorted(paths) if scope_id[0] == "file" or
                          not self.processes_by_path[path] or scope_id[1] in self.processes_by_path[path]]
            # Keep the named operand independently of callee resolution. Withholding a
            # callee file must not make a pre-existing operand look newly introduced.
            relation("uses application name" if kind in APPLICATION_KINDS else role, Node("binding", target))
            for path in compatible:
                relation(role, Node("function", target, path))
            if not compatible:
                scope.gap("unresolved-application", guidance("unresolved-application"), site, target=target, owner=owner.name)
        elif kind in TABLE_FACTS:
            relation(kind, Node("column" if "column" in kind else "table", target))
        elif kind == "possible-async-ipc":
            relation(kind, Node("message", target))
        elif kind in {"file-read", "file-write"}:
            relation(kind, Node("file operand", target))

    def query(self, scope, owner, op):
        if op["effect"] == "invalid-join-input":
            return
        site = location(owner.path, op)
        row = dict(op, path=owner.path, function=owner.name)
        for a, b, role in endpoints(row):
            # Local versions are identified by byte positions. This map covers named
            # endpoints; the lineage view retains position-bound local expressions.
            if any(not isinstance(end[1], str) for end in (a, b)):
                continue
            scope.edge(Edge("lineage " + role, query_node(a, owner), query_node(b, owner), "source candidate",
                            op.get("phase", ""), via=owner.name, via_path=owner.path), site)

    def sources(self):
        snap = self.snap
        for name in sorted(snap.config.get("processes", {})):
            self.scopes["process", name]
        for path in sorted(self.owners):
            for key in self.scope_ids(path):
                scope = self.scopes[key]
                if key[0] == "process" and key[1] in self.owners[path]:
                    scope.edge(Edge("owns script", Node("process", key[1]), Node("script", path, path), "declared"),
                               declaration("processes", key[1]))
                if path in snap.unavailable:
                    detail = self.first_diagnostic.get(path, {})
                    scope.gap("withheld-source", detail.get("message", "Atlas withheld the file."), location(path, detail))
                elif path in snap.partial_sources:
                    scope.gap("partial-source", "Atlas indexed the executable prefix only.",
                              dict(path=path, line=snap.partial_sources[path]["terminator_line"]))
        for (path, name), d in sorted(snap.definitions.items()):
            owner = Node("function", name, path)
            for key in self.scope_ids(path):
                scope = self.scopes[key]
                scope.edge(Edge("defines function", Node("script", path, path), owner, "source"), location(path, d))
                for cap in d["capabilities"]:
                    scope.edge(Edge("includes function", Node("capability", cap), owner, "declared"),
                               declaration("capabilities", cap))
                if d.get("ambiguous"):
                    scope.gap("ambiguous-definition", "Multiple assignments can supply this binding.",
                              location(path, d), target=name)
                for fact in d["facts"]:
                    self.fact(key, owner, fact, "body")
                for part in d.get("construction_inputs", ()):
                    for fact in part["facts"]:
                        self.fact(key, owner, fact, part["phase"])
                    for op in part["lineage"]:
                        self.query(scope, owner, dict(op, phase=part["phase"]))
                for op in d.get("lineage", ()):
                    self.query(scope, owner, op)
        for (path, name), alternatives in sorted(self.guarded.items()):
            owner = Node("function", name, path)
            for key in self.scope_ids(path):
                for row in alternatives:
                    scope = self.scopes[key]
                    scope.gap("unresolved-conditional-binding", guidance("unresolved-conditional-binding"),
                              location(path, row), target=name)
                    if row["kind"] == "function":
                        scope.edge(Edge("conditionally defines function", Node("script", path, path), owner, "source"),
                                   location(path, row))
                        for fact in row["facts"]:
                            self.fact(key, owner, fact, "conditional binding")
                        for op in row["lineage"]:
                            self.query(scope, owner, dict(op, phase="conditional binding"))
        for path, name in sorted(snap.duplicates):
            for key in self.scope_ids(path):
                self.scopes[key].gap("repeated-definition", "Repeated definitions have no unique indexed body.",
                                     dict(path=path), target=name)
        for path, fact in startup_sites(snap):
            if fact["kind"] in {"unresolved-application", "unresolved-application-other-process",
                                "unresolved-system-namespace-application"}:
                # startup_sites emits these alongside the application fact; fact() checks each scope.
                continue
            owner = Node("view", fact["view"], path) if fact.get("view") else Node("script", path, path)
            for key in self.scope_ids(path):
                self.fact(key, owner, fact, "startup")
        for path, statements in sorted(snap.top_level.items()):
            for stmt in statements:
                for key in self.scope_ids(path):
                    scope = self.scopes[key]
                    if decl := stmt.get("table_declaration"):
                        table = Node("table", decl["name"])
                        scope.edge(Edge("declares table", Node("script", path, path), table, "source"), location(path, decl))
                        for col in decl["columns"]:
                            scope.edge(Edge("declares column", table, Node("column", table.name + "." + col["name"]), "source", via_path=path),
                                       location(path, col))
                    for field in ("lineage", "view_lineage", "timed_lineage"):
                        for op in stmt.get(field, ()):
                            owner = Node("view", stmt["lazy_view"], path) if field == "view_lineage" else Node("script", path, path)
                            self.query(scope, owner, op)

    def declarations_and_loads(self):
        for section, processes in sorted(self.snap.config.get("deployment", {}).items()):
            for process, bindings in sorted(processes.items()):
                scope = self.scopes["process", process]
                for name, spec in sorted(bindings.items()):
                    site = location(".qatlas.json", _identity((section, process, name)))
                    if section == "ipc_aliases":
                        scope.edge(Edge("declares peer", Node("IPC alias", name), Node("process", spec), "declared"), site)
                    elif section == "tables":
                        for kind, label in sorted(spec.items()):
                            scope.edge(Edge("declares " + kind, Node("table", name), Node(kind, label), "declared"), site)
        for process, spec in sorted(self.snap.config.get("release_inputs", {}).items()):
            for alias, pin in sorted(spec.get("external_contracts", {}).items()):
                site = declaration("release_inputs", process, "external_contracts", alias)
                self.scopes["process", process].edge(
                    Edge("pins external contract", Node("contract pin", alias, owner=process),
                         Node("external contract", pin["contract"], owner=pin["project"]),
                         "declared", via=pin["process"]), site)
            for name, contract in sorted(spec.get("contracts", {}).items()):
                entity = Node("contract", name, owner=process)
                site = declaration("release_inputs", process, "contracts", name)
                self.scopes["process", process].edge(
                    Edge("provides contract", Node("process", process), entity, "declared"), site)
                for consumer in sorted(contract["consumers"]):
                    edge = Edge("consumed by", entity, Node("process", consumer), "declared")
                    for member in sorted({process, consumer}):
                        self.scopes["process", member].edge(edge, site)
        for script in script_dependencies(self.snap):
            path = script["path"]
            for load in script["loads"]:
                for key in self.scope_ids(path):
                    scope = self.scopes[key]
                    for candidate in load["candidates"]:
                        scope.edge(Edge("possible script load", Node("script", path, path), Node("script", candidate, candidate),
                                        "source candidate"), location(path, load))
                    if len(load["candidates"]) != 1:
                        scope.gap("unresolved-load", load["reason"], location(path, load), target=load["target"])
        for process, ctx in sorted(self.snap.load_contexts.items()):
            scope = self.scopes["process", process]
            for gap in ctx["gaps"]:
                scope.gap("unresolved-startup", gap["reason"], location(gap["path"], gap))
            for load in ctx["loads"]:
                via = load["via"]
                source = Node("script", via["path"], via["path"]) if isinstance(via, dict) else Node("process", process)
                site = location(via["path"], via) if isinstance(via, dict) else declaration("load_contexts", process)
                scope.edge(Edge("declared startup load", source, Node("script", load["path"], load["path"]), "startup model"),
                           site)
            for binding in ctx["bindings"]:
                selected = binding["selected"]
                if selected:
                    path = selected["path"]
                    owner = Node(selected["kind"], binding["name"], path)
                    scope.edge(Edge("selects " + selected["kind"], Node("process", process), owner, "startup model"),
                               location(path, selected))
                    for call in binding["applications"]:
                        destination = call.get("declared_target") or call.get("candidate_binding")
                        if destination:
                            target = Node(destination["kind"], call["target"], destination["path"])
                            scope.edge(Edge("application after declared startup", owner, target, "startup model",
                                            resolution=call.get("resolution", "")), location(path, call))
                        elif call.get("resolution") != "qsql-column-or-binding":
                            scope.gap("unresolved-startup-application",
                                      "The declared startup sequence does not supply a binding for this application.",
                                      location(path, call), owner=binding["name"], target=call["target"])

    def build(self):
        self.sources()
        self.declarations_and_loads()
        return self.scopes


def unsupported(edge, against, limited, scope_id):
    if limited:
        return "The opposite scope exceeded the edge limit."
    if edge.basis == "declared" and edge.kind != "includes function":
        return None
    for path in (edge.source.path, edge.target.path, edge.via_path):
        if path and (path in against.unavailable or path in against.partial_sources):
            return "Source at the opposite revision was withheld or indexed only in part."
    for node in (edge.source, edge.target):
        if node.kind == "function" and (node.path, node.name) in against.duplicates:
            return "The opposite revision has repeated definitions for this binding."
    if edge.basis == "startup model":
        if against.load_contexts.get(scope_id[1], {}).get("complete") is False:
            return "The opposite declared startup sequence is incomplete."
    return None


def describe(edge, sites, side):
    row = dict(kind=edge.kind, source_kind=edge.source.kind, source=edge.source.name,
               target_kind=edge.target.kind, target=edge.target.name, basis=edge.basis)
    for key, value in (("source_path", edge.source.path), ("target_path", edge.target.path),
                       ("source_owner", edge.source.owner), ("target_owner", edge.target.owner),
                       ("phase", edge.phase), ("resolution", edge.resolution), ("via", edge.via), ("via_path", edge.via_path)):
        if value:
            row[key] = value
    row["sites"] = [dict(site, side=side) for site in sites]
    return row


def compare(base, head):
    left, right = Inventory(base).build(), Inventory(head).build()
    scopes = []
    summary = Counter(added=0, removed=0, uncertain=0, partial_scopes=0, changed_scopes=0, limited_scopes=0)
    empty = Scope()
    for key in sorted(left.keys() | right.keys()):
        a, b = left.get(key, empty), right.get(key, empty)
        row = dict(scope_kind=key[0], name=key[1], base=a.snapshot(key, key in left), head=b.snapshot(key, key in right),
                   added=[], removed=[], uncertain=[])
        counts = Counter(added=0, removed=0, uncertain=0)
        for direction, side, old, new, other in (("removed","base",a,b,head), ("added","head",b,a,base)):
            for edge in sorted(old.edges.keys() - new.edges.keys()):
                reason = unsupported(edge, other, new.limited, key)
                category = "uncertain" if reason else direction
                counts[category] += 1
                if len(row[category]) < MAX_ROWS:
                    record = describe(edge, old.edges[edge], side)
                    if edge in old.more_sites:
                        record["sites_limited"] = True
                    if reason:
                        record.update(direction=direction, reason=reason)
                    row[category].append(record)
        row["counts"] = dict(counts)
        partial = bool(a.limited or b.limited or a.gap_counts or b.gap_counts)
        changed = bool(counts["added"] or counts["removed"] or ((key in left) != (key in right)))
        row["status"] = "changed" if changed else "uncertain" if partial or counts["uncertain"] else "no-mapped-change"
        summary.update(counts)
        summary["changed_scopes"] += changed
        summary["partial_scopes"] += partial
        summary["limited_scopes"] += a.limited or b.limited
        scopes.append(row)
    hashes = {}
    for side in ("base", "head"):
        identities = [(row["scope_kind"], row["name"], row[side]["sha256"]) for row in scopes if row[side]["present"]]
        hashes[side] = (None if any(digest is None for _, _, digest in identities) else
                        sha256(json.dumps([SCHEMA, identities], ensure_ascii=True, separators=(",", ":")).encode()).hexdigest())
    return dict(schema_version=1, algorithm=SCHEMA, base=base.revision, head=head.revision, scopes=scopes,
                topology_sha256=hashes, analyzers=dict(base=base.analyzer, head=head.analyzer),
                summary=dict(summary), limits=dict(edges_per_scope=MAX_EDGES, rows_per_category=MAX_ROWS,
                                                   gap_examples_per_side=MAX_GAPS, sites_per_edge=MAX_SITES))
