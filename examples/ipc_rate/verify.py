"""Check archived q business outcomes and IPC traces offline, without running q."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from examples.ipc_rate.measure import HERE, MODES, SCRIPTS, check_stream, digest, expected


def verify(report, directory):
    source = {name:sha256((HERE/name).read_bytes()).hexdigest() for name in SCRIPTS}
    source["probe.q"] = sha256((HERE.parent/"instrumentation/probe.q").read_bytes()).hexdigest()
    if report["schema_version"] != 1 or source != report["source_sha256"]:
        raise ValueError("Native scripts differ from the recorded workload.")
    keys, rates, blocks, cap = (report[k] for k in ("keys","rates","blocks","cap_per_worker"))
    if (type(keys) is not int or not 17<=keys<=4096 or type(blocks) is not int or not 1<=blocks<=9
            or not isinstance(rates,list) or not 2<=len(rates)<=4 or any(type(n) is not int or not 50<=n<=20000 for n in rates)
            or len(set(rates)) != len(rates) or type(cap) is not int or not 0<cap<keys+keys//17 or report["retry_every"]!=17):
        raise ValueError("Invalid bounded workload design.")
    state, acks = expected(keys)
    application = json.loads((directory/"application.json").read_bytes())
    if application != dict(sink_state=state,client_acks=acks):
        raise ValueError("The independently read state or acknowledgements differ from the oracle.")
    if (report["oracle_state_sha256"],report["oracle_acks_sha256"])!=(digest(state),digest(acks)):
        raise ValueError("Oracle digests differ.")
    n = len(acks)
    schedule = [(b+1,r,m) for b in range(blocks) for r in (rates if b%2==0 else reversed(rates))
                for m in MODES[b%3:]+MODES[:b%3]]
    if [(r["block"],r["target_attempts_per_second"],r["mode"]) for r in report["runs"]] != schedule:
        raise ValueError("Recorded cohort differs from the expected alternating schedule.")
    audited = {}
    for mode in MODES:
        limit = None if mode=="plain" else cap if mode=="capped" else n
        for peer in ("sender","sink"):
            audited[mode,peer] = check_stream(directory/mode/(peer+".jsonl"),peer,n,limit)
    for r in report["runs"]:
        retained = audited[r["mode"],"sender"]["retained"]
        expected_fields = dict(client_acknowledgements=n,server_requests=n,server_stored_rows=keys,server_unique_keys=keys,
                               retries=keys//17,sum_value=sum(state["values"]),business_keys=keys,attempts=n,retained_pairs=retained,
                               attempts_without_recorded_pair=n-retained,unmatched_retained_sends=0,unmatched_retained_receives=0,
                               acks_sha256=digest(acks),business_state_sha256=digest(state),runtime=report["runtime"])
        if any(r.get(k)!=v for k,v in expected_fields.items()):
            raise ValueError("A run disagrees with the application oracle or observed matched prefix.")
        for peer in ("sender","sink"):
            stream=r["streams"][peer]
            if any(stream.get(k)!=v for k,v in audited[r["mode"],peer].items()):
                raise ValueError("Stream receipts differ from the archived bytes.")
            for k in ("encode_ns","write_ns"):
                if type(stream[k]) is not int or stream[k]<0 or r["mode"]=="plain" and stream[k]!=0:
                    raise ValueError("Invalid export timing.")
        if (not 0<r["sync_total_ns"]<=r["application_ns"] or not 0<=r["sync_median_ns"]<=r["sync_p95_ns"]
                or r["achieved_attempts_per_second"]!=round(n*1e9/r["application_ns"],3)):
            raise ValueError("A reported rate or interval differs from the measured application window.")
    shared = {(s["mode"],s["target_attempts_per_second"]):s for s in report["summary"]}
    if len(shared)!=len(report["summary"]) or set(shared)!={(m,r) for m in MODES for r in rates}:
        raise ValueError("Summary conditions differ from the measured runs.")
    for (mode, rate), s in shared.items():
        same=[r for r in report["runs"] if r["mode"]==mode and r["target_attempts_per_second"]==rate]
        headers=("achieved_attempts_per_second","application_ns","sync_median_ns","sync_p95_ns")
        if (s["runs"]!=len(same) or s["retained_pairs"]!=same[0]["retained_pairs"] or
            s["median"]!={k:median(r[k] for r in same) for k in headers} or
            s["worker_medians"]!={p:{k:median(r["streams"][p][k] for r in same) for k in ("encode_ns","write_ns")} for p in ("sender","sink")}):
            raise ValueError("Summary does not match its underlying runs.")
    return dict(runs=len(schedule),attempts_per_run=n,business_keys=keys,verified=True)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--report",type=Path,default=HERE/"observed/measurements.json")
    cli.add_argument("--streams",type=Path,default=HERE/"observed/streams")
    args=cli.parse_args()
    try:
        print(json.dumps(verify(json.loads(args.report.read_bytes()),args.streams),indent=2,sort_keys=True))
    except (ValueError,OSError,KeyError,TypeError) as exc:
        cli.exit(1,f"ipc rate: {exc}\n")
