"""Replay every archived segment through the ordinary importer and reducer and summarize paired rates."""
from argparse import ArgumentParser
from collections import defaultdict
from hashlib import sha256
import gzip
import json
from pathlib import Path
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from harness import BATCH, CAP, HERE, MODES, NS, SETTINGS, cells, fixture, oracle
from publisher import encoded, receipt


def read(path):
    return json.loads(path.read_bytes())


def package(capture,dest):
    """Archive the original native JSONL files and manifests without their machine paths or timestamps."""
    dest.mkdir()
    with (dest/"timings.json.gz").open("wb") as compressed:
        with gzip.GzipFile(filename="",fileobj=compressed,mode="wb",mtime=0) as stream:
            stream.write((capture/"timings.json").read_bytes())
    with ZipFile(dest/"raw-traces.zip","w") as z:
        for f in sorted((capture/"traces").glob("*/*")):
            if f.name=="manifest.json" or f.suffix==".jsonl":
                name=f.relative_to(capture/"traces").as_posix()
                info=ZipInfo(name,(2000,1,1,0,0,0))
                info.external_attr=0o644<<16
                z.writestr(info,f.read_bytes(),compress_type=ZIP_DEFLATED,compresslevel=9)
    (dest/"receipts.json").write_bytes(encoded({p.name:receipt(p.read_bytes()) for p in sorted(dest.iterdir())}))


def cli(args):
    p=subprocess.run(args,capture_output=True,timeout=90)
    if p.returncode:
        raise RuntimeError(p.stderr.decode(errors="replace"))
    return p.stdout


def audit_run(atlas,repo,rev,run,root,z):
    run_id=run["run_id"]
    out=root/run_id
    out.mkdir()
    raw=z.read(run_id+"/manifest.json")
    (out/"manifest.json").write_bytes(raw)
    manifest=json.loads(raw)
    ps,=manifest["streams"]
    assert manifest["run_id"]==run_id and manifest["revision"]==rev and ps["id"]=="book@1"
    descriptor=ps["segments"]
    expected_sequences=[]
    segments=[]
    previous=0
    for i,desc in enumerate(descriptor,1):
        name=desc["log"]
        assert name==f"book@1.{i:06d}.jsonl"
        data=z.read(run_id+"/"+name)
        assert receipt(data)=={k:desc[k] for k in ("bytes","sha256")}
        (out/name).write_bytes(data)
        *events,footer=[json.loads(line) for line in data.splitlines()]
        assert footer["run_id"]==run_id and footer["process"]=="book@1" and footer["segment"]==i
        assert footer["first_seq"]==previous+1 and footer["last_seq"]<=run["bookings"]
        drops=footer["last_seq"]-previous-len(events)
        assert drops==footer["dropped"]>=0
        assert len(events)<=CAP and footer["record"]==("finish-v2" if i==len(descriptor) else "checkpoint-v2")
        # Each app booking is inserted once and numbered in ledger order. The raw capture must not report
        # an arbitrary later booking at an earlier sequence position.
        seqs=[e["seq"] for e in events]
        assert seqs==sorted(set(seqs)) and all(previous<seq<=footer["last_seq"] for seq in seqs)
        assert all(e["record"]=="event-v2" and e["kind"]=="insert" and e["topic"]=="bookings" and
                   e["rows"]==1 and e["correlation"]==str(e["seq"]-1) for e in events)
        expected_sequences.extend(seqs)
        previous=footer["last_seq"]
        segments.append(dict(first_seq=footer["first_seq"],last_seq=previous,retained=len(events),dropped=drops))
    assert previous==run["bookings"] and len(segments)==len(run["flushes"])
    trace=out/"normalized.json"
    cli([atlas,"import-trace",out/"manifest.json","--repo",repo,"--ref",rev,"--output",trace])
    normalized=read(trace)
    stream,=normalized["processes"]
    assert normalized["probe_manifest"]==receipt(raw) and stream["complete"]
    assert stream["last_seq"]==run["bookings"] and stream["dropped"]==sum(s["dropped"] for s in segments)
    assert [s["artifact"] for s in stream["segments"]]==[{k:desc[k] for k in ("bytes","sha256")} for desc in descriptor]
    reduced=json.loads(cli([atlas,"trace",trace,"--repo",repo,"--ref",rev,"--format","json"]))
    assert [(e["seq"],e["correlation"]) for e in reduced["events"]]==[(s,str(s-1)) for s in expected_sequences]
    site=manifest["sites"]["booked"]
    assert all(e["source"]==site["source"] and e["line"]==site["line"] and e["process"]=="book@1" for e in reduced["events"])
    assert not reduced["deliveries"] and not reduced.get("spans",[]) and not reduced["profiles"]
    if run["mode"]=="single":
        assert len(segments)==1 and len(expected_sequences)==min(CAP,run["bookings"])
    return dict(run_id=run_id,raw_manifest=receipt(raw),normalized_trace=receipt(trace.read_bytes()),segments=segments,
                retained=len(expected_sequences),dropped=stream["dropped"],raw_segment_bytes=sum(d["bytes"] for d in descriptor))


def stats(numbers):
    return dict(min=min(numbers),median=median(numbers),max=max(numbers))


