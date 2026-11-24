"""Summarize paired observations and keep the original serial release checks separate."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from paired import digest


def summary(doc):
    by_task={}
    names=list(doc["implementations"])
    # Canonical JSON sorts object keys; the first measured sample records the actual A arm.
    first=doc["samples"][0]["implementation"]
    last=next(n for n in names if n!=first)
    for workload in ("torq","large"):
        for task in ("review","bundle"):
            samples={n:[r for r in doc["samples"] if (r["implementation"],r["workload"],r["task"])==(n,workload,task)] for n in names}
            a,b=samples[first],samples[last]
            assert [r["pair"] for r in a]==[r["pair"] for r in b]
            delta=[round((y["seconds"]-x["seconds"])*1000,2) for x,y in zip(a,b)]
            by_task[workload+"-"+task]=dict(arms={n:dict(median_s=round(median(r["seconds"] for r in rows),4),
                min_s=round(min(r["seconds"] for r in rows),4),max_s=round(max(r["seconds"] for r in rows),4),
                peak_rss_kib=max(r["peak_rss_kib"] for r in rows)) for n,rows in samples.items()},
                paired_median_delta_ms=round(median(delta),2),delta_ms=delta)
    return dict(first_arm=first,second_arm=last,start=doc["start"],end=doc["end"],cells=by_task)


def phase_delta(doc):
    result={}
    for w in ("torq","large"):
        rows=[r for r in doc["phases"] if r["workload"]==w]
        keys={k for r in rows for k in r["buckets"]}
        medians={}
        for n in ("rc1","rc2"):
            sample=[r for r in rows if r["implementation"]==n]
            medians[n]={k:median(r["buckets"].get(k,{}).get("exclusive_ns",0)/1e6 for r in sample) for k in keys}
        result[w]=[dict(stage=k,rc1_ms=round(medians["rc1"][k],2),rc2_ms=round(medians["rc2"][k],2),
                        difference_ms=round(medians["rc2"][k]-medians["rc1"][k],2))
                   for k in sorted(keys,key=lambda k:-(medians["rc2"][k]-medians["rc1"][k]))]
    return result


def output_differences(folder):
    result={}
    for w in ("torq","large"):
        arms={}
        for n in ("rc1","rc2"):
            artifacts=folder/f"first-{n}-{w}"/"bundle"
            review=json.loads((artifacts/"data/review.json").read_bytes())
            lineage=json.loads((artifacts/"data/lineage.json").read_bytes())
            edits=Counter(c.get("source_edits",{}).get("executable",{}).get("status","unreported") for c in review["changes"])
            arms[n]=dict(files={p.relative_to(artifacts).as_posix():p.stat().st_size for p in sorted(artifacts.rglob("*")) if p.is_file()},
                         function_changes=len(review["changes"]),executable_edit_statuses=edits,
                         amendment_sites=len(lineage.get("amend_sites",[])),clone_groups=len(review.get("clone_changes",{}).get("groups",[])))
        result[w]=arms
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release",type=Path,required=True)
    parser.add_argument("--trial",type=Path,required=True)
    args=parser.parse_args()
    release=json.loads((args.release/"pairs.json").read_bytes())
    trial=json.loads((args.trial/"pairs.json").read_bytes())
    profiles=json.loads((args.release/"diagnostics.json").read_bytes())
    result=dict(release=summary(release),trial=summary(trial),phase_medians=phase_delta(profiles),
                release_output=output_differences(args.release),registered_protocol=release["protocol_sha256"],
                render_trial=dict(base="a87c7fb763622d21bcdea2d15745f33a9c6cd9f8",
                                  commit="156b02408961e19dee17524196e0e90b4e1dcdc3",tree="8e55d16ca463b9231641469553d927f36b96855d",
                                  integrated_patch="0905ae2",render_blob="db1d76ecdb6b11d391751a571b85d6cd3e0d1154"),
                methodology="Uninstrumented CLI wall/RSS, separately instrumented monotonic elapsed buckets, and separately instrumented cProfile runs.")
    print(json.dumps(result,sort_keys=True,indent=2))
