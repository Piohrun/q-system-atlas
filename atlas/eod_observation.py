"""Interpret a bounded before/after capture of explicitly watched partition directories."""
from hashlib import sha256
import json
from pathlib import Path
import re

from .eod import sites

MAX_BYTES = 16 * 1024 * 1024


def obj(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"EOD {name} must be an object.")
    return value


def array(value, name, limit, *, required=False):
    if not isinstance(value, list) or len(value)>limit or (required and not value):
        raise ValueError(f"EOD {name} needs a list of at most {limit} entries" + (" with at least one entry." if required else "."))
    return value


def string(value, name, *, empty=False):
    if not isinstance(value, str) or len(value)>1024 or (not empty and not value.strip()) or any(not c.isprintable() for c in value):
        raise ValueError(f"EOD {name} must be bounded printable text.")
    return value


def count(value, name):
    if type(value) is not int or not 0<=value<=2**63-1:
        raise ValueError(f"EOD {name} must be a nonnegative integer.")
    return value


def part(value, name):
    value = string(value,name)
    if value in {".",".."} or "/" in value or "\\" in value:
        raise ValueError(f"EOD {name} needs one relative path component.")
    return value


def hex_digest(value):
    if not isinstance(value,str) or not re.fullmatch("[0-9a-f]{64}",value):
        raise ValueError("EOD file receipts require a lowercase SHA-256 digest.")
    return value


def pair(row):
    obj(row,"watched table")
    return part(row.get("partition"),"partition"), part(row.get("table"),"table")


def file_map(document, watches, domains):
    entries=obj(document,"checkpoint files")
    if len(entries)>8192:
        raise ValueError("EOD checkpoint exceeds 8,192 file receipts.")
    result={}
    for path,receipt in entries.items():
        parts=string(path,"relative file path").split("/")
        if not parts or len(parts)>12 or any(part(p,"relative file path")!=p for p in parts):
            raise ValueError("Invalid EOD relative file path.")
        if not (len(parts)==1 and path in domains or len(parts)>=3 and tuple(parts[:2]) in watches):
            raise ValueError("EOD file lies outside the explicitly watched tables and domains.")
        obj(receipt,"file receipt")
        result[path]=dict(bytes=count(receipt.get("bytes"),"file length"),sha256=hex_digest(receipt.get("sha256")))
    return result


def checkpoint(raw, watches, domains):
    obj(raw,"checkpoint")
    files=file_map(raw.get("files"),watches,domains)
    tables={}
    for table in array(raw.get("tables"),"table readbacks",128):
        key=pair(table)
        if key not in watches or key in tables:
            raise ValueError("EOD readback repeats a table or lies outside the watch list.")
        status=table.get("status")
        prefix="/".join(key)+"/"
        entry=dict(partition=key[0],table=key[1],status=status)
        if status in ("absent","unavailable"):
            entry["reason"]=string(table.get("reason"),"cold-reader reason")
            if status=="absent" and any(p.startswith(prefix) for p in files):
                raise ValueError("EOD readback labels a table absent although its files were captured.")
            if any(k in table for k in ("physical_columns","virtual_columns","row_count","samples")):
                raise ValueError("An absent or unavailable EOD readback cannot supply readable table metadata.")
        elif status=="readable":
            if prefix+".d" not in files:
                raise ValueError("A readable EOD table requires an observed .d receipt.")
            names=set()
            columns=[]
            size=count(table.get("row_count"),"cold table row count")
            for col in array(table.get("physical_columns"),"physical columns",512,required=True):
                obj(col,"physical column")
                name=part(col.get("name"),"physical column name")
                if name in names or name==".d" or prefix+name not in files:
                    raise ValueError("EOD physical column is repeated, reserved or lacks an observed file receipt.")
                names.add(name)
                qtype=count(col.get("q_type"),"q vector type")
                if qtype>98:
                    raise ValueError("EOD physical column type falls outside supported q vector types.")
                attr=col.get("attribute")
                if attr not in ("","s","u","p","g"):
                    raise ValueError("Unsupported EOD physical column attribute.")
                domain=col.get("enum_domain")
                if domain is not None:
                    domain=part(domain,"enumeration domain")
                if (20<=qtype<=76)!=(domain is not None):
                    raise ValueError("EOD physical q type and enumeration domain disagree.")
                columns.append(dict(name=name,q_type=qtype,attribute=attr,enum_domain=domain,
                                    domain_file_observed=bool(domain and domain in files)))
            virtual=[part(n,"virtual column") for n in array(table.get("virtual_columns"),"virtual columns",16)]
            if names.intersection(virtual) or len(set(virtual))!=len(virtual):
                raise ValueError("EOD virtual fields must be distinct from enumerated physical columns.")
            samples=array(table.get("samples",[]),"cold reader samples",16)
            if len(samples)>size:
                raise ValueError("EOD row sample is longer than the reported cold table.")
            for sample in samples:
                if not isinstance(sample,dict) or set(sample)-names-set(virtual):
                    raise ValueError("EOD row sample contains a field absent from the recorded schema.")
            entry.update(physical_columns=columns,virtual_columns=virtual,row_count=size,samples=samples)
        else:
            raise ValueError("EOD table readback status must be readable, absent or unavailable.")
        tables[key]=entry
    if tables.keys()!=watches:
        raise ValueError("Each watched EOD table needs an explicit readback state at both checkpoints.")
    return dict(files=files,tables=[tables[k] for k in sorted(tables)])


