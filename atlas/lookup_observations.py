"""Bind process-local foreign-key probes to a single committed q projection and observation window."""
from datetime import datetime
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re

from .dispatch import _binding_status
from .evidence import artifact_receipt
from .repository import AtlasError

HASH = re.compile(r"[a-f0-9]{64}")
UTC = re.compile(r"\d{4}\.\d{2}\.\d{2}D\d\d:\d\d:\d\d\.\d{9}")
# q meta letters for homogeneous, non-enumerated atomic-valued columns.
VECTOR_TYPES = dict(zip("bgxhijefcspmdznuvt", (1,2,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19)))
MAX_BYTES = 16 * 1024 * 1024


def require(ok, reason):
    if not ok:
        raise AtlasError("Lookup observation: " + reason)


def identifier(value):
    return isinstance(value, str) and 0 < len(value) <= 1024 and value.isprintable()


def integer(value):
    return type(value) is int and value >= 0


def unique_pairs(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate JSON keys")
    return obj


def shape(value, names):
    require(isinstance(value, dict) and set(value) == set(names.split()), "unexpected or missing artifact fields")


def tables(schema):
    require(isinstance(schema, list) and 0 < len(schema) <= 1024, "invalid captured schema")
    result = {}
    for record in schema:
        shape(record, "name keys columns fkeys")
        name = record["name"]
        require(identifier(name) and name not in result, "empty or repeated table name")
        columns, keys, links = record["columns"], record["keys"], record["fkeys"]
        require(isinstance(columns, list) and isinstance(keys, list) and isinstance(links, dict), "invalid table metadata")
        by_name = {}
        for col in columns:
            shape(col, "c t f a")
            c = col["c"]
            require(identifier(c) and c not in by_name and isinstance(col["t"], str) and len(col["t"]) == 1
                    and isinstance(col["f"], str) and isinstance(col["a"], str), "invalid or repeated meta column")
            by_name[c] = col
        require(all(identifier(k) and k in by_name for k in keys) and len(set(keys)) == len(keys), "invalid table keys")
        require(all(identifier(k) and identifier(v) for k,v in links.items()), "invalid foreign-key dictionary")
        result[name] = dict(columns=by_name, keys=keys, links=links)
    return result


def column_chain(schema, table, selector):
    fields = selector.split(".")
    hops = []
    if len(fields) < 2:
        return [], "ordinary source field"
    for source_field in fields[:-1]:
        source = schema.get(table)
        if not source or source_field not in source["columns"]:
            return [], "source table or base column absent from captured metadata"
        target = source["links"].get(source_field)
        col = source["columns"][source_field]
        if not target and not col["f"]:
            return [], "no foreign key on " + table + "." + source_field
        if target != col["f"]:
            return [], "meta and fkeys disagree on the domain"
        remote = schema.get(target)
        if not remote or len(remote["keys"]) != 1:
            return [], "missing remote table or unsupported remote key shape"
        remote_key, = remote["keys"]
        if remote["columns"][remote_key]["t"] != col["t"]:
            return [], "foreign key and referenced key have different captured types"
        hops.append(dict(table=table, field=source_field, target=target, key=remote_key))
        table = target
    terminal = schema[table]["columns"].get(fields[-1])
    if not terminal:
        return [], "terminal column absent from captured remote table"
    if terminal["f"] or terminal["c"] in schema[table]["links"] or terminal["t"] not in VECTOR_TYPES:
        return [], "terminal field has an unsupported captured type or its own foreign key"
    return hops, dict(table=table, field=fields[-1], meta_type=terminal["t"])


def direct_projection(definition):
    from .analyze import COMPOUND_NAME
    ops = definition["lineage"]
    if len(ops) != 1:
        return None
    op, = ops
    if op["operation"] != "select" or op["destination"]["kind"] != "return" or len(op["columns"]) != 1:
        return None
    col, = op["columns"]
    operand, = op["inputs"]
    table, selector, output = operand["name"], col["expression"], col["output"]
    if (operand["kind"] != "binding" or not table.startswith(".") or not isinstance(output,str)
            or not re.fullmatch(COMPOUND_NAME, selector)):
        return None
    # Comparing rows positionally requires a single unrestricted, direct projection.
    literal = [re.escape(name) for name in (definition["name"], output, selector, table)]
    direct = r"{}\s*:\s*\{{\s*\[\s*\]\s*select\s+{}\s*:\s*{}\s+from\s+{}\s*\}}".format(*literal)
    if re.fullmatch(direct, definition["source"]) is None:
        return None
    return dict(table=table, selector=selector, output=output, line=col["line"], column=col["column"])


def validate_source(snap, item, process):
    shape(item, "selector table output site before query after")
    site = item["site"]
    shape(site, "path source_sha256 function line column")
    path, fn = site["path"], site["function"]
    require(identifier(path) and identifier(fn), "invalid source path or function")
    require(path not in snap.unavailable and path in snap.blobs and site["source_sha256"] == snap.hashes.get(path),
            "source bytes differ from the Git revision or source is unavailable")
    definition = snap.definitions.get((path, fn))
    require(definition is not None and process in definition["processes"], "function outside the recorded process scope")
    issue = _binding_status(snap, path, fn, process)
    require(not issue, issue or "")
    source = direct_projection(definition)
    require(source is not None, "source is outside the direct select observation contract")
    require(integer(site["line"]) and integer(site["column"]), "invalid source selector position")
    reported = dict(table=item["table"], selector=item["selector"], output=item["output"], line=site["line"], column=site["column"])
    require(source == reported, "selector location or query does not match the committed source")
    return definition, dict(site, blob=snap.blobs[path], body_sha256=definition["digest"], expression=source["selector"])


def window(snap, doc, item, schemas, seen):
    definition, site = validate_source(snap, item, doc["process"])
    number = item["before"]["window"]
    require(integer(number) and number > 0 and number not in seen, "invalid or duplicate window")
    seen.add(number)
    stages = [item[k] for k in ("before","query","after")]
    for phase, stamp in zip(("before","query","after"), stages):
        fields = "phase run role instance window fn utc body_sha256 "
        shape(stamp, fields + ("comparison" if phase == "query" else "schema_sha256"))
        require((stamp["phase"],stamp["run"],stamp["role"],stamp["instance"],stamp["window"],stamp["fn"]) ==
                (phase,doc["run_id"],doc["process"],doc["instance"],number,site["function"]), "phase, process, run or window mismatch")
        require(integer(stamp["window"]) and isinstance(stamp["utc"],str) and UTC.fullmatch(stamp["utc"]), "invalid observation clock")
        datetime.strptime(stamp["utc"][:19], "%Y.%m.%dD%H:%M:%S")
        require(stamp["body_sha256"] == definition["digest"], "loaded q function digest differs from the source")
    times = [s["utc"] for s in stages]
    require(times == sorted(times), "capture timestamps are out of order inside the window")
    before, query, after = stages
    for stamp in (before, after):
        require(stamp["schema_sha256"] in schemas, "missing capture schema")
    cmp = query["comparison"]
    numeric = ("source_rows","returned_rows","sampled","matching","actual_type","comparison_type")
    shape(cmp, " ".join((*numeric,"lookup","returned")))
    require(all(integer(cmp[k]) for k in numeric) and cmp["matching"] <= cmp["sampled"] <= min(cmp["source_rows"], 16)
            and identifier(cmp["lookup"]) and identifier(cmp["returned"]), "invalid comparison counters or statuses")
    row = dict(window=number, start=times[0], query_time=times[1], end=times[2], table=item["table"],
               selector=item["selector"], output=item["output"], site=site, before_schema=before["schema_sha256"],
               after_schema=after["schema_sha256"], comparison={k:cmp[k] for k in (*numeric,"lookup","returned")})
    if before["schema_sha256"] != after["schema_sha256"]:
        return dict(row,status="withheld",reason="captured schema changed inside this window")
    hops, terminal = column_chain(schemas[before["schema_sha256"]], item["table"], item["selector"])
    if cmp["returned"] != "ok":
        return dict(row,status="withheld",reason="native query did not return successfully")
    if not hops:
        absence = terminal == "ordinary source field" or terminal.startswith("no foreign key on ")
        return dict(row,status="no remote field" if absence else "withheld",reason=terminal)
    if cmp["lookup"] != "matched keys":
        return dict(row,status="withheld",reason="independent keyed lookup was incomplete")
    if cmp["sampled"] == 0:
        return dict(row,status="withheld",reason="no rows compared")
    if (cmp["source_rows"] != cmp["returned_rows"] or cmp["sampled"] != min(16,cmp["source_rows"])
            or cmp["matching"] != cmp["sampled"] or cmp["actual_type"] != cmp["comparison_type"]
            or cmp["actual_type"] != VECTOR_TYPES[terminal["meta_type"]]):
        return dict(row,status="withheld",reason="returned rows, types or values disagree with the keyed lookup")
    return dict(row,status="observed agreement",hops=hops,terminal=terminal)


def read_capture(path, snap):
    with Path(path).open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    require(len(raw) <= MAX_BYTES, "capture exceeds 16 MiB")
    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_pairs)
        shape(doc, "format revision runtime schemas windows collector run_id process instance workload_sha256")
        require(isinstance(doc["workload_sha256"], str) and HASH.fullmatch(doc["workload_sha256"]), "invalid workload digest")
        require(doc["format"] == "q-atlas-lookup-v1" and doc["revision"] == snap.revision, "format or Git revision mismatch")
        require(all(identifier(doc[k]) for k in ("run_id","instance","process","runtime")), "missing run or process identity")
        probe = doc["collector"]
        shape(probe,"path sha256")
        require(identifier(probe["path"]) and probe["path"] not in snap.unavailable and bool(snap.hashes.get(probe["path"]))
                and probe["sha256"] == snap.hashes[probe["path"]], "collector source differs from the revision")
        schemas = {}
        require(isinstance(doc["schemas"],dict), "schema inventory must be an object")
        for digest, schema in doc["schemas"].items():
            canonical = json.dumps(schema,ensure_ascii=False,sort_keys=True,separators=(",", ":")).encode()
            require(HASH.fullmatch(digest) and sha256(canonical).hexdigest() == digest, "schema content digest mismatch")
            schemas[digest] = tables(schema)
        require(isinstance(doc["windows"],list) and 0 < len(doc["windows"]) <= 4096, "invalid number of windows")
        seen = set()
        windows = sorted((window(snap, doc, item, schemas, seen) for item in doc["windows"]), key=lambda row: row["window"])
        require(all(left["end"] <= right["start"] for left, right in zip(windows, windows[1:])),
                "overlapping or out-of-order windows from one process")
    except AtlasError:
        raise
    except (KeyError,TypeError,ValueError,UnicodeError,RecursionError) as exc:
        raise AtlasError("Invalid lookup capture structure: " + str(exc)) from exc
    summary = {k:doc[k] for k in ("run_id","instance","process","runtime","revision","collector","workload_sha256")}
    return dict(summary, receipt=artifact_receipt(raw), windows=windows)


