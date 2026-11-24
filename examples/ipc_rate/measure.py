"""Measure native q loopback traffic, business equivalence and buffered capture loss."""
import argparse
from hashlib import sha256
import json
from math import ceil
import os
from pathlib import Path
import platform
import select
import shutil
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
MODES = ("plain","retained","capped")
SCRIPTS = ("sink.q","sender.q","receiver-probe.q","sender-probe.q","export.q")
sys.path.insert(0, str(HERE.parents[1]))
from atlas.system_demo import publish_directory


def digest(obj):
    return sha256(json.dumps(obj, separators=(",",":"),sort_keys=True).encode()).hexdigest()


def expected(keys):
    ids = list(range(1,keys+1))
    retries = keys//17
    acks = [ack for i in ids for ack in ((i,-i) if i%17==0 else (i,))]
    return dict(ids=ids,values=[1+i%37 for i in ids],retries=retries), acks


def check_stream(path, peer, n, capacity):
    if capacity is None:
        if path.exists():
            raise ValueError("Uninstrumented control emitted a probe file.")
        return dict(attempted=0,retained=0,dropped=0,bytes=0,sha256=None)
    data = path.read_bytes()
    lines = [json.loads(line) for line in data.splitlines()]
    prefix = min(n, capacity)
    if len(lines) != prefix + 1 or lines[-1] != dict(record="finish",last_seq=n,dropped=n-prefix):
        raise ValueError(f"{peer} lost event slots without accounting for them.")
    for i, event in enumerate(lines[:-1], 1):
        other, kind = ("sink","send") if peer=="sender" else ("sender","receive")
        if (event["record"] != "event" or event["seq"] != i or event["kind"] != kind or event["topic"]!="trade"
                or event["peer"] != other or event["correlation"] != str(i)):
            raise ValueError(f"{peer} retained a different ordered attempt at sequence {i}.")
    return dict(attempted=n,retained=prefix,dropped=n-prefix,bytes=len(data),sha256=sha256(data).hexdigest())


def parse_rows(text):
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def run(q, work, mode, rate, keys, cap):
    state, acks = expected(keys)
    attempts=len(acks)
    limit=attempts if mode=="retained" else cap if mode=="capped" else None
    env=dict(os.environ,QUDSPATH="")
    args=[str(limit or 0)]
    with subprocess.Popen([q,"sink.q",mode,*args,"-q"],cwd=work,env=env,text=True,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE) as sink:
        try:
            if not select.select([sink.stdout],[],[],12)[0]:
                raise RuntimeError("The disposable q sink did not announce its loopback port.")
            port=sink.stdout.readline().strip()
            if not port.isdigit() or not 1<=int(port)<=65535:
                raise RuntimeError(f"Could not open the q listener ({port!r}).")
            sender=subprocess.run([q,"sender.q",port,str(keys),str(rate),mode,*args,"-q"],cwd=work,env=env,
                                  capture_output=True,text=True,stdin=subprocess.DEVNULL,timeout=20)
            if sender.returncode or sender.stderr:
                raise RuntimeError("Sender failed: "+sender.stderr.strip())
            finish='-1 .j.j .ipcrate.export[`:sink.jsonl];\n' if limit is not None else ''
            stdout,err=sink.communicate('.ipcrate.report[];\n'+finish+'exit 0\n',timeout=12)
            if sink.returncode or err:
                raise RuntimeError("Sink failed: "+err.strip())
        finally:
            if sink.poll() is None:
                sink.kill()
                sink.wait()
    sender_rows, sink_rows = parse_rows(sender.stdout), parse_rows(stdout)
    if sink_rows[0] != state or sender_rows[0]["acks"] != acks:
        raise ValueError("A business row, retry or acknowledgement differs from the oracle.")
    statistics = sender_rows[0]
    elapsed=statistics["application_ns"]
    durations=statistics["durations_ns"]
    if (type(elapsed) is not int or elapsed<=0 or len(durations)!=attempts or
            any(type(t) is not int or t<0 for t in durations) or elapsed<sum(durations)):
        raise ValueError("Invalid native application timing.")
    workers = {}
    for peer, rows in (("sender",sender_rows),("sink",sink_rows)):
        export=rows[1] if limit is not None else dict(encode_ns=0,write_ns=0)
        if set(export)!={"encode_ns","write_ns"} or any(type(t) is not int or t<0 for t in export.values()):
            raise ValueError("Invalid encode or write interval.")
        workers[peer]=dict(check_stream(work/(peer+".jsonl"),peer,attempts,limit),**export)
    # Both audited streams contain the same unique, in-order attempt IDs with
    # reciprocal peers, so their shared retained prefix identifies matched pairs.
    matched = min(x["retained"] for x in workers.values())
    row = dict(mode=mode,target_attempts_per_second=rate,attempts=attempts,business_keys=keys,retries=state["retries"],
                client_acknowledgements=len(statistics["acks"]),server_stored_rows=len(sink_rows[0]["ids"]),
                server_unique_keys=len(set(sink_rows[0]["ids"])),server_requests=len(sink_rows[0]["ids"])+sink_rows[0]["retries"],
                application_ns=elapsed,achieved_attempts_per_second=round(attempts*1e9/elapsed,3),
                sync_total_ns=sum(durations),sync_median_ns=median(durations),
                sync_p95_ns=sorted(durations)[ceil(.95*attempts)-1],
                business_state_sha256=digest(sink_rows[0]),acks_sha256=digest(statistics["acks"]),
                sum_value=sum(state["values"]),retained_pairs=matched,attempts_without_recorded_pair=attempts-matched,
                unmatched_retained_sends=workers["sender"]["retained"]-matched,
                unmatched_retained_receives=workers["sink"]["retained"]-matched,
                streams=workers,runtime=sender_rows[-1]["runtime"])
    return row, dict(sink_state=sink_rows[0],client_acks=statistics["acks"])