def uniqueness(entries, label):
    if len(set(entries))!=len(entries):
        raise ValueError(f"EOD {label} must be unique within the capture.")
    return set(entries)


def comparison(old, new):
    files={"added":[],"changed":[],"removed":[],"same_bytes":[]}
    for path in sorted(old["files"].keys() | new["files"].keys()):
        a,b=old["files"].get(path),new["files"].get(path)
        status="added" if a is None else "removed" if b is None else "same_bytes" if a==b else "changed"
        files[status].append(path)
    survivors=[]
    for a,b in zip(old["tables"],new["tables"]):
        if a["status"]=="readable" and b["status"]=="readable":
            removed={c["name"] for c in a["physical_columns"]}-{c["name"] for c in b["physical_columns"]}
            for field in sorted(removed):
                path=f'{b["partition"]}/{b["table"]}/{field}'
                if path in new["files"]:
                    survivors.append(path)
    return dict(files=files,previous_column_files_outside_new_schema=survivors)


def source_index(snapshot):
    result={}
    for site in sites(snapshot):
        key=(site["path"],site["line"],site["column"],site["helper"])
        result.setdefault(key,[]).append(site)
    return result


def declared_target(site, watched):
    """A literal table/date selects that logical watch. A computed operand stays open."""
    table=site["operands"].get("table",{})
    name=table.get("literal") if table.get("form")=="literal symbol" else None
    value=site["operands"]["partition"].get("literal","")
    partition=None
    if re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}",value):
        partition=value
    elif re.fullmatch(r"-?[0-9]+[ij]?",value):
        partition=str(int(value.rstrip("ij")))
    if (name or partition) and not any((not name or name==t) and (not partition or partition==p) for p,t in watched):
        raise ValueError("No watched EOD table agrees with the literal source table and partition operands.")


def parse_json(raw):
    def unique(pairs):
        if len({k for k,_ in pairs})!=len(pairs):
            raise ValueError("EOD observation contains duplicate JSON keys.")
        return dict(pairs)
    def non_json(_):
        raise ValueError("EOD observation contains a non-JSON number.")
    return json.loads(raw.decode("utf-8"),object_pairs_hook=unique,parse_constant=non_json)