def lookup_terms(row):
    names = {row["table"], row["selector"], row["table"]+"."+row["selector"].split(".")[0], row["site"]["function"]}
    if row.get("terminal"):
        names.update((row["terminal"]["table"], row["terminal"]["table"]+"."+row["terminal"]["field"]))
        names.update(hop["target"] for hop in row["hops"])
    return names


def reports(paths, snap, target):
    results = []
    seen = set()
    streams = {}
    for path in paths:
        report = read_capture(path, snap)
        kept = []
        stream = report["instance"], report["run_id"]
        identity = report["process"], report["runtime"], report["workload_sha256"], report["collector"]["sha256"]
        existing, intervals = streams.setdefault(stream, (identity, []))
        require(existing == identity, "conflicting process, workload or collector in one run")
        for row in report["windows"]:
            intervals.append((row["window"],row["start"],row["end"]))
            key = report["instance"], report["run_id"], row["window"]
            require(key not in seen, "duplicate process/run/window across supplied captures")
            seen.add(key)
            if target is None or target in lookup_terms(row):
                kept.append(row)
        results.append(dict(report,windows=kept))
    for _, intervals in streams.values():
        ordered = sorted(intervals)
        require(all(left[2] <= right[1] for left,right in zip(ordered,ordered[1:])),
                "overlapping windows across captures for one process")
    return results


