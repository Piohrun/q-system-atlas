"""Run genuine q checkpoints, failed and repeated publication, an actual killed writer and fresh ledger reads."""
from argparse import ArgumentParser
from contextlib import contextmanager
import json
import os
from pathlib import Path
import select
import shutil
import signal
import subprocess
from tempfile import TemporaryDirectory

from fixture import HERE, SOURCES, fixture, manifest
from publisher import encoded, initialize, publish, receipt, unpack


def qtext(value):
    return '("c"$0x'+value.encode().hex()+')'


class Driver:
    def __init__(self,process):
        self.p=process

    def ask(self,source):
        self.p.stdin.write(('-1 .j.j .ctl.ask '+qtext(source)+';\n').encode())
        self.p.stdin.flush()
        if not select.select([self.p.stdout],[],[],5)[0]:
            raise RuntimeError("Native q did not return the requested observation.")
        row=self.p.stdout.readline()
        if not row:
            raise RuntimeError("Native q exited without a result.")
        return json.loads(row)

    def value(self,source):
        result=self.ask(source)
        if not result["ok"]:
            raise ValueError(f"{source}: {result['value']}")
        return result["value"]

    def rejected(self,source,message):
        row=self.ask(source)
        assert row==dict(ok=False,value=message),row
        return row["value"]

    def prepare(self,mode):
        return self.value(".sg.prepare `"+mode)

    def ack(self,confirmation):
        token,data=confirmation
        return self.value(".sg.ack["+qtext(token)+';("c"$0x'+data.hex()+')]')


@contextmanager
def native(binary,work):
    p=subprocess.Popen([binary,"-q"],cwd=work,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
    try:
        header=b'.ctl.ask:{[code] @[{[s] (`ok`value)!(1b;value s)};code;{[e] (`ok`value)!(0b;e)}]};\n'
        p.stdin.write(header)
        q=Driver(p)
        yield q
    finally:
        if p.poll() is None:
            p.stdin.write(b'exit 0\n')
            p.stdin.flush()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        err=p.stderr.read()
        for file in (p.stdin,p.stdout,p.stderr):
            file.close()
        if err:
            raise RuntimeError(err.decode(errors="replace"))


def load(q, tracked=True):
    for name in SOURCES if tracked else ["business.q"]:
        q.value('system "l '+name+'";1b')


def start(q,run,pid,session):
    args=";".join(qtext(x) for x in (run,pid,session))
    return q.value(".sg.start["+args+";2j;256j]")


def checkpoint(q,root,pid,label,mode):
    p=q.prepare(mode)
    token=publish(root,pid,label,p)
    q.ack(token)
    return p


def cold(binary,work):
    with native(binary,work) as q:
        return q.value("get `:business.qbin")


def inspect(root):
    manifest_bytes=(root/"manifest.json").read_bytes()
    doc=json.loads(manifest_bytes)
    streams={}
    for stream in doc["streams"]:
        pid=stream["id"]
        previous=0
        events=[]
        segments=[]
        for i,desc in enumerate(stream["segments"],1):
            data=(root/desc["log"]).read_bytes()
            assert receipt(data)=={k:desc[k] for k in ("bytes","sha256")}
            lines=[json.loads(row) for row in data.splitlines()]
            *current,footer=lines
            assert footer["process"]==pid and footer["run_id"]==doc["run_id"] and footer["segment"]==i
            assert footer["first_seq"]==previous+1
            assert footer["dropped"]==footer["last_seq"]-previous-len(current)
            assert all(x["record"]=="event-v2" and previous<x["seq"]<=footer["last_seq"] for x in current)
            assert [e["seq"] for e in current]==sorted({e["seq"] for e in current})
            assert i==len(stream["segments"]) or footer["record"]=="checkpoint-v2"
            previous=footer["last_seq"]
            events.extend(current)
            segments.append(dict(footer,raw=desc))
        streams[pid]=dict(segments=segments,events=events)
    return dict(manifest=receipt(manifest_bytes),streams=streams)


def book(q,id,qty):
    return q.value(f".demo.book[{id};{qty}]")


def business_rows(rows):
    return [dict(id=i,qty=v) for i,v in rows]


def workspace(base,name):
    work=base/name
    work.mkdir()
    for f in SOURCES:
        shutil.copyfile(HERE/f,work/f)
    return work


def publisher_exit_before_manifest(root,pid,label,packet):
    """Kill only the disposable publisher, at the boundary after the segment file+directory sync."""
    import publisher
    child=os.fork()
    if child==0:
        real=publisher.sync_new
        def cut(path,data,fd,*,replace=False):
            if replace:
                os._exit(86)
            real(path,data,fd,replace=replace)
        publisher.sync_new=cut
        try:
            publish(root,pid,label,packet)
        finally:
            os._exit(87)
    _,status=os.waitpid(child,0)
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status)==86
    assert not inspect(root)["streams"]
    raw,_=unpack(packet)
    assert (root/(pid+".000001.jsonl")).read_bytes()==raw
    return dict(exit_code=86,durable_orphan=receipt(raw),prior_manifest_has_streams=False)