def metrics(run,trace=None):
    count=run["bookings"]
    metrics=dict(q_active_ms=run["q_batch_active_ns"]/1e6,application_ms=run["application_wall_ns"]/1e6,
                 end_to_end_ms=run["end_to_end_ns"]/1e6,app_rate=count*NS/run["application_wall_ns"],all_in_rate=count*NS/run["end_to_end_ns"],
                 tail_ms=run["drain_ns"]/1e6,start_lag_p95_ms=run["start_lag_p95_ns"]/1e6,batch_roundtrip_ms=run["batch_roundtrip_ns"]/1e6)
    if trace:
        for field in ("prepare_roundtrip_ns","durable_publish_ns","ack_roundtrip_ns","injected_delay_ns","worker_start_ns"):
            metrics[field.replace("_ns","_ms")]=sum(f[field] for f in run["flushes"])/1e6
        metrics.update(segments=len(trace["segments"]),retained=trace["retained"],retention_pct=100*trace["retained"]/count,dropped=trace["dropped"])
    return metrics


def qualify(atlas,filestore):
    checksums=read(filestore/"receipts.json")
    assert all(receipt((filestore/name).read_bytes())==x for name,x in checksums.items())
    clocks=json.loads(gzip.decompress((filestore/"timings.json.gz").read_bytes()))
    smoke=clocks["smoke"]
    expected_cells=list(cells(smoke))
    measurements=clocks["runs"]
    assert [(r["repeat"],r["offered_rate"],r["mode"]) for r in measurements]==expected_cells
    expected=oracle(BATCH*(8 if smoke else SETTINGS["batches"]))
    assert clocks["business"]["ordered_rows_sha256"]==sha256(encoded(expected["ledger"])).hexdigest()
    assert clocks["business"]["summary"]==expected["summary"]
    assert clocks["protocol_sha256"]==sha256((HERE/"protocol.json").read_bytes()).hexdigest()
    rows=[]; profiles={}; result=[]
    with TemporaryDirectory() as tmp:
        root=Path(tmp)
        repo=root/"repo"
        rev=fixture(repo)
        assert rev==clocks["revision"]
        with ZipFile(filestore/"raw-traces.zip") as z:
            expected_members = []
            for run in measurements:
                if run["mode"]!="plain":
                    prefix=run["run_id"]+"/"
                    expected_members.append(prefix+"manifest.json")
                    expected_members.extend(prefix+f"book@1.{i:06d}.jsonl" for i in range(1,len(run["flushes"])+1))
            assert sorted(z.namelist())==sorted(expected_members)
            for run in measurements:
                assert run["bookings"]==len(expected["ledger"]) and run["cold_ledger_sha256"]==clocks["business"]["cold_file_sha256"]
                assert run["end_to_end_ns"]==run["application_wall_ns"]+run["drain_ns"]
                trace=None
                if run["mode"]!="plain":
                    trace=audit_run(atlas,repo,rev,run,root,z)
                    rows.append(trace)
                elif run["flushes"]:
                    raise ValueError("Probe-free run unexpectedly has recorder output.")
                profiles[run["offered_rate"],run["mode"],run["repeat"]]=metrics(run,trace)
    for rate in SETTINGS["offered_rows_per_second"]:
        for mode in MODES:
            values=[v for (r,k,_),v in profiles.items() if (r,k)==(rate,mode)]
            aggregate={key:stats([v[key] for v in values]) for key in values[0]}
            paired=defaultdict(list)
            for (r,k,no),v in profiles.items():
                if (r,k)!=(rate,mode): continue
                base=profiles[r,"plain",no]
                for metric in ("end_to_end_ms","q_active_ms","application_ms"):
                    paired[metric+"_delta_vs_plain"].append(v[metric]-base[metric])
                if mode in ("rotate","delayed"):
                    single=profiles[r,"single",no]
                    paired["additional_events_vs_single"].append(v["retained"]-single["retained"])
                    paired["end_to_end_ms_delta_vs_single"].append(v["end_to_end_ms"]-single["end_to_end_ms"])
            result.append(dict(offered_rate=rate,mode=mode,repeats=len(values),pace_95pct=sum(v["app_rate"]>=.95*rate for v in values),
                               metrics=aggregate,paired={key:stats(v) for key,v in paired.items()}))
    version=subprocess.run(["git","-C",atlas.parent,"rev-parse","HEAD"],capture_output=True,text=True)
    return dict(smoke=smoke,executable_checkout=version.stdout.strip() if version.returncode==0 else None,
                protocol_sha256=clocks["protocol_sha256"],synthetic_revision=rev,platform=clocks["platform"],runtime=clocks["runtime"],
                business=clocks["business"],run_count=len(measurements),archives=checksums,verified_recorder_runs=len(rows),
                native_runs=rows,cells=result)


if __name__=="__main__":
    p=ArgumentParser(description=__doc__)
    p.add_argument("--atlas",type=Path,required=True)
    p.add_argument("--recorded",type=Path,required=True,help="Directory of archived raw traces and timings")
    p.add_argument("--package",type=Path,help="Package a fresh native harness result into a new --recorded directory before validating it")
    opts=p.parse_args()
    if opts.package:
        package(opts.package,opts.recorded)
    print(json.dumps(qualify(opts.atlas.resolve(),opts.recorded),sort_keys=True,indent=2))