def detail(row):
    comparison = row["comparison"]
    if row["status"] == "observed agreement":
        chain = " → ".join([h["table"]+"."+h["field"] for h in row["hops"]] + [row["terminal"]["table"]+"."+row["terminal"]["field"]])
        keys = ", ".join(h["target"]+"."+h["key"] for h in row["hops"])
        return f'{chain} · joined on {keys} · {comparison["matching"]}/{comparison["sampled"]} sampled rows agreed with the independent key lookup'
    text = row["selector"] + " · " + row["status"] + " · " + row["reason"]
    if comparison["sampled"]:
        text += f' · {comparison["matching"]}/{comparison["sampled"]} sampled rows matched'
    if row["reason"] == "independent keyed lookup was incomplete":
        text += " (" + comparison["lookup"] + ")"
    return text


def lines(report):
    yield f'{report["process"]} · {report["run_id"]} · q instance {report["instance"]} · {report["runtime"]}'
    if not report["windows"]:
        yield "No matching lookup observation in this capture."
    for row in report["windows"]:
        site = row["site"]
        basis = f'{site["path"]}:{site["line"]}:{site["column"]} · window {row["window"]} · {row["start"]} to {row["end"]} UTC'
        yield basis + " · " + detail(row)


def render(reports):
    from .render import safe_text
    def h(value):
        return escape(safe_text(value))
    if not reports:
        return ""
    parts = ["<section><h2>Foreign-key observations in q</h2>"]
    for report in reports:
        title, *items = lines(report)
        parts.append("<h3>" + h(title) + "</h3><ul>")
        parts.extend("<li>" + h(item) + "</li>" for item in items)
        parts.append("</ul>")
    parts.append("<p>Each row comparison applies to its recorded process and time window.</p></section>")
    return "".join(parts)