def read_capture(path, snapshot, source):
    with Path(path).open("rb") as f:
        raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError("EOD observation exceeds 16 MiB.")
    doc=obj(parse_json(raw),"capture")
    if type(doc.get("schema_version")) is not int or doc["schema_version"]!=1 or doc.get("kind")!="qatlas-eod-observation":
        raise ValueError("Unsupported EOD observation kind or schema version.")
    if doc.get("revision")!=snapshot.revision:
        raise ValueError("EOD observation revision differs from the selected Git commit.")
    run_id=string(doc.get("run_id"),"run ID")
    process=string(doc.get("process"),"writer process")
    instance=string(doc.get("instance"),"writer process instance")
    sel=obj(doc.get("root"),"root declaration")
    root={k:string(sel.get(k),"root "+k) for k in ("id","directory","basis")}
    windows=[]
    for window in array(doc.get("windows"),"windows",128,required=True):
        obj(window,"window")
        wid=string(window.get("id"),"window ID")
        claim=obj(window.get("site"),"source site")
        if type(claim.get("line")) is not int or type(claim.get("column")) is not int:
            raise ValueError("EOD source locations require one-based integer line and byte column.")
        key=(string(claim.get("path"),"source path"),claim["line"],claim["column"],string(claim.get("helper"),"source helper"))
        candidates=source.get(key,[])
        if len(candidates)!=1:
            raise ValueError("EOD helper, path and source position do not identify exactly one indexed site.")
        site=candidates[0]
        if any(not site[k] or claim.get(k)!=site[k] for k in ("blob","source_sha256")):
            raise ValueError("EOD observation source hashes differ from the indexed Git blob.")
        if site["processes"] and process not in site["processes"]:
            raise ValueError("EOD writer is outside the source file's declared process scope.")
        if site.get("inactive_branch"):
            raise ValueError("An EOD expression in a statically inactive source branch cannot identify a writer window.")
        if site.get("binding_note"):
            raise ValueError("This program declares the helper name; its native EOD implementation cannot be identified.")
        if site["form"]!="fully supplied bracket expression":
            raise ValueError("Only fully supplied bracket expressions can anchor an EOD observation.")
        directory=site["operands"]["directory"]
        if directory["form"]=="literal file handle" and directory["literal"]!=root["directory"]:
            raise ValueError("The reported EOD directory operand differs from the literal at the source site.")
        watched=uniqueness([pair(w) for w in array(window.get("watch"),"watched tables",128,required=True)],"watched tables")
        declared_target(site,watched)
        domains=uniqueness([part(d,"watched enumeration file") for d in array(window.get("domains"),"watched domains",64)],"watched domains")
        old=checkpoint(window.get("before"),watched,domains)
        new=checkpoint(window.get("after"),watched,domains)
        outcome=obj(window.get("outcome"),"enclosing expression outcome")
        if outcome.get("status") not in ("returned","error"):
            raise ValueError("EOD expression outcome must be returned or error.")
        windows.append(dict(id=wid,site=site,watch=[dict(partition=p,table=t) for p,t in sorted(watched)],
                            domains=sorted(domains),outcome=dict(status=outcome["status"],detail=string(outcome.get("detail"),"outcome detail",empty=True)),
                            before=old,after=new,evidence=comparison(old,new),
                            process_scope="source-declared" if site["processes"] else "producer declared only"))
    uniqueness([w["id"] for w in windows],"window IDs")
    return dict(revision=snapshot.revision,run_id=run_id,process=process,instance=instance,root=root,
                windows=windows,receipt=dict(bytes=len(raw),sha256=sha256(raw).hexdigest()))


def reports(paths, snapshot):
    if len(paths)>64:
        raise ValueError("At most 64 EOD captures can be attached per revision.")
    source=source_index(snapshot)
    values=[read_capture(p,snapshot,source) for p in paths]
    def identity(r):
        return r["run_id"],r["process"],r["instance"],r["root"]["id"]
    uniqueness([identity(r) for r in values],"capture identities")
    return sorted(values,key=identity)
