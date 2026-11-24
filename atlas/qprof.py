"""Read original .prof.data rows and optionally bind them to an immutable application revision."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import re

from .evidence import artifact_receipt
from .qprof_source import binding, locations
from .repository import AtlasError
from .stack_samples import _digest, _integer, _source_maps

PROFILER = "4d48be20f093337f0d88f842a0b1565b8abbb95c"
SCOPE = ("Counts record completions of a qprof closed-line group. Total is elapsed time including subcalls. "
         "Own subtracts instrumented subcall time. A count can cover several expressions or a whole control statement. "
         "qprof omits rows with zero recorded completions. A missing row alone cannot establish execution of a branch.")
MAX_INPUT = 32 * 1024 * 1024
DURATION = re.compile(r"(-?)([0-9]{1,9})D([0-9]{2}):([0-9]{2}):([0-9]{2})\.([0-9]{9})")


def packet(path):
    with Path(path).open("rb") as stream:
        raw=stream.read(MAX_INPUT+1)
    if len(raw)>MAX_INPUT:
        raise AtlasError("qprof input exceeds 32 MiB.")
    def unique(pairs):
        if len({k for k,_ in pairs})!=len(pairs):
            raise AtlasError("qprof input contains duplicate JSON keys.")
        return dict(pairs)
    def invalid(_):
        raise AtlasError("qprof JSON contains a nonfinite number.")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid), artifact_receipt(raw)


def bounded(value, label, *, empty=False):
    if not isinstance(value,str) or len(value)>4096 or (not value and not empty) or any(not c.isprintable() for c in value):
        raise AtlasError(f"Invalid qprof {label}.")
    return value


def vector(value, label, maximum):
    if not isinstance(value,list) or len(value)>maximum:
        raise AtlasError(f"Expected up to {maximum:,} qprof {label}.")
    return value


def duration(value):
    if not isinstance(value,str) or not (m := DURATION.fullmatch(value)):
        raise AtlasError("qprof Total and Own require q timespans including nine fractional digits.")
    days,hours,minutes,seconds,nanos = map(int,m.groups()[1:])
    if hours>23 or minutes>59 or seconds>59:
        raise AtlasError("qprof timespan fields are outside clock ranges.")
    result = ((days*24+hours)*3600+minutes*60+seconds)*10**9+nanos
    if result>2**63-1:
        raise AtlasError("qprof timespan exceeds native integer range.")
    return -result if m[1] else result


def measurements(raw):
    rows = []
    seen = set()
    for r in vector(raw,"native rows",100_000):
        if not isinstance(r,dict):
            raise AtlasError("qprof native rows require JSON objects.")
        name=bounded(r.get("Name"),"Name")
        line=_integer(r.get("Line"),"qprof closed-line index")
        if (name,line) in seen:
            raise AtlasError("Repeated qprof function/closed-line index.")
        seen.add((name,line))
        stmt=bounded(r.get("Stmt"),"display text",empty=True)
        count=_integer(r.get("Count"),"qprof completed count",1)
        total,own=duration(r.get("Total")),duration(r.get("Own"))
        pct=r.get("Pct")
        if "Pct" not in r or (pct is not None and (type(pct) not in (int,float) or not -1e308<=pct<=1e308 or not math.isfinite(pct))):
            raise AtlasError("Invalid qprof display percentage.")
        timing="signed or internally inconsistent timing" if min(total,own)<0 or own>total else "recorded elapsed times"
        native={k:r[k] for k in ("Name","Line","Stmt","Count","Total","Own","Pct")}
        rows.append(dict(name=name,native_line=line,statement=stmt,count=count,total_ns=total,own_ns=own,
                         timing_status=timing,native=native))
    return sorted(rows,key=lambda g:(g["name"],g["native_line"]))


def load(rows_file, metadata_file=None, *, repo=None, snap=None):
    raw,receipt=packet(rows_file)
    groups=measurements(raw)
    model=dict(schema_version=1,scope=SCOPE,groups=groups,functions=[],artifacts=dict(rows=receipt))
    funcs, mapped = {}, {}
    if metadata_file:
        meta, original=packet(metadata_file)
        if (not isinstance(meta,dict) or meta.get("kind")!="atlas-qprof" or
                type(meta.get("schema_version")) is not int or meta["schema_version"]!=1):
            raise AtlasError("Expected atlas-qprof metadata schema_version 1.")
        if _digest(meta.get("data_sha256"))!=receipt["sha256"]:
            raise AtlasError("qprof raw data digest differs from its metadata.")
        if not snap or meta.get("revision")!=snap.revision:
            raise AtlasError("qprof metadata revision differs from the selected Git commit.")
        model["artifacts"]["metadata"]=original
        model.update({k:bounded(meta.get(k),k) for k in ("run_id","scenario","process","runtime","revision","profiler_revision")})
        limit=_integer(meta.get("display_limit"),"qprof display limit")
        if limit>4096:
            raise AtlasError("qprof display limit exceeds 4,096 bytes.")
        sources=_source_maps(vector(meta.get("sources"),"source file mappings",512),snap)
        model["sources"]=[sources[k] for k in sorted(sources)]
        model["display_limit"]=limit
        for item in vector(meta.get("functions"),"original function identities",4096):
            if not isinstance(item,dict):
                raise AtlasError("Invalid qprof original function identity.")
            name=bounded(item.get("name"),"function name")
            if name in funcs:
                raise AtlasError("Duplicate qprof original function name.")
            raw_identity=dict(name=name,file=bounded(item.get("file"),"native filename",empty=True),line=item.get("line"),
                              text_sha256=item.get("text_sha256"))
            if raw_identity["line"] is not None:
                _integer(raw_identity["line"],"qprof native origin line",-1)
            if raw_identity["text_sha256"] is not None:
                _digest(raw_identity["text_sha256"])
            if model["profiler_revision"]!=PROFILER:
                status,site="unsupported profiler revision for source mapping",None
            elif not raw_identity["text_sha256"]:
                status,site="no original runtime literal digest",None
            else:
                status,site=binding(dict(raw_identity,process=model["process"]),sources.get(raw_identity["file"]),snap)
            funcs[name]=dict(name=name,identity=raw_identity,status=status,notes=[])
            if site:
                funcs[name]["source"]=site
        mapped=locations(repo,snap,funcs,limit,model["runtime"])
    counts=Counter(row["name"] for row in groups)
    for name in counts:
        if name not in funcs:
            funcs[name]=dict(name=name,status="no original function identity supplied",notes=[])
    for name,doc in funcs.items():
        doc["reported_groups"]=counts[name]
    model["functions"]=[funcs[k] for k in sorted(funcs)]
    for row in groups:
        func=funcs[row["name"]]
        candidate=mapped.get(row["name"],{}).get(row["native_line"])
        if not func.get("source"):
            row["status"]=func["status"]
        elif not candidate:
            row["status"]="no matching closed group at native index"
        elif not row["statement"] or candidate["display"]!=row["statement"]:
            row["status"]="reported statement prefix differs or is unavailable"
        else:
            row["status"]="source located"
            row["source"]=dict(func["source"], **{k:v for k,v in candidate.items() if k not in {"display","line","column"}})
            row["source"].update(line=candidate["line"],column=candidate["column"])
    return model


def run(args):
    from .cli import canonical
    from .qprof_view import render
    from .workspace import snapshot
    paths=[p.resolve() for p in (args.rows,args.metadata,args.cache) if p]
    if len(set(paths))!=len(paths):
        raise AtlasError("Use separate qprof raw data, metadata and cache paths.")
    snap=snapshot(args.repo,args.ref,args.cache) if args.metadata else None
    report=load(args.rows,args.metadata,repo=args.repo,snap=snap)
    print(canonical(report) if args.format=="json" else render(report,html=args.format=="html"),end="")


def add_commands(sub):
    p=sub.add_parser("qprof",help="Inspect native qprof closed-group counts and elapsed times.")
    p.add_argument("rows",type=Path,help="Unmodified JSON export of .prof.data.")
    p.add_argument("--metadata",type=Path,help="Original function identities, source mapping and raw export digest.")
    p.add_argument("--repo",type=Path,default=Path("."))
    p.add_argument("--ref",default="HEAD")
    p.add_argument("--format",choices=("json","text","html"),default="text")
    p.set_defaults(action=run)
