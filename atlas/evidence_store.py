"""Revision-scoped, transactional offline store for q source evidence and authored declarations."""
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory

from .repository import AtlasError

APP_ID = 0x5141544C  # QATL
VERSION = 1
REVISION = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})")
RULES = re.compile(r"[0-9a-f]{64}")
SCHEMA = (
    """CREATE TABLE atlas_snapshots(snapshot_id TEXT PRIMARY KEY, project TEXT NOT NULL, revision TEXT NOT NULL,
       rules TEXT NOT NULL, analyzer TEXT NOT NULL, UNIQUE(project,revision,rules))""",
    """CREATE TABLE atlas_files(snapshot_id TEXT NOT NULL REFERENCES atlas_snapshots, file_id TEXT NOT NULL,
       path TEXT NOT NULL, blob TEXT NOT NULL, sha256 TEXT, status TEXT NOT NULL,
       PRIMARY KEY(snapshot_id,file_id), UNIQUE(snapshot_id,path))""",
    """CREATE TABLE atlas_entities(snapshot_id TEXT NOT NULL REFERENCES atlas_snapshots, entity_id TEXT NOT NULL,
       kind TEXT NOT NULL, name TEXT NOT NULL, path TEXT, process TEXT, detail TEXT NOT NULL,
       PRIMARY KEY(snapshot_id,entity_id))""",
    """CREATE TABLE atlas_sites(snapshot_id TEXT NOT NULL REFERENCES atlas_snapshots, site_id TEXT NOT NULL,
       entity_id TEXT NOT NULL, path TEXT NOT NULL, process TEXT, basis TEXT NOT NULL, rule TEXT NOT NULL,
       target TEXT NOT NULL, line INTEGER, col INTEGER, end_line INTEGER, end_col INTEGER, byte_start INTEGER,
       byte_end INTEGER, excerpt TEXT, detail TEXT NOT NULL, PRIMARY KEY(snapshot_id,site_id),
       FOREIGN KEY(snapshot_id,entity_id) REFERENCES atlas_entities,
       FOREIGN KEY(snapshot_id,path) REFERENCES atlas_files(snapshot_id,path))""",
    """CREATE TABLE atlas_relations(snapshot_id TEXT NOT NULL REFERENCES atlas_snapshots, relation_id TEXT NOT NULL,
       source_id TEXT NOT NULL, target_id TEXT NOT NULL, role TEXT NOT NULL, basis TEXT NOT NULL,
       site_id TEXT NOT NULL, PRIMARY KEY(snapshot_id,relation_id),
       FOREIGN KEY(snapshot_id,site_id) REFERENCES atlas_sites,
       FOREIGN KEY(snapshot_id,source_id) REFERENCES atlas_entities,
       FOREIGN KEY(snapshot_id,target_id) REFERENCES atlas_entities)""",
    """CREATE TABLE atlas_terms(snapshot_id TEXT NOT NULL, entity_id TEXT NOT NULL, kind TEXT NOT NULL,
       term TEXT NOT NULL, folded TEXT NOT NULL, PRIMARY KEY(snapshot_id,entity_id,kind,term),
       FOREIGN KEY(snapshot_id,entity_id) REFERENCES atlas_entities)""",
    "CREATE INDEX atlas_entity_names ON atlas_entities(snapshot_id,name,process)",
    "CREATE INDEX atlas_site_targets ON atlas_sites(snapshot_id,target,process)",
    "CREATE INDEX atlas_site_owners ON atlas_sites(snapshot_id,entity_id)",
    "CREATE INDEX atlas_site_files ON atlas_sites(snapshot_id,path,line,col)",
    "CREATE INDEX atlas_rel_targets ON atlas_relations(snapshot_id,target_id)",
    "CREATE INDEX atlas_rel_sources ON atlas_relations(snapshot_id,source_id)",
    "CREATE INDEX atlas_rel_sites ON atlas_relations(snapshot_id,site_id)",
    "CREATE INDEX atlas_term_names ON atlas_terms(snapshot_id,folded)",
)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))


def _hash(*parts):
    return sha256(_json(parts).encode()).hexdigest()


def _project(value):
    if not isinstance(value, str) or not value.strip() or value.strip() != value or not value.isprintable():
        raise AtlasError("Supply a nonempty, printable project ID.")
    return value