def run(binary,dest):
    dest.mkdir()
    with TemporaryDirectory() as tmp:
        base=Path(tmp)
        revision=fixture(base/"app")
        complete=dest/"complete"
        crashed=dest/"crashed"
        ref=[(101,7),(102,11),(103,13),(104,17)]
        checks={}
        with native(binary,workspace(base,"untreated")) as q:
            load(q,False)
            ver=q.value('(.z.K;string .z.k)')
            untreated=[q.value(f".desk.book[{i};{n}]") for i,n in ref]
        runtime=f"q {ver[0]} {ver[1]}"
        initialize(complete,manifest(revision,"bounded-complete",runtime))
        worker=workspace(base,"complete")
        pid,label="book@1","Book writer"
        with native(binary,worker) as q:
            load(q)
            start(q,"bounded-complete",pid,"complete-session-1")
            q.value(".demo.begin 1j")
            result=[book(q,*ref[0])]
            first=q.prepare("checkpoint")
            original,foot=unpack(first)
            assert foot["last_seq"]==2 and foot["dropped"]==0
            checks["wrong_pending_mode"]=q.rejected(".sg.prepare `finish","other segment pending")
            obstacle=base/"file-as-parent"
            obstacle.write_text("regular file")
            try:
                publish(obstacle,pid,label,first)
            except NotADirectoryError:
                checks["failed_publication"]="Opening a regular file as a segment directory raised ENOTDIR."
            else: raise AssertionError("Filesystem obstacle should fail.")
            assert inspect(complete)["streams"]=={}
            # The return and next inserts now go into the new active buffer. Neither a failed save nor
            # an overflow of that buffer changes the already prepared data.
            q.value(".demo.end 1j")
            result += [book(q,*ref[1]),book(q,*ref[2])]
            before_ack=q.value(".sg.status[]")
            assert before_ack==dict(seq=5,active=2,dropped=1,pending=True,number=1,closed=False)
            assert q.prepare("checkpoint")==first
            checks["in_flight"]=dict(previous_payload=receipt(original),active=before_ack)
            checks["foreign_ack"]=q.rejected('.sg.ack["not-this-preparation";""]',"stale or foreign acknowledgement")
            # Immutable destination conflict: publication must not edit the existing bytes or update its manifest.
            conflict=base/"conflict"
            initialize(conflict,manifest(revision,"bounded-complete",runtime))
            wrong_path=conflict/(pid+".000001.jsonl")
            wrong_path.write_bytes(b"existing competing bytes\n")
            try: publish(conflict,pid,label,first)
            except ValueError as err: checks["conflict"]=str(err)
            else: raise AssertionError("Conflict was accepted")
            assert wrong_path.read_bytes()==b"existing competing bytes\n" and not inspect(conflict)["streams"]
            assert q.prepare("checkpoint")==first
            checks["publisher_exit"]=publisher_exit_before_manifest(complete,pid,label,first)
            assert q.prepare("checkpoint")==first
            token=publish(complete,pid,label,first)
            manifest_once=(complete/"manifest.json").read_bytes()
            assert publish(complete,pid,label,first)==token and (complete/"manifest.json").read_bytes()==manifest_once
            checks["same_footer_wrong_bytes"]=q.rejected(".sg.ack["+qtext(token[0])+';"other bytes"]',"acknowledged bytes differ from prepared segment")
            assert q.prepare("checkpoint")==first
            q.ack(token)
            second=q.prepare("checkpoint")
            checks["stale_ack"]=q.rejected(".sg.ack["+qtext(first["token"])+';""]',"stale or foreign acknowledgement")
            q.ack(publish(complete,pid,label,second))
            empty=checkpoint(q,complete,pid,label,"checkpoint")
            assert unpack(empty)[1]["first_seq"]==6 and unpack(empty)[1]["last_seq"]==5
            result.append(book(q,*ref[3]))
            last=q.prepare("finish")
            checks["finish_intake"]=q.rejected(".demo.begin 2j","event intake closed")
            assert q.ack(publish(complete,pid,label,last)) is True
            checks["after_finish"]=q.rejected(".sg.prepare `checkpoint","recorder finished")
            assert result==untreated==[7,18,31,48]
        assert cold(binary,worker)==business_rows(ref)
        closed=inspect(complete)
        events=closed["streams"][pid]["events"]
        assert [e["seq"] for e in events]==[1,2,3,4,6]
        spans=[(r["seq"],r["span"]["id"],r["span"]["phase"]) for r in events if "span" in r]
        assert spans==[(1,1,"enter"),(3,1,"return")]

        initialize(crashed,manifest(revision,"bounded-crash",runtime))
        killed=workspace(base,"killed")
        with native(binary,killed) as q:
            load(q)
            start(q,"bounded-crash",pid,"crash-session-1")
            q.value(".demo.begin 1j")
            book(q,201,19)
            durable=checkpoint(q,crashed,pid,label,"checkpoint")
            prefix=(crashed/"manifest.json").read_bytes()
            book(q,202,23)
            q.value(".demo.end 1j")
            status=q.value(".sg.status[]")
            assert status["seq"]==4 and status["active"]==2
            os.kill(q.p.pid,signal.SIGKILL)
            assert q.p.wait(timeout=5)==-signal.SIGKILL
        assert (crashed/"manifest.json").read_bytes()==prefix
        assert cold(binary,killed)==business_rows([(201,19),(202,23)])
        before_restart=inspect(crashed)["streams"][pid]
        assert [r["seq"] for r in before_restart["events"]]==[1,2]
        assert before_restart["segments"][-1]["record"]=="checkpoint-v2"
        restart=workspace(base,"restart")
        with native(binary,restart) as q:
            load(q)
            start(q,"bounded-crash","book@2","crash-session-2")
            q.value(".demo.begin 1j")
            assert book(q,301,29)==29
            prepared=q.prepare("checkpoint")
            checks["restart_foreign_ack"]=q.rejected(".sg.ack["+qtext(durable["token"])+';""]',"stale or foreign acknowledgement")
            q.ack(publish(crashed,"book@2",label,prepared))
            q.value(".demo.end 1j")
            checkpoint(q,crashed,"book@2",label,"finish")
        assert cold(binary,restart)==business_rows([(301,29)])
        final=inspect(crashed)
        assert final["streams"][pid]==before_restart
        assert [e["seq"] for e in final["streams"]["book@2"]["events"]]==[1,2,3]
        with native(binary,workspace(base,"byte-budget")) as q:
            load(q)
            start(q,"bounded-bytes","book@bytes","bytes-session-1")
            large=q.value('.sg.put `kind`topic`site!(`call;300#"a";`enter)')
            small=q.value(".demo.begin 1j")
            packet=q.prepare("finish")
            _,boundary=unpack(packet)
            seq=[json.loads(s)["seq"] for s in packet["lines"][:-1]]
            assert large is False and small is True and seq==[2] and boundary["dropped"]==1
            checks["byte_budget"]=dict(row_budget_bytes=256,oversized_accepted=large,later_small_accepted=small,retained_seq=seq,footer=boundary)
        tests=dict(revision=revision,runtime=runtime,checks=checks,complete=dict(raw=closed,business=business_rows(ref),cumulative=untreated,span=spans),
                   crashed=dict(raw=final,sigkill=True,recorded_prefix=receipt(prefix),last_status_before_kill=status,
                                cold_business=business_rows([(201,19),(202,23)]),cold_restart_business=business_rows([(301,29)])),
                   protocol_sha256=receipt((HERE/"protocol.json").read_bytes())["sha256"])
        (dest/"native.json").write_bytes(encoded(tests))
    return tests


if __name__=="__main__":
    cli=ArgumentParser(description=__doc__)
    cli.add_argument("--q",default="q")
    cli.add_argument("--dest",type=Path,required=True)
    opts=cli.parse_args()
    run(opts.q,opts.dest)
