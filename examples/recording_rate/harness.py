"""Run the registered q recording experiment. This optional producer needs a locally licensed q."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import math
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
SEGMENTS=HERE.parent/"recording_segments"
sys.path.insert(0,str(SEGMENTS))
from experiment import native, qtext
from fixture import fixture_git
from publisher import encoded, initialize, publish

PROTOCOL=json.loads((HERE/"protocol.json").read_bytes())
SETTINGS=PROTOCOL["workload"]
MODES=("plain","single","rotate","delayed")
BATCH=SETTINGS["rows_per_batch"]
CAP=SETTINGS["cap_events"]
NS=1_000_000_000


def sources():
    return {"business.q":HERE/"business.q","instrument.q":HERE/"instrument.q","timing.q":HERE/"timing.q","recorder.q":SEGMENTS/"recorder.q"}


def fixture(repo):
    git=fixture_git(repo)
    for name,src in sources().items():
        shutil.copyfile(src,repo/name)
    git("add",".")
    git("commit","-qm","Book and aggregate synthetic rows with selectable bounded recording")
    return git("rev-parse","HEAD")


def manifest(rev,run,runtime):
    src=sources()
    site,=[n for n,s in enumerate(src["instrument.q"].read_text().splitlines(),1) if ".sg.put " in s]
    return dict(schema_version=2,revision=rev,run_id=run,scenario="Repeated sixteen-row booking and aggregation batches",producer="Native bounded q booking experiment",
                runtime=runtime,streams=[],sites={"booked":dict(source="instrument.q",line=site)},
                sources=[dict(id=name,path=name,scope="revision",sha256=sha256(p.read_bytes()).hexdigest()) for name,p in sorted(src.items())])


def oracle(n):
    rows=[]
    totals=[dict(desk=i,bookings=0,net=0,notional=0) for i in range(8)]
    for i in range(n):
        desk=i%8
        qty=(1+(3*i)%29)*(-1 if i%3==0 else 1)
        cents=9900+(17*i)%211
        rows.append(dict(id=i,desk=desk,qty=qty,cents=cents))
        totals[desk]["bookings"]+=1
        totals[desk]["net"]+=qty
        totals[desk]["notional"]+=qty*cents
    return dict(ledger=rows,summary=totals)


def sample(values,pct):
    return sorted(values)[max(0,math.ceil(len(values)*pct/100)-1)]


class Flushes:
    def __init__(self,q,root,slow,executor):
        self.q=q
        self.root=root
        self.slow=slow
        self.executor=executor
        self.pending=None
        self.entries=[]

    def send(self,mode):
        assert self.pending is None
        begun=time.perf_counter_ns()
        packet=self.q.prepare(mode)
        prepared=time.perf_counter_ns()
        def durable():
            entered=time.perf_counter_ns()
            if self.slow:
                time.sleep(SETTINGS["slow_publisher_milliseconds"]/1000)
            writing=time.perf_counter_ns()
            ack=publish(self.root,"book@1","Booking worker",packet)
            ended=time.perf_counter_ns()
            return ack,dict(segment=packet["segment"],prepare_roundtrip_ns=prepared-begun,worker_start_ns=entered-prepared,
                            injected_delay_ns=writing-entered,durable_publish_ns=ended-writing)
        self.pending=self.executor.submit(durable)

    def acknowledge(self,wait=False):
        if self.pending is None or not (wait or self.pending.done()):
            return False
        ack,stats=self.pending.result()
        before=time.perf_counter_ns()
        self.q.ack(ack)
        stats["ack_roundtrip_ns"]=time.perf_counter_ns()-before
        self.entries.append(stats)
        self.pending=None
        return True


def timed(q,root,mode,rate,batches):
    rotating=mode in ("rotate","delayed")
    attempted_since_prepare=0
    active_ns=[]
    roundtrips=[]
    lags=[]
    expected=BATCH*batches
    # Create the thread pool outside the interval. Submitting a worker may still allocate its first thread.
    with ThreadPoolExecutor(max_workers=1) as executor:
        flush=Flushes(q,root,mode=="delayed",executor)
        start=time.perf_counter_ns()
        for batch in range(batches):
            due=start+((batch+1)*BATCH*NS)//rate
            remaining=(due-time.perf_counter_ns())/NS
            if remaining>0:
                time.sleep(remaining)
            if rotating:
                flush.acknowledge()
                if attempted_since_prepare>=CAP and flush.pending is None:
                    flush.send("checkpoint")
                    attempted_since_prepare=0
            send=time.perf_counter_ns()
            lags.append(max(0,send-due))
            observed=q.value(f".bk.timed {batch*BATCH}j")
            returned=time.perf_counter_ns()
            assert observed["count"]==(batch+1)*BATCH and observed["active_ns"]>=0
            active_ns.append(observed["active_ns"])
            roundtrips.append(returned-send)
            attempted_since_prepare+=BATCH
            if batch+1==batches:
                last_business=returned
            elif rotating and attempted_since_prepare>=CAP:
                flush.acknowledge()
                if flush.pending is None:
                    flush.send("checkpoint")
                    attempted_since_prepare=0
        if mode!="plain":
            flush.acknowledge(wait=True)
            flush.send("finish")
            flush.acknowledge(wait=True)
        done=time.perf_counter_ns()
    return dict(offered_rate=rate,bookings=expected,application_wall_ns=last_business-start,
                end_to_end_ns=done-start,drain_ns=done-last_business,q_batch_active_ns=sum(active_ns),
                q_batch_p95_ns=sample(active_ns,95),batch_roundtrip_ns=sum(roundtrips),batch_count=batches,
                start_lag_p50_ns=sample(lags,50),start_lag_p95_ns=sample(lags,95),start_lag_max_ns=max(lags),
                flushes=flush.entries)


def cells(smoke):
    rate_order=SETTINGS["offered_rows_per_second"]
    for repeat in range(1,2 if smoke else SETTINGS["repeats"]+1):
        rates=rate_order if repeat%2 else list(reversed(rate_order))
        for rate in rates:
            # Balance period for each condition and reverse the adjacent rate at each repeat.
            ordered=MODES[repeat-1:]+MODES[:repeat-1]
            for mode in ordered:
                yield repeat,rate,mode


def run(binary,dest,smoke):
    dest.mkdir()
    revision=fixture(dest/"repo")
    traces=dest/"traces"
    traces.mkdir()
    work=dest/"work"
    work.mkdir()
    batches=8 if smoke else SETTINGS["batches"]
    expected=oracle(BATCH*batches)
    data=[]
    cold_hash=None
    for repeat,rate,mode in cells(smoke):
        run_id=f"r{repeat}-{rate}-{mode}"
        app=work/run_id
        app.mkdir()
        files=sources()
        for name in ["business.q","timing.q"]+([] if mode=="plain" else ["recorder.q","instrument.q"]):
            shutil.copyfile(files[name],app/name)
        folder=traces/run_id
        with native(binary,app) as q:
            version=q.value('(.z.K;string .z.k)')
            runtime=f"q {version[0]} {version[1]}"
            q.value('system "l business.q";system "l timing.q";1b')
            if mode=="plain":
                q.value(".bk.method:.bk.post;1b")
            else:
                initialize(folder,manifest(revision,run_id,runtime))
                q.value('system "l recorder.q";system "l instrument.q";1b')
                q.value(f'.sg.start[{qtext(run_id)};"book@1";{qtext(run_id+"-writer")};{CAP}j;{SETTINGS["max_row_bytes"]}j]')
                q.value(".bk.method:.bk.observed;1b")
            measurement=timed(q,folder,mode,rate,batches)
        # A fresh q process reads the actual binary file. Check identities and ordered rows in full.
        with native(binary,app) as reader:
            check=reader.value("get `:business.qbin")
        assert check==expected,run_id
        binary_hash=sha256((app/"business.qbin").read_bytes()).hexdigest()
        if cold_hash is None: cold_hash=binary_hash
        assert cold_hash==binary_hash
        measurement.update(run_id=run_id,repeat=repeat,mode=mode,cold_ledger_sha256=binary_hash)
        data.append(measurement)
        shutil.rmtree(app)
        print(f"Completed {run_id} · {len(measurement['flushes'])} closed segments",flush=True)
    facts=dict(protocol_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),revision=revision,
               runtime=runtime,platform=dict(os=platform.system(),architecture=platform.machine(),kernel=platform.release(),
               filesystem=subprocess.check_output(["stat","-f","-c","%T",dest],text=True).strip(),python=platform.python_version()),
               smoke=smoke,business=dict(rows=len(expected["ledger"]),summary=expected["summary"],
               cold_file_sha256=cold_hash,ordered_rows_sha256=sha256(encoded(expected["ledger"])).hexdigest()),runs=data)
    (dest/"timings.json").write_bytes(encoded(facts))


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--q",default="q")
    cli.add_argument("--dest",type=Path,required=True)
    cli.add_argument("--smoke",action="store_true")
    args=cli.parse_args()
    run(args.q,args.dest,args.smoke)