def _init_store(path):
    # Publish a complete, identifiable empty schema. link() cannot replace a
    # database created by another indexer or an unrelated user file.
    with TemporaryDirectory(prefix=".qatlas-db-", dir=path.parent) as tmp:
        fresh = Path(tmp) / "store"
        db = sqlite3.connect(fresh)
        try:
            with db:
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute(f"PRAGMA user_version={VERSION}")
                for statement in SCHEMA:
                    db.execute(statement)
        finally:
            db.close()
        os.chmod(fresh, 0o600)
        try:
            os.link(fresh, path)
        except FileExistsError:
            pass


@contextmanager
def open_store(path, *, write=False, create=False):
    """Open only an Atlas evidence database. Read queries never initialize or migrate it."""
    path = Path(path).absolute()
    if create and not write:
        raise AtlasError("Store creation requires a writer.")
    if create and not os.path.lexists(path):
        _init_store(path)
    if not path.is_file():
        raise AtlasError(f"Evidence store does not exist or is not a file: {path}")
    mode = "rw" if write else "ro"
    db = None
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=" + mode, uri=True, timeout=30)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        if not write:
            db.execute("PRAGMA query_only=ON")
        signature = db.execute("PRAGMA application_id").fetchone()[0], db.execute("PRAGMA user_version").fetchone()[0]
        if signature != (APP_ID, VERSION):
            raise AtlasError("File is not a supported Atlas evidence store.")
        layout = {row[0] for row in db.execute("SELECT sql FROM sqlite_schema WHERE name GLOB 'atlas_*' AND type IN ('table','index')")}
        if not set(SCHEMA) <= layout:
            raise AtlasError("Evidence store has a missing or changed core schema.")
        if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            raise AtlasError("Evidence store failed SQLite's integrity check.")
        if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise AtlasError("Evidence store has a broken foreign key.")
        yield db
    except sqlite3.Error as exc:
        raise AtlasError(f"Could not use evidence store {path}: {exc}") from exc
    finally:
        if db is not None:
            db.close()


def select_snapshot(conn, project, revision, rules=None):
    _project(project)
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise AtlasError("Use the full lowercase Git revision for an evidence lookup.")
    if rules is not None and (not isinstance(rules, str) or not RULES.fullmatch(rules)):
        raise AtlasError("Use the full analyzer rule SHA-256.")
    rows = conn.execute("SELECT * FROM atlas_snapshots WHERE project=? AND revision=? ORDER BY rules",
                        (project, revision)).fetchall()
    if rules:
        rows = [row for row in rows if row["rules"] == rules]
    if not rows:
        raise AtlasError("No indexed snapshot matches this project, revision and analyzer selection.")
    if len(rows) != 1:
        raise AtlasError("Multiple analyzers indexed this revision. Select --rules from " + ", ".join(row["rules"] for row in rows))
    return rows[0]


