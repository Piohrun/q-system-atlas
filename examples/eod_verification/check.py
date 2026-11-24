"""Grade two real source sites and the independent native q controls through ordinary Atlas commands."""
import argparse
from copy import deepcopy
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import subprocess

from cases import DATE, HERE, anchor, make_inputs, observation, project


def store(path, obj):
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    return path


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def lineage(atlas, repo, revision, cache, inputs=(), fmt="json", target=None):
    cmd = [atlas, "lineage", "--repo", repo, "--ref", revision, "--cache", cache, "--format", fmt]
    if target:
        cmd.append(target)
    for path in inputs:
        cmd.extend(["--eod-observation", path])
    return subprocess.run(cmd, capture_output=True, text=True, timeout=180)


def output(call):
    call.check_returncode()
    return json.loads(call.stdout)


def public_sites(atlas, tick, torq, cache, protocol):
    out = {}
    for labels, repo in zip(protocol["public"], [tick, torq]):
        case, project_name, rev, path, line, _, helper, _ = labels
        data = output(lineage(atlas, repo, rev, cache, target=helper))
        source = git(repo, "show", rev + ":" + path)
        raw_line = source.splitlines()[line-1]
        column = raw_line.index(helper.encode()) + 1
        row, = [s for s in data["eod_sites"] if (s["path"], s["line"], s["column"]) == (path, line, column)]
        evidence = {k:row[k] for k in ("helper","function","line","column","path","blob","source_sha256","table_selection","form")}
        evidence.update(project=project_name, revision=rev, line_sha256=sha256(raw_line).hexdigest(),
                        operands={k:o["form"] for k,o in row["operands"].items()},
                        guards=[(g["expression"],g["branch"]) for g in row.get("guards",[])],
                        observation_count=len(data.get("eod_observations",[])))
        valid = (evidence["blob"] == git(repo,"rev-parse",rev+":"+path).decode().strip()
                 and evidence["source_sha256"] == sha256(source).hexdigest() and evidence["observation_count"] == 0
                 and evidence["form"] == "fully supplied bracket expression" and evidence["table_selection"] == "runtime root-table selection"
                 and row["operands"]["sort_field"].get("literal") == "sym")
        args = row["operands"]
        if case == "EVP1":
            valid &= (row["function"] == ".u.end" and args["directory"].get("literal") == "." and
                      args["partition"].get("expression") == "x" and ".u.x" in args["notification"]["expression"])
        else:
            valid &= (row["function"] == ".replay.replaylog" and evidence["guards"] == [("basicmode","true")]
                      and args["directory"]["expression"] == "hdbdir" and ".replay.replaydate" in args["partition"]["expression"])
        out[case] = dict(passed=valid, **evidence)
    return out