def benchmark(q, rates, keys, cap, blocks, streams=None):
    attempts = keys + keys//17
    if (not 2<=len(rates)<=4 or len(set(rates))!=len(rates) or not all(50<=r<=20000 for r in rates)
            or not 17<=keys<=4096 or not 1<=cap<attempts or not 1<=blocks<=9
            or attempts/min(rates)>3):
        raise ValueError("Use 2–4 distinct rates of 50–20,000, 17–4,096 keys, a smaller positive cap and 1–9 blocks, with at most three paced seconds per run.")
    oracle, acknowledgements=expected(keys)
    files={name:(HERE/name).read_bytes() for name in SCRIPTS}
    files["probe.q"]=(HERE.parent/"instrumentation/probe.q").read_bytes()
    rows, archives=[], {}
    for b in range(blocks):
        for rate in rates if b%2==0 else reversed(rates):
            idx=b%len(MODES)
            for mode in MODES[idx:]+MODES[:idx]:
                with TemporaryDirectory(prefix="atlas-rate-") as tmp:
                    work=Path(tmp)
                    for path,data in files.items():
                        (work/path).write_bytes(data)
                    row, application = run(q,work,mode,rate,keys,cap)
                    rows.append(dict(row,block=b+1))
                    raw_state = json.dumps(application,sort_keys=True,indent=2)+"\n"
                    if archives.setdefault("application.json",raw_state) != raw_state:
                        raise ValueError("The application outcomes differ across control and recorded runs.")
                    if mode != "plain":
                        for peer in ("sender","sink"):
                            path = f"{mode}/{peer}.jsonl"
                            raw = (work/(peer+".jsonl")).read_text(encoding="utf-8")
                            if archives.setdefault(path,raw) != raw:
                                raise ValueError("Recorded event bytes differ across identical business scenarios.")
    versions={r["runtime"] for r in rows}
    if len(versions)!=1:
        raise ValueError("The native q version changed during the experiment.")
    summary=[]
    for rate in rates:
        for mode in MODES:
            chosen=[r for r in rows if r["mode"]==mode and r["target_attempts_per_second"]==rate]
            row={key:median(r[key] for r in chosen) for key in ("achieved_attempts_per_second","application_ns","sync_median_ns","sync_p95_ns")}
            costs={peer:{key:median(r["streams"][peer][key] for r in chosen) for key in ("encode_ns","write_ns")} for peer in ("sender","sink")}
            summary.append(dict(target_attempts_per_second=rate,mode=mode,median=row,worker_medians=costs,
                                retained_pairs=chosen[0]["retained_pairs"],runs=len(chosen)))
    if streams is not None:
        publish_directory(streams,archives)
    return dict(schema_version=1,runtime=versions.pop(),system=platform.system(),machine=platform.machine(),
                blocks=blocks,cap_per_worker=cap,keys=keys,retry_every=17,rates=rates,
                clock="q .z.p wall clock; pacing and acknowledgement measured at sender",
                source_sha256={p:sha256(v).hexdigest() for p,v in files.items()},oracle_state_sha256=digest(oracle),
                oracle_acks_sha256=digest(acknowledgements),summary=summary,runs=rows)


if __name__=="__main__":
    cmd=argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--q",default="q")
    cmd.add_argument("--rates",nargs="+",type=int,default=[400,2000])
    cmd.add_argument("--keys",type=int,default=256)
    cmd.add_argument("--cap",type=int,default=32)
    cmd.add_argument("--blocks",type=int,default=3)
    cmd.add_argument("--streams",type=Path,help="Save the verified retained and capped JSONL streams in a new directory.")
    opts=cmd.parse_args()
    try:
        binary=shutil.which(opts.q)
        if not binary: raise ValueError("Provide a locally licensed q executable.")
        report=benchmark(binary,opts.rates,opts.keys,opts.cap,opts.blocks,opts.streams)
        print(json.dumps(report,indent=2,sort_keys=True))
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError) as exc:
        cmd.exit(2,f"ipc rate: {exc}\n")