class _IndexWriter:
    def __init__(self, db, snapshot_id, project, snap):
        self.db, self.sid, self.project, self.snap = db, snapshot_id, project, snap
        self.entities, self.files, self.offsets = {}, {}, {}
        self.processes, self.caps = {}, {}
        self.site_occurrences = defaultdict(int)

    def entity(self, kind, name, path=None, process=None, **detail):
        key = kind, name, path, process
        if key not in self.entities:
            eid = "e-" + _hash(self.project, *key)
            self.db.execute("INSERT INTO atlas_entities VALUES (?,?,?,?,?,?,?)",
                            (self.sid, eid, kind, name, path, process, _json(detail)))
            self.entities[key] = eid
        return self.entities[key]

    def file(self, path, blob, digest, status):
        eid = self.entity("file", path, path)
        self.db.execute("INSERT INTO atlas_files VALUES (?,?,?,?,?,?)", (self.sid, eid, path, blob, digest, status))
        self.files[path] = eid

    def site(self, eid, path, process, basis, rule, target, point, detail):
        line, col = point.get("line"), point.get("column")
        end_line, end_col = point.get("end_line"), point.get("end_column")
        lines = self.snap.source_lines.get(path, [])
        start = end = excerpt = None
        if line and 1 <= line <= len(lines):
            if path not in self.offsets:
                offsets, byte = [], 0
                for text in lines:
                    offsets.append(byte)
                    byte += len(text.encode()) + 1
                self.offsets[path] = offsets
            excerpt = lines[line - 1][:400]
            if col:
                start = self.offsets[path][line - 1] + col - 1
            if end_line and end_col and end_line <= len(lines):
                end = self.offsets[path][end_line - 1] + end_col - 1
        location = line, col, end_line, end_col
        # Two identical declarations can occur at the same source coordinate.
        # Preserve multiplicity using the analyzer's stable enumeration.
        site_key = _hash(eid, path, process, basis, rule, target, location, detail)
        self.site_occurrences[site_key] += 1
        site_id = "s-" + _hash(site_key, self.site_occurrences[site_key])
        self.db.execute("INSERT INTO atlas_sites VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (self.sid, site_id, eid, path, process, basis, rule, target, *location, start, end, excerpt, _json(detail)))
        return site_id

    def relate(self, src, dst, role, basis, site):
        rid = "r-" + _hash(src, dst, role, basis, site)
        self.db.execute("INSERT OR IGNORE INTO atlas_relations VALUES (?,?,?,?,?,?,?)",
                        (self.sid, rid, src, dst, role, basis, site))

    def declaration(self, eid, section, name, process=None, **detail):
        pointer = "/" + "/".join(k.replace("~","~0").replace("/","~1") for k in section)
        return self.site(eid, ".qatlas.json", process, "declared", "manifest " + section[0], name,
                         {}, dict(pointer=pointer, **detail))

    def setup(self):
        for path, blob in sorted(self.snap.blobs.items()):
            status = ("unreadable" if path in self.snap.unreadable else
                      "withheld" if path in self.snap.unavailable else
                      "indexed prefix" if path in self.snap.partial_sources else "indexed")
            self.file(path, blob, self.snap.hashes.get(path), status)
            if path in self.snap.partial_sources:
                detail = self.snap.partial_sources[path]
                point = dict(line=1, column=1, end_line=detail["first_omitted_line"], end_column=1)
                self.site(self.files[path], path, None, "source", "terminated script prefix", path, point, detail)
        if not self.snap.manifest_blob:
            return
        self.file(".qatlas.json", self.snap.manifest_blob, None, "declared manifest")
        from .index import labels
        config = self.snap.config
        for proc, patterns in sorted(config["processes"].items()):
            eid = self.entity("process", proc, process=proc)
            self.processes[proc] = eid
            site = self.declaration(eid, ("processes", proc), proc, proc, patterns=patterns)
            for path in sorted(self.snap.blobs):
                if proc in labels(path, {proc:patterns}):
                    self.relate(eid, self.files[path], "declares file in process", "declared", site)
        for name in sorted(config["capabilities"].keys() | config.get("catalog", {}).keys()):
            catalog = config.get("catalog", {}).get(name, {})
            eid = self.entity("capability", name, **catalog)
            terms = [("name", name), *(("alias", a) for a in catalog.get("aliases", []))]
            if catalog.get("description"):
                terms.append(("description", catalog["description"]))
            self.db.executemany("INSERT INTO atlas_terms VALUES (?,?,?,?,?)",
                                ((self.sid,eid,kind,term,term.casefold()) for kind,term in terms))
            if name in config.get("catalog", {}):
                site = self.declaration(eid, ("catalog", name), name, **catalog)
                for test in catalog.get("tests", []):
                    self.relate(eid, self.entity("test", test), "declares test", "declared", site)
            if name in config["capabilities"]:
                site = self.declaration(eid, ("capabilities",name), name, patterns=config["capabilities"][name])
                self.caps[name] = eid, site

    def function(self, definition, scope):
        return self.entity("function", definition["name"], definition["path"], scope)

    def functions(self):
        from .guarded import grouped
        from .index import APPLICATION_KINDS, facts_with_application_gaps, labels
        guarded = defaultdict(list)
        for (path, name), alternatives in grouped(self.snap).items():
            if any(row["kind"] == "function" for row in alternatives):
                for proc in labels(path, self.snap.config["processes"]) or [None]:
                    guarded[name].append((path, proc))
        for _, d in sorted(self.snap.definitions.items()):
            for scope in sorted(d["processes"]) or [None]:
                owner = self.function(d, scope)
                defsite = self.site(owner, d["path"], scope, "source", "named q definition", d["name"], d,
                                    {k:d[k] for k in ("digest","ambiguous","projection","reassigned_in_file","conditionally_reassigned") if k in d})
                self.relate(self.files[d["path"]], owner, "contains definition", "source", defsite)
                for cap in d["capabilities"]:
                    if cap in self.caps:
                        entity, site = self.caps[cap]
                        self.relate(entity, owner, "declares function membership", "declared", site)
                groups = [(None, facts_with_application_gaps(d))]
                groups.extend((part["phase"],part["facts"]) for part in d.get("construction_inputs", []))
                for phase, facts in groups:
                    for fact in facts:
                        kind, target = fact["kind"], fact["target"]
                        detail = {k:v for k,v in fact.items() if k not in {"kind","target","column","end_column","line","end_line"}}
                        if phase:
                            detail["phase"] = phase
                        site = self.site(owner, d["path"], scope, "source", kind, target, fact, detail)
                        if kind == "unresolved-peer" and fact.get("peer_binding"):
                            handle = self.entity("IPC alias",fact["peer_binding"],d["path"] if scope is None else None,scope)
                            self.relate(owner,handle,"possible asynchronous peer operand","source",site)
                        if kind in APPLICATION_KINDS:
                            for candidate in self.snap.groups.get(target, []):
                                for dest_scope in candidate["processes"] or [None]:
                                    if scope is None or dest_scope is None or scope == dest_scope:
                                        self.relate(owner, self.function(candidate, dest_scope), "possible application", "source", site)
                            for target_file, proc in guarded.get(target, []):
                                if scope is None or proc is None or scope == proc:
                                    conditional = self.entity("guarded binding",target,target_file,proc)
                                    self.relate(owner,conditional,"possible guarded application","source",site)


    def startup_source(self):
        from .index import labels
        from .startup_facts import sites

        for path, fact in sites(self.snap):
            detail = {key: value for key, value in fact.items()
                      if key not in {"kind", "target", "line", "column", "end_line", "end_column"}}
            detail.setdefault("phase", "startup")
            for scope in labels(path, self.snap.config["processes"]) or [None]:
                view = fact.get("view") or (fact["target"] if fact["kind"] == "unresolved-view-evaluation" else None)
                owner = self.entity("q view", view, path, scope) if view else self.files[path]
                site = self.site(owner, path, scope, "source", fact["kind"], fact["target"], fact, detail)
                if fact["kind"] == "unresolved-view-evaluation":
                    self.relate(self.files[path], owner, "declares view", "source", site)
                for candidate in fact.get("candidates", []):
                    d = self.snap.definitions.get((candidate["path"], candidate["name"]))
                    if d:
                        for target_scope in d["processes"] or [None]:
                            if scope is None or target_scope is None or target_scope == scope:
                                role = "possible view application" if "view" in fact else "possible startup application"
                                if fact["kind"] == "timer-handler-reference":
                                    role = "possible timer handler source"
                                self.relate(owner, self.function(d, target_scope), role, "source", site)

    def table(self, name, scope, path):
        return self.entity("table binding", name, path if scope is None else None, scope)

    def sql(self):
        from .lineage import collect_lineage
        for op in collect_lineage(self.snap)["operations"]:
            for scope in op["processes"] or [None]:
                path, fn = op["path"], op["function"]
                owner = self.files[path] if (path, fn) not in self.snap.definitions else self.entity("function", fn, path, scope)
                if op.get("view"):
                    owner = self.entity("q view", op["view"], path, scope)
                site = self.site(owner,path,scope,"source","q query",op["operation"],op,
                                 {k:op[k] for k in ("inputs","destination","columns","unknown","effect","phase","view","guards","timing",
                                                    "declared_join_fields","join_declarations","join_basis") if k in op})
                if op["effect"] == "invalid-join-input":
                    continue
                for item in op["inputs"]:
                    if item["kind"] in {"binding","named-table"} and item.get("role") != "records" and item.get("resolution") != "invocation-namespace":
                        self.relate(owner,self.table(item["name"],scope,path),"query input binding","source",site)
                dest = op["destination"]
                if dest["kind"] in {"named-table","named-binding"} and dest.get("resolution") != "invocation-namespace":
                    self.relate(owner,self.table(dest["name"],scope,path),"query destination candidate","source",site)

    def walkthroughs(self):
        from .guide import resolve_step_site
        for title, tour in sorted(self.snap.config.get("tours", {}).items()):
            eid = self.entity("walkthrough", title, description=tour.get("description", ""))
            for ordinal, step in enumerate(tour["steps"], 1):
                path, name = step["path"], step["symbol"]
                definition = self.snap.definitions.get((path, name))
                location = resolve_step_site(definition, step.get("site"))
                self.declaration(eid, ("tours", title, "steps", str(ordinal - 1)), name,
                                 ordinal=ordinal, step=step, status=location["status"], candidates=location["candidates"])
                if location["line"] is None:
                    continue
                for scope in sorted(definition["processes"]) or [None]:
                    site = self.site(eid, path, scope, "source", "walkthrough source anchor", name, location,
                                     dict(ordinal=ordinal, selector=step.get("site")))
                    self.relate(eid, self.function(definition, scope), "walkthrough step refers to function", "declared", site)

    def metadata(self):
        for diag in self.snap.diagnostics:
            path = diag["path"]
            if path in self.files:
                self.site(self.files[path],path,None,"source","analysis diagnostic",path,diag,{"message":diag["message"]})
        if ".qatlas.json" not in self.files:
            return
        for section, scopes in self.snap.config.get("deployment", {}).items():
            for proc, bindings in sorted(scopes.items()):
                for name, spec in sorted(bindings.items()):
                    eid = self.table(name,proc,None) if section=="tables" else self.entity("IPC alias",name,process=proc)
                    site = self.declaration(eid, ("deployment",section,proc,name), name, proc, value=spec)
                    if section=="ipc_aliases":
                        self.relate(eid,self.processes[spec],"declared peer","declared",site)
                    else:
                        for kind, label in sorted(spec.items()):
                            self.relate(eid,self.entity(kind,label),"declared "+kind,"declared",site)

    def declarations_and_loads(self):
        from .dependencies import script_dependencies
        from .index import labels
        from .guarded import grouped
        for path, statements in sorted(self.snap.top_level.items()):
            for row in statements:
                if t := row.get("table_declaration"):
                    for scope in labels(path,self.snap.config["processes"]) or [None]:
                        eid = self.table(t["name"], scope, path)
                        site = self.site(eid,path,scope,"source","literal table declaration",t["name"],t,
                                         {"complete_columns":t.get("complete_columns")})
                        self.relate(self.files[path],eid,"contains table declaration","source",site)
                        for col in t["columns"]:
                            name = t["name"] + "." + col["name"]
                            fid = self.entity("table field",name,path if scope is None else None,scope)
                            site = self.site(fid,path,scope,"source","literal column declaration",name,col,col)
                            self.relate(eid,fid,"declares column","source",site)
        for (path, name), rows in sorted(grouped(self.snap).items()):
            for scope in labels(path,self.snap.config["processes"]) or [None]:
                eid = self.entity("guarded binding",name,path,scope)
                for row in rows:
                    site = self.site(eid,path,scope,"source","guarded binding",name,row,
                                     {k:row[k] for k in ("kind","guards","syntax_sha256")})
                    self.relate(self.files[path],eid,"contains conditional assignment","source",site)
        for script in script_dependencies(self.snap):
            path = script["path"]
            for load in script["loads"]:
                for scope in labels(path,self.snap.config["processes"]) or [None]:
                    src = self.files[path]
                    site = self.site(src,path,scope,"source","script load",load["target"],load,load)
                    for candidate in load["candidates"]:
                        self.relate(src,self.files[candidate],"possible load","source",site)


def store_snapshots(conn, project, snapshots):
    """Publish every revision or none. Existing snapshot rows and attachments are immutable."""
    _project(project)
    results = []
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        for snap in snapshots:
            rules = snap.analyzer.get("rules_sha256")
            if not REVISION.fullmatch(snap.revision) or not isinstance(rules,str) or not RULES.fullmatch(rules):
                raise AtlasError("Indexing requires full revision and analyzer rule digests.")
            sid = _hash(project, snap.revision, rules)
            existing = conn.execute("SELECT analyzer FROM atlas_snapshots WHERE snapshot_id=?", (sid,)).fetchone()
            if existing is None:
                conn.execute("INSERT INTO atlas_snapshots VALUES (?,?,?,?,?)", (sid,project,snap.revision,rules,_json(snap.analyzer)))
                writer = _IndexWriter(conn,sid,project,snap)
                writer.setup()
                writer.functions()
                writer.startup_source()
                writer.sql()
                writer.metadata()
                writer.walkthroughs()
                writer.declarations_and_loads()
            elif existing["analyzer"] != _json(snap.analyzer):
                raise AtlasError("Analyzer metadata conflicts for an existing revision/rule identity.")
            results.append(dict(snapshot_id=sid, project=project, revision=snap.revision, rules=rules))
    return sorted(results, key=lambda row: (row["revision"],row["rules"]))


def evidence_document(conn, project, revision, target, *, rules=None, process=None, search=False, limit=100, offset=0):
    snap = select_snapshot(conn,project,revision,rules)
    if not isinstance(target,str) or not target.strip():
        raise AtlasError("Supply an exact target or a capability search term.")
    if type(limit) is not int or not 1 <= limit <= 1000 or type(offset) is not int or not 0 <= offset <= 2**63-1:
        raise AtlasError("Use a limit from 1 to 1000 and a nonnegative offset within SQLite's integer range.")
    params = dict(sid=snap["snapshot_id"], target=target, needle=target.casefold(), proc=process, limit=limit, offset=offset)
    cap_match = """EXISTS (SELECT 1 FROM atlas_terms t WHERE (t.snapshot_id,t.entity_id)=(e.snapshot_id,e.entity_id)
                     AND instr(t.folded,:needle)>0)""" if search else """(e.name=:target OR e.entity_id=:target OR EXISTS
                     (SELECT 1 FROM atlas_terms t WHERE (t.snapshot_id,t.entity_id)=(e.snapshot_id,e.entity_id)
                      AND t.kind='alias' AND t.folded=:needle))"""
    cte = f"""WITH selected AS (SELECT e.* FROM atlas_entities e WHERE e.snapshot_id=:sid AND {cap_match}
              AND (:proc IS NULL OR e.process=:proc OR e.kind IN ('capability','storage','service','test','walkthrough')
                   OR (e.kind='file' AND EXISTS (SELECT 1 FROM atlas_relations r JOIN atlas_entities pe
                   ON (pe.snapshot_id,pe.entity_id)=(r.snapshot_id,r.source_id)
                   WHERE r.snapshot_id=:sid AND r.target_id=e.entity_id AND r.role='declares file in process' AND pe.process=:proc)))),
              related AS (SELECT r.* FROM atlas_relations r JOIN atlas_sites sx ON
              (sx.snapshot_id,sx.site_id)=(r.snapshot_id,r.site_id) JOIN atlas_entities f ON
              (f.snapshot_id,f.entity_id)=(r.snapshot_id,r.source_id) JOIN atlas_entities t ON
              (t.snapshot_id,t.entity_id)=(r.snapshot_id,r.target_id) WHERE r.snapshot_id=:sid
              AND (:proc IS NULL OR f.process=:proc OR t.process=:proc OR sx.process=:proc)
              AND (r.source_id IN (SELECT entity_id FROM selected) OR r.target_id IN (SELECT entity_id FROM selected)
                   OR (:exact=1 AND (r.relation_id=:target OR r.site_id=:target OR sx.target=:target)))),
              citations AS (SELECT s.* FROM atlas_sites s WHERE s.snapshot_id=:sid AND
                  ((s.site_id IN (SELECT site_id FROM related)) OR ((:proc IS NULL OR s.process=:proc OR
                     (s.basis='declared' AND s.entity_id IN (SELECT entity_id FROM selected))) AND
                  (s.entity_id IN (SELECT entity_id FROM selected) OR (:exact=1 AND (s.site_id=:target OR s.path=:target OR s.target=:target)))))) """
    params["exact"] = 0 if search else 1

    def page(query, order):
        sql = cte + "SELECT result.*,count(*) OVER() AS _total FROM (" + query + ") result ORDER BY " + order + " LIMIT :limit OFFSET :offset"
        rows = [dict(r) for r in conn.execute(sql,params)]
        total = rows[0]["_total"] if rows else conn.execute(cte + "SELECT count(*) FROM ("+query+")",params).fetchone()[0] if offset else 0
        for row in rows:
            del row["_total"]
            if "detail" in row:
                row["detail"] = json.loads(row["detail"])
        return dict(total=total, rows=rows)

    entities = page("SELECT entity_id,kind,name,path,process,detail FROM selected", "kind,name,path,process,entity_id")
    files = page("""SELECT file_id,path,blob,sha256,status FROM atlas_files WHERE snapshot_id=:sid AND
                  (file_id IN (SELECT entity_id FROM selected) OR path IN (SELECT path FROM selected) OR
                   path IN (SELECT path FROM citations))""", "path")
    sites = page("""SELECT s.site_id,s.entity_id,s.path,f.blob,f.sha256,s.process,s.basis,s.rule,s.target,
                  s.line,s.col AS column,s.end_line,s.end_col AS end_column,s.byte_start,s.byte_end,s.excerpt,s.detail
                  FROM citations s JOIN atlas_files f ON (f.snapshot_id,f.path)=(s.snapshot_id,s.path)""",
                 "path,line,column,process,basis,rule,target,site_id")
    relations = page("""SELECT r.relation_id,r.source_id,f.name AS source,f.process AS source_process,
                  r.target_id,t.name AS target,t.process AS target_process,r.role,r.basis,r.site_id,s.path,s.line,s.col AS column
                  FROM related r JOIN atlas_entities f ON (f.snapshot_id,f.entity_id)=(r.snapshot_id,r.source_id)
                  JOIN atlas_entities t ON (t.snapshot_id,t.entity_id)=(r.snapshot_id,r.target_id)
                  JOIN atlas_sites s ON (s.snapshot_id,s.site_id)=(r.snapshot_id,r.site_id)""",
                 "path,line,column,source,target,role,relation_id")
    return dict(schema_version=1, snapshot_id=snap["snapshot_id"], project=project, revision=revision, rules=snap["rules"],
                analyzer=json.loads(snap["analyzer"]), target=target, process=process, limit=limit, offset=offset, search=search,
                entities=entities, files=files, sites=sites, relationships=relations)


def _index_revision(repo, ref):
    from .repository import command
    proc = subprocess.run(**command(repo, "-c", "core.warnAmbiguousRefs=true", "rev-parse", "--verify", "--end-of-options",
                                    ref + "^{commit}"), capture_output=True)
    message = proc.stderr.decode(errors="replace").strip()
    if "ambiguous" in message.lower():
        raise AtlasError(f"Ambiguous Git ref {ref!r}. Select a full revision or fully qualified ref.")
    if proc.returncode:
        raise AtlasError(message or "Git revision unavailable.")
    return proc.stdout.decode().strip()


def _check_cache(path):
    if not os.path.lexists(path):
        return
    try:
        db = sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)
        try:
            cols = [r[1] for r in db.execute("PRAGMA table_info(qatlas_parse)")]
            if cols != ["rules","oid","result"]:
                raise AtlasError("Existing --cache file is not an Atlas parse cache.")
        finally:
            db.close()
    except sqlite3.Error as exc:
        raise AtlasError(f"Cannot verify the existing parse cache: {exc}") from exc