def grade(atlas, dest, tick, torq):
    dest.mkdir()
    repo = dest / "repo"
    base, head = project(repo)
    raw = (HERE / "native.json").read_bytes()
    native = json.loads(raw)
    protocol = json.loads((HERE / "protocol.json").read_bytes())
    sources = native["source_revisions"]
    for side, rev in (("base",base),("head",head)):
        s = anchor(repo,".ev.dynamic",".Q.dpt",rev)
        assert dict(revision=rev,blob=s["blob"],source_sha256=s["source_sha256"]) == sources[side]
    cases = native["cases"]
    captures = make_inputs(repo, head, native)
    files = {name:store(dest/(name+".json"),v) for name,v in captures.items()}
    old = cases["base-native"]
    prev = observation(repo,base,".ev.dynamic",".Q.dpt","writer-base","old-root",old["before"],old,old["outcome"])
    old_file = store(dest/"base.json",prev)
    cache = dest/"cache.sqlite"
    doc = output(lineage(atlas,repo,head,cache))
    positive = output(lineage(atlas,repo,head,cache,files.values()))
    roots = {(r["instance"],r["root"]["id"]):r for r in positive["eod_observations"]}
    questions = {}
    def verdict(code, good, **facts):
        questions[code] = dict(passed=bool(good), **facts)

    groups = {s["function"]:s for s in doc["eod_sites"]}
    pairs = [(".ev.literal",".Q.dpft"),(".ev.dynamic",".Q.dpt"),(".ev.multi",".Q.hdpf"),
             (".ev.long",".Q.dpfts"),(".ev.unsorted",".Q.dpts")]
    anchors = {}
    full = True
    source_lines = git(repo,"show",head+":sites.q").splitlines()
    for function, helper in pairs:
        source = groups[function]
        marker = anchor(repo,function,helper)
        span = source["statement"]
        line = source_lines[span["line"]-1]
        full &= all(source[k] == v for k,v in marker.items())
        full &= line[span["column"]-1:span["end_column"]-1].startswith(helper.encode()+b"[")
        full &= line[span["end_column"]-2:span["end_column"]-1] == b"]"
        full &= source["form"] == "fully supplied bracket expression" and source["phase"] == "function body"
        anchors[function] = [marker["line"],marker["column"],span["end_column"],helper]
    literal, dynamic = groups[".ev.literal"]["operands"], groups[".ev.dynamic"]["operands"]
    verdict("EV1", full and not doc.get("eod_observations") and literal["table"]["literal"] == "trades" and
            literal["directory"].get("address") == "relative" and literal["sort_field"]["literal"] == "sym"
            and all(a["form"] == "runtime expression" for a in dynamic.values()), source_anchors=anchors)

    negatives = {}
    template = captures["replace"]
    def reject(label, value, companions=()):
        path = store(dest/("control-"+label+".json"),value)
        result = lineage(atlas,repo,head,cache,[*companions,path])
        negatives[label] = dict(exit_code=result.returncode, diagnostic=result.stderr.strip())
        return result.returncode != 0 and result.stderr.startswith("qatlas:") and "Traceback" not in result.stderr

    inactive_cases = {}
    for name, spelling in [("plan",".Q.dpt"),("defer",".Q.dpt"),("text",".Q.dpt"),("other",".evshadow.dpt"),("skipped",".Q.dpt")]:
        fake = deepcopy(template)
        source = anchor(repo,".ev."+name,spelling)
        source["helper"] = ".Q.dpt"
        fake["windows"][0]["site"] = source
        inactive_cases[name] = reject(name,fake)
    inert = cases["inert"]
    types = inert["outcome"]["ok"]["member_types"]
    verdict("EV2", all(inactive_cases.values()) and groups[".ev.skipped"].get("inactive_branch") is True
            and groups[".ev.plan"]["form"] == "partial application" and types == [104,100,-11,10,-11]
            and not (inert["before"] or inert["after"]) and inert["actual"]["ok"]["text"] == ":db/"+DATE+"/trades"
            and inert["written"]["reader"]["raw"]["ok"]["rows"] == [{"sym":"GBP","qty":12},{"sym":"EUR","qty":7}], capture_rejections=inactive_cases, native_types=types,
            inactive_source=groups[".ev.skipped"].get("inactive_branch",False))

    mismatches = {}
    for key,val in (("revision",base),("blob","0"*40),("source_sha256","f"*64),
                    ("column",anchors[".ev.dynamic"][1]-1),("helper",".Q.dpft"),("process","historian")):
        fake = deepcopy(template)
        scope = fake if key in ("revision","process") else fake["windows"][0]["site"]
        scope[key] = val
        mismatches[key] = reject(key,fake)
    bundle_cmd = [atlas,"bundle","--repo",repo,"--base",base,"--head",head,"--cache",cache]
    wrong = subprocess.run(bundle_cmd+["--base-eod-observation",files["replace"],"--out",dest/"wrong-side"],
                           capture_output=True,text=True,timeout=45)
    mismatches["bundle_side"] = wrong.returncode != 0 and "revision" in wrong.stderr and not (dest/"wrong-side/index.html").exists()
    verdict("EV3", all(mismatches.values()), rejected=mismatches)

    observed = {}
    for name in ("root-a","root-b","root-a-restarted"):
        cap = captures[name]
        run = roots[(cap["instance"],cap["root"]["id"])]
        win, = run["windows"]
        row, = win["after"]["tables"][0]["samples"]
        observed[name] = [run["instance"],run["root"]["id"],run["run_id"],win["id"],row["qty"]]
    dup = deepcopy(captures["root-a"])
    dup["windows"][0]["outcome"]["detail"] += " (second claim)"
    distinct = reject("duplicate-scope",dup,[files["root-a"]])
    verdict("EV4", [a[:2] for a in observed.values()] == [["writer-3","desk-A"],["writer-3","desk-B"],["writer-4","desk-A"]]
            and all(a[2:4] == ["end-of-day","1"] for a in observed.values()) and [a[4] for a in observed.values()] == [41,87,56]
            and distinct, readbacks=observed, duplicate_scope_rejected=distinct)

    by_name = {name:roots[(c["instance"],c["root"]["id"])]["windows"][0] for name,c in captures.items()}
    error = by_name["error"]
    files_after = error["after"]["files"]
    prefix = DATE+"/trades/"
    added = error["evidence"]["files"]["added"]
    verdict("EV5", error["outcome"] == {"status":"error","detail":"type"} and
            set(added) == {"sym",prefix+"qty",prefix+"sym"} and prefix+".d" not in files_after and
            error["after"]["tables"][0]["status"] == "unavailable", outcome=error["outcome"], added=added,
            reader=error["after"]["tables"][0]["reason"])
    rep = by_name["replace"]
    stale = prefix+"retired"
    after = rep["after"]["tables"][0]
    fields = [c["name"] for c in after["physical_columns"]]
    verdict("EV6", fields == ["sym","qty"] and rep["before"]["files"][stale] == rep["after"]["files"][stale]
            and stale in rep["evidence"]["files"]["same_bytes"] and rep["evidence"]["previous_column_files_outside_new_schema"] == [stale]
            and after["samples"] == [{"sym":"CHF","qty":4}], present_outside_schema=stale,receipt=rep["after"]["files"][stale],
            current_fields=fields,current_rows=after["samples"])

    absent = cases["absent"]
    fake = deepcopy(template)
    cold = fake["windows"][0]["after"]
    cold["files"] = {p:r for p,r in absent["files"].items() if p.startswith(prefix) or p=="sym"}
    logical = absent["virtual"]["ok"]
    cold["tables"] = [dict(partition=DATE,table="trades",status="readable",row_count=logical["count"],samples=logical["rows"],
                           virtual_columns=["date"],physical_columns=[dict(name=c["name"],q_type=c["qtype"],attribute=c["attribute"],
                           enum_domain=None) for c in absent["late"]["physical"]["ok"]])]
    fabricated = reject("borrowed-prototype",fake)
    verdict("EV7", fabricated and not cold["files"] and "error" in absent["early"]["raw"] and "error" in absent["direct"]
            and logical["count"] == 0 and logical["cols"] == ["date","prototype","unrelated"], borrowed_readback_rejected=fabricated,
            early_watched_files=list(cold["files"]), logical_row_count=logical["count"], logical_fields=logical["cols"])

    attrs = by_name["sorted"]["after"]["tables"][0]
    expected_attrs = [("sym",20,"p","sym"),("qty",7,"",None)]
    for name,cap in captures.items():
        extracted = by_name[name]["after"]
        assert extracted["files"] == cap["windows"][0]["after"]["files"]
    measured = [(c["name"],c["q_type"],c["attribute"],c["enum_domain"]) for c in attrs["physical_columns"]]
    verdict("EV8", measured == expected_attrs and attrs["virtual_columns"] == ["date"] and attrs["row_count"]==2
            and after["virtual_columns"] == ["date"] and after["row_count"]==1 and
            all(r["revision"]==head for r in roots.values()), sorted_physical=measured, virtual=attrs["virtual_columns"],
            sorted_rows=attrs["samples"], checked_windows=len(roots))

    bundle = dest/"bundle"
    args = ["--base-eod-observation",old_file]
    for f in files.values():
        args.extend(["--head-eod-observation",f])
    subprocess.run(bundle_cmd+args+["--out",bundle],capture_output=True,text=True,timeout=60,check=True)
    model = json.loads((bundle/"data/eod.json").read_bytes())
    html = unescape((bundle/"eod.html").read_text())
    review = (bundle/"review.html").read_text()
    layout = {}
    for c in model["cases"]:
        if c["source"]["function"] in (".ev.literal",".ev.dynamic"):
            layout[c["side"]+"/"+c["source"]["function"]] = len(c["observations"])
    bundle_receipts = {c["receipt"]["sha256"] for side in model["captures"].values() for c in side}
    input_receipts = {sha256(f.read_bytes()).hexdigest() for f in [old_file,*files.values()]}
    routes = [c for c in model["cases"] if c["source"]["function"]==".ev.literal"]
    standalone = {}
    for fmt in ("text","html"):
        result = lineage(atlas,repo,head,cache,files.values(),fmt)
        result.check_returncode()
        standalone[fmt] = all(marker in result.stdout for marker in ("writer-2","blocked","error","trades","writer-4","desk-A"))
    verdict("EV9", model["base"] == base and model["head"] == head and layout == {"base/.ev.literal":0,"base/.ev.dynamic":1,
            "head/.ev.literal":2,"head/.ev.dynamic":4} and bundle_receipts == input_receipts and all(standalone.values())
            and 'href="eod.html"' in (bundle/"index.html").read_text()
            and all("eod.html#"+c["id"] in review for c in routes) and all(h in html for h in input_receipts)
            and stale in html and "source.html#side=head&path=sites.q&line=3&column="+str(anchors[".ev.dynamic"][1]) in html,
            bundle_windows=layout,original_file_sha256=sorted(input_receipts),standalone=standalone)
    public = public_sites(atlas,tick,torq,cache,protocol)
    verdict("EV10", all(c["passed"] for c in public.values()), public=public)
    return dict(protocol_sha256=native["protocol_sha256"],native_sha256=sha256(raw).hexdigest(),source_revisions=sources,
                analyzer=doc["analyzer"],questions=questions,negative_controls=negatives,
                scope="Independent technical checks on synthetic q disk effects and two immutable public sources. Human outcomes are unmeasured.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ("atlas","dest","tick","torq"):
        cli.add_argument("--"+key,type=Path,required=True)
    cli.add_argument("--require-correct",action="store_true")
    opts = cli.parse_args()
    data = grade(opts.atlas.resolve(),opts.dest.resolve(),opts.tick.resolve(),opts.torq.resolve())
    print(json.dumps(data,indent=2,sort_keys=True))
    if opts.require_correct and not all(q["passed"] for q in data["questions"].values()):
        raise SystemExit(1)
