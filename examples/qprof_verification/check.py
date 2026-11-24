"""Grade a normal Atlas CLI against separately captured native qprof outputs and independent Git witnesses."""
from argparse import ArgumentParser
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

from capture import HERE, PROFILER, digest, fixture, save


REC = HERE / "recorded"


def read(path):
    return json.loads(path.read_bytes())


def git(repo, *args):
    return subprocess.check_output(["git","-C",repo,*args])


def invoke(args):
    return subprocess.run(args,capture_output=True,text=True,timeout=120)


def result(proc):
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or proc.stdout.strip())
    return json.loads(proc.stdout)


def timespan(native):
    parts = re.fullmatch(r"(\d+)D(\d\d):(\d\d):(\d\d)\.(\d{9})",native)
    if not parts:
        raise ValueError("Expected nonnegative native timespan in the unmodified positive control.")
    d,h,m,s,n = map(int,parts.groups())
    return (((d*24+h)*60+m)*60+s)*1_000_000_000+n


def profile(atlas, repo, rev, rows, meta=None, fmt="json"):
    command = [atlas,"qprof",rows,"--repo",repo,"--ref",rev,"--format",fmt]
    if meta:
        command += ["--metadata",meta]
    return invoke(command)


def check(atlas, dest, tick, torq, upstream):
    dest.mkdir()
    repo = dest/"app"
    refs = fixture(repo)
    receipt = read(REC/"receipt.json")
    protocol = read(HERE/"protocol.json")
    assert receipt["protocol_sha256"]==digest(HERE/"protocol.json")
    assert sha256(git(upstream,"show",PROFILER+":prof.q")).hexdigest()==receipt["profiler_sha256"]
    assert git(upstream,"rev-parse",PROFILER+":prof.q").decode().strip()==receipt["profiler_blob"]
    models,raws,native,meta = {},{},{},{}
    for run,info in receipt["runs"].items():
        folder = REC/run
        rev = info["revision"]
        assert rev in refs.values() and digest(folder/"rows.json")==info["raw_sha256"]
        raws[run],native[run],meta[run] = (read(folder/f) for f in ("rows.json","native.json","capture.json"))
        models[run] = result(profile(atlas,repo,rev,folder/"rows.json",folder/"capture.json"))
    questions={}
    def verdict(code, passed, **measurements):
        questions[code] = dict(passed=bool(passed),**measurements)

    def rows(model):
        return {(g["name"],g["native_line"]):g for g in model["groups"]}
    def functions(model):
        return {f["name"]:f for f in model["functions"]}
    units = {item["c"]:item["t"] for item in native["lf"]["units"]}
    positive = ("lf","crlf","replaced","clipped-spaces")
    identity = all(native[k]["before"]==native[k]["during"]==native[k]["after"] and native[k]["restored"] for k in positive)
    retained = all(m["artifacts"]["rows"]["sha256"]==receipt["runs"][k]["raw_sha256"] and
                   m["artifacts"]["metadata"]["sha256"]==digest(REC/k/"capture.json") for k,m in models.items())
    verdict("QP1", identity and retained and units["Total"]==units["Own"]=="n" and units["Count"]=="i",
            profiler_blob=receipt["profiler_blob"],profiler_sha256=receipt["profiler_sha256"],raw_q_types=units,
            restored_business_controls=list(positive), artifact_receipts_retained=retained)

    # Independently selected from the synthetic source and unchanged profiler report.
    native_index = {0:(3,"preliminary:"),2:(4,"if["),4:(6,"repeated:"),5:(7,"repeated:"),
                    6:(8,"if["),9:(11,"scaled:"),10:(12,"doubled")}
    positions={}
    scopes={}
    for run in ("lf","crlf"):
        observed=rows(models[run])
        source=git(repo,"show",meta[run]["revision"]+":worker.q").splitlines()
        matches={}
        for idx,(line,token) in native_index.items():
            row=observed[".pv.quote",idx]
            loc=row.get("source")
            column=source[line-1].index(token.encode())+1
            matches[str(idx)] = dict(expected=[line,column],located=[loc["line"],loc["column"]] if loc else None,
                                     status=row["status"],count=row["count"])
        positions[run]=matches
        scopes[run]=functions(models[run])[".pv.quote"]["status"]
    lexical={}
    for run in ("lexical-lf","lexical-crlf"):
        doc=native[run]
        loc=rows(models[run])[".pv.literalraw",0]
        f=functions(models[run])[".pv.literalraw"]
        lexical[run] = dict(before=doc["before"],during=doc["during"],after=doc["after"],source_status=loc["status"],
                            function_notes=f.get("notes",[]))
    matched=all(x["expected"]==x["located"] for group in positions.values() for x in group.values())
    retained_drift=all(v["before"]==v["after"]==["a\tb","a\tb","a  b",3] and v["during"]==["a b","a\tb","a  b",3]
                       for v in lexical.values())
    # The status or group must disclose a source mismatch or profiling change. A precise source citation alone
    # cannot establish the original implementation returned the observed string.
    drift_disclosed=all(("tab" in json.dumps(functions(models[k])[".pv.literalraw"].get("notes",[])).lower()
                         or "source" not in rows(models[k])[".pv.literalraw",0]) for k in lexical)
    verdict("QP2",matched and retained_drift and drift_disclosed,mapped_native_groups=positions,
            declaration_status=scopes,lexical_controls=lexical)

    overlapping={}
    good=True
    for run in ("lf","crlf"):
        g=rows(models[run])
        a,b=(g[".pv.quote",i] for i in (4,5))
        outer=g[".pv.quote",6].get("source") or {}
        multiple=g[".pv.quote",9].get("source") or {}
        starts=[(s["line"],s["column"]) for s in multiple.get("statements",[])]
        # One conditional group covers both its header and continuation; its inner assignment has no separate row or count.
        good &= (a["statement"]==b["statement"]=="repeated:p" and a.get("source",{}).get("line")==6
                 and b.get("source",{}).get("line")==7 and (outer.get("line"),outer.get("end_line"))==(8,10)
                 and len(outer.get("statements",[]))==1 and starts==[(11,2),(11,25)] and g[".pv.quote",9]["count"]==2)
        overlapping[run]=dict(equal_prefix=a["statement"],prefix_origins=[a.get("source",{}).get("line"),b.get("source",{}).get("line")],
                              conditional_span=[outer.get("line"),outer.get("end_line")],same_line_statement_starts=starts)
    from nested import project as nested_project
    nested_repo = dest/"nested"
    nested_ref = nested_project(nested_repo)
    nested_packet = HERE/"nested-recorded"
    nested_model = result(profile(atlas,nested_repo,nested_ref,nested_packet/"rows.json",nested_packet/"capture.json"))
    repeated = [g for g in nested_model["groups"] if g["statement"]=="if[price"]
    measured = [[g["native_line"],g["count"],g.get("source",{}).get("line"),g.get("source",{}).get("end_line")] for g in repeated]
    # An independently visible third matching prefix at source line four is INSIDE the first group.
    native_nested = read(nested_packet/"native.json")
    assert native_nested["before"]==native_nested["during"]==native_nested["after"]==[0,3,5]
    inner_separately_counted = any(g.get("source",{}).get("line")==4 for g in nested_model["groups"])
    nested_ok = measured==[[2,3,3,5],[5,3,6,7]] and not inner_separately_counted
    verdict("QP3",good and nested_ok,source_groups=overlapping,three_matching_nested_prefixes=dict(source_lines=[3,4,6],
            reported_indexes_count_and_spans=measured,native_outputs=native_nested["after"],interior_has_separate_row=inner_separately_counted,
            original_rows_sha256=digest(nested_packet/"rows.json"),source_revision=nested_ref))

    controls={}
    def mutated(label, raw, metadata, *, fresh_digest=True):
        datafile,metafile=dest/(label+"-rows.json"),dest/(label+"-meta.json")
        save(datafile,raw)
        m=deepcopy(metadata)
        if fresh_digest:
            m["data_sha256"]=digest(datafile)
        save(metafile,m)
        proc=profile(atlas,repo,refs["head"],datafile,metafile)
        controls[label]=dict(exit_code=proc.returncode,diagnostic=proc.stderr.strip())
        return proc

    unmodified=raws["crlf"]
    deletion=[r for r in unmodified if (r["Name"],r["Line"])!=(".pv.quote",5)]
    missing=mutated("dropped-existing-row",deletion,meta["crlf"],fresh_digest=False)
    recaptured=result(mutated("declared-shorter-export",deletion,meta["crlf"]))
    omitted=(".pv.quote",5) not in rows(recaptured)
    unused=functions(recaptured)[".pv.never"]
    verdict("QP4",missing.returncode!=0 and "digest" in missing.stderr.lower() and omitted and len(recaptured["groups"])==len(deletion)
            and unused["reported_groups"]==0 and "missing" in recaptured["scope"].lower(),
            previous_digest_rejected=bool(missing.returncode),missing_row_stays_absent=omitted,declared_unused_groups=unused["reported_groups"],
            scope=recaptured["scope"])
    replaced={}
    for run,function in (("replaced",".pv.routed"),("clipped-spaces",".pv.inner")):
        new=rows(models[run])[function,0]
        old=rows(models["crlf"])[function,0]
        replace_file=meta[run]["sources"][0]
        assert replace_file==meta["crlf"]["sources"][0]
        identities=[next(f for f in meta[k]["functions"] if f["name"]==function) for k in ("crlf",run)]
        replaced[run]=dict(old_display=old["statement"],new_display=new["statement"],replaced_status=new["status"],
                           same_file_digest=replace_file["sha256"],origin_line=identities[0]["line"],
                           original_literal_sha256=identities[0]["text_sha256"],replacement_literal_sha256=identities[1]["text_sha256"],
                           source_attached="source" in new,unchanged_quote_mapped=all(v.get("source") for v in models[run]["groups"] if v["name"]==".pv.quote"))
    tamper={}
    for which in ("source","body","revision"):
        m=deepcopy(meta["crlf"])
        if which=="source":
            m["sources"][0]["sha256"]="0"*64
        elif which=="body":
            next(f for f in m["functions"] if f["name"]==".pv.inner")["text_sha256"]=None
        else:
            m["revision"]=refs["base"]
        p=mutated("wrong-"+which,unmodified,m)
        selected=[] if p.returncode else [g for g in result(p)["groups"] if which!="body" or g["name"]==".pv.inner"]
        tamper[which]=bool(p.returncode or all("source" not in x for x in selected))
    verdict("QP5",all(not v["source_attached"] and v["unchanged_quote_mapped"] and v["original_literal_sha256"]!=v["replacement_literal_sha256"]
                      for v in replaced.values()) and replaced["clipped-spaces"]["old_display"]==replaced["clipped-spaces"]["new_display"]
            and all(tamper.values()), live_replacements=replaced, withheld_or_rejected=tamper)

    accurate=all(rows(models[k])[r["Name"],r["Line"]]["native"]==r and
                 (rows(models[k])[r["Name"],r["Line"]]["total_ns"],rows(models[k])[r["Name"],r["Line"]]["own_ns"])
                 ==(timespan(r["Total"]),timespan(r["Own"])) for k,native_rows in raws.items() for r in native_rows)
    nul,minus,one=read(REC/"duration-examples.json")
    bad={}
    for label,value in (("native-null",nul),("json-null",None),("malformed","1ms"),("minus-one",minus),("duplicate",None)):
        changed=deepcopy(unmodified)
        if label=="duplicate":
            changed.append(changed[-1])
        else:
            changed[0]["Own"]=value
        proc=mutated(label,changed,meta["crlf"])
        if proc.returncode:
            bad[label] = dict(rejected=True)
        else:
            entry=rows(result(proc))[changed[0]["Name"],changed[0]["Line"]]
            bad[label]=dict(rejected=False,reported=entry["own_ns"],status=entry["timing_status"])
    valid_bad=all(v["rejected"] or k=="minus-one" and v["reported"]==-1 and "signed" in v["status"] for k,v in bad.items())
    verdict("QP6",accurate and valid_bad and one=="0D00:00:00.000000001",
            lossless_raw_measurements=accurate, checked_rows=sum(map(len,raws.values())),duration_controls=bad)

    flags=[]
    for run in ("lf","crlf","replaced","clipped-spaces","lexical-crlf"):
        flag="--base-qprof" if run=="lf" else "--head-qprof"
        flags.extend([flag,REC/run/"rows.json",REC/run/"capture.json"])
    bundle=dest/"bundle"
    call=invoke([atlas,"bundle","--repo",repo,"--base",refs["base"],"--head",refs["head"],"--out",bundle,*flags])
    formats={}
    for fmt in ("html","text"):
        standalone=profile(atlas,repo,refs["head"],REC/"crlf/rows.json",REC/"crlf/capture.json",fmt)
        formats[fmt]=standalone.returncode==0 and ".pv.quote" in standalone.stdout
    available=call.returncode==0 and (bundle/"data/qprof.json").exists() and (bundle/"qprof.html").exists()
    verdict("QP7",available and all(formats.values()),ordinary_bundle=available,formats=formats,bundle_error=call.stderr.strip(),
            browser="See separate navigation receipt for browser-level checks.")

    public={}
    for target,pub in zip(protocol["public_source_only"],[torq,tick]):
        rev=target["revision"]
        path=target["path"]
        lines=git(pub,"show",rev+":"+path).splitlines()
        head=target["lines"][-1]
        raw=lines[head-1]
        needle=".Q.hdpf"
        pos=raw.index(needle.encode())+1
        plain=result(invoke([atlas,"search",needle,"--path",path,"--repo",pub,"--ref",rev,"--format","json"]))
        seen=any(m["path"]==path and m["line"]==head and m["column"]==pos for m in plain["matches"])
        no_meta=result(profile(atlas,pub,rev,REC/"crlf/rows.json"))
        wrong=profile(atlas,pub,rev,REC/"crlf/rows.json",REC/"crlf/capture.json")
        public[target["project"]]=dict(revision=rev,blob=git(pub,"rev-parse",rev+":"+path).decode().strip(),path=path,line=head,column=pos,
            line_sha256=sha256(raw).hexdigest(),locatable=seen,raw_groups_with_source=sum("source" in g for g in no_meta["groups"]),
            mismatched_application_rejected=bool(wrong.returncode and "revision" in wrong.stderr.lower()))
    verdict("QP8",all(p["locatable"] and p["raw_groups_with_source"]==0 and p["mismatched_application_rejected"] for p in public.values()),
            inspected=public)
    executable_commit = invoke(["git","-C",atlas.parent,"rev-parse","HEAD"])
    return dict(questions=questions,negative_controls=controls,source_revisions=refs,profiler_revision=PROFILER,
                executable_checkout=executable_commit.stdout.strip() if executable_commit.returncode==0 else None,
                native_receipt_sha256=digest(REC/"receipt.json"),protocol_sha256=digest(HERE/"protocol.json"))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    for key in ("atlas","dest","tick","torq","profiler-repo"):
        cli.add_argument("--"+key,type=Path,required=True)
    cli.add_argument("--require-correct",action="store_true")
    opt=cli.parse_args()
    data=check(opt.atlas.resolve(),opt.dest.resolve(),opt.tick.resolve(),opt.torq.resolve(),opt.profiler_repo.resolve())
    print(json.dumps(data,indent=2,sort_keys=True))
    if opt.require_correct and not all(q["passed"] for q in data["questions"].values()):
        raise SystemExit(1)