def index_command(args):
    from .cli import canonical
    from .workspace import iter_snapshots
    _project(args.project)
    if args.cache and (args.cache.resolve()==args.store.resolve() or
                       (args.cache.exists() and args.store.exists() and os.path.samefile(args.cache,args.store))):
        raise AtlasError("Choose distinct files for the parse cache and evidence store.")
    if args.cache:
        _check_cache(args.cache)
    repo = args.repo.resolve()
    revisions = sorted({_index_revision(repo,ref) for ref in args.ref or ["HEAD"]})
    with open_store(args.store,write=True,create=True) as conn:
        indexed = store_snapshots(conn,args.project,iter_snapshots(repo,revisions,args.cache))
    print(canonical(dict(indexed=indexed)), end="")


def evidence_command(args):
    from .cli import canonical
    from .render import safe_text
    with open_store(args.store) as conn:
        # Snapshot selection, all result sections and optional observed rows see one read transaction.
        conn.execute("BEGIN")
        data = evidence_document(conn,args.project,args.revision,args.target,rules=args.rules,process=args.process,
                                 search=args.search,limit=args.limit,offset=args.offset)
        from .store_observed import lookup_observed
        data["observations"] = lookup_observed(conn,data["snapshot_id"],args.target,process=args.process,limit=args.limit,offset=args.offset)
    if args.format=="json":
        print(canonical(data),end="")
        return
    print(safe_text(f'{data["target"]} · {data["project"]} · {data["revision"][:12]} · rules {data["rules"][:12]}'))
    print(f'{data["entities"]["total"]} entities · {data["files"]["total"]} files · {data["sites"]["total"]} sites · '
          f'{data["relationships"]["total"]} relationships')
    for row in data["entities"]["rows"]:
        print(safe_text(f'{row["kind"]} · {row["name"]} · {row["process"] or "unscoped"} · {row["entity_id"]}'))
    for row in data["files"]["rows"]:
        print(safe_text(f'{row["path"]} · {row["status"]} · blob {row["blob"][:12]}'))
    for row in data["sites"]["rows"]:
        location = row["path"]
        if row["line"]:
            location += f':{row["line"]}' + (f':{row["column"]}' if row["column"] else "")
        elif row["detail"].get("pointer"):
            location += "#" + row["detail"]["pointer"]
        print(safe_text(f'{row["basis"]} · {row["rule"]} · {row["target"]} · {location}'))
    for row in data["relationships"]["rows"]:
        print(safe_text(f'{row["basis"]} · {row["source"]} → {row["target"]} · {row["role"]} · {row["site_id"]}'))
    for key in ("entities","files","sites","relationships"):
        total = data[key]["total"]
        if total > len(data[key]["rows"]):
            print(f'{key} · {total} matches; offset {args.offset}, limit {args.limit}')
    obs = data["observations"]
    print(f'{obs["total"]} observations')
    for row in obs["rows"]:
        if row["kind"] == "foreign-key observation":
            from .lookup_observations import detail
            print(safe_text(f'{row["process"]} · window {row["details"]["window"]} · {detail(row["details"])}'
                            + f' · {row["site"]["path"]}:{row["site"]["line"]}:{row["site"]["column"]}'))
            continue
        if row["kind"] == "dispatch observation":
            from .dispatch import describe
            print(safe_text(describe(row["details"])))
            continue
        anchor = row.get("site") or {}
        loc = f' · {anchor["path"]}:{anchor.get("line") or "?"}' if anchor.get("path") else ""
        if anchor.get("column"):
            loc += f':{anchor["column"]}'
        proc = f' · {row["process"]}' if row.get("process") else ""
        count = ""
        if row["kind"] == "timer observation window":
            d = row["details"]
            setting = "unknown setting" if d["requested_ms"] is None else f'{d["requested_ms"]} ms requested'
            gaps, durations = d["adjacent_gaps"], d["handler_durations"]
            count = (f' · {setting} · {d["deliveries_seen"]} observed entries · {gaps["count"]} adjacent gaps'
                     f' · {durations["count"]} measured handler durations · missed ticks unobserved')
            exceed = d.get("longer_than_interval")
            if exceed and exceed["measured"]:
                count += f' · {exceed["count"]}/{exceed["measured"]} timed handlers exceeded the interval'
            if gaps["count"]:
                count += f' · median gap {gaps["median_ns"]} ns'
            if durations["count"]:
                count += f' · median handler duration {durations["median_ns"]} ns'
        if row["kind"] == "sampled call":
            detail = row["details"]
            count = f' → {detail["callee"]} · {detail["adjacent"]}/{detail["observed"]} observed snapshots'
        if row["kind"] in {"sampled frame", "sampled execution position"}:
            count = f' · {row["details"]["self"]} self / {row["details"]["inclusive"]} inclusive snapshots'
        print(safe_text(f'{row["kind"]} · {row["subject"]} · {row["basis"]}{proc}{loc}{count}'))


def add_commands(sub):
    cmd = sub.add_parser("index",help="Persist immutable source evidence from one or more Git revisions.")
    cmd.add_argument("--repo",type=Path,default=Path("."))
    cmd.add_argument("--ref",action="append",help="Index each revision atomically. Repeat for multiple refs. Defaults to HEAD.")
    cmd.add_argument("--project",required=True)
    cmd.add_argument("--store",type=Path,required=True)
    cmd.set_defaults(action=index_command)
    cmd = sub.add_parser("evidence",help="Query the offline evidence store without a working tree or parser.")
    cmd.add_argument("target")
    cmd.add_argument("--project",required=True)
    cmd.add_argument("--store",type=Path,required=True)
    cmd.add_argument("--revision",required=True)
    cmd.add_argument("--rules",help="Exact analyzer rule SHA-256 if the store has multiple versions.")
    cmd.add_argument("--process")
    cmd.add_argument("--search",action="store_true",help="Literal substring search over authored capability names, aliases and descriptions. Source links and observed targets use their exact identities.")
    cmd.add_argument("--limit",type=int,default=100)
    cmd.add_argument("--offset",type=int,default=0)
    cmd.add_argument("--format",choices=("text","json"),default="text")
    cmd.set_defaults(action=evidence_command)
