"""Run the frozen reconnect protocol on loopback, comparing independent q business and socket state."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git

PROTOCOL = HERE / "protocol.json"
LEGACY_REVISION = "165bbf3a98e66c8a4026ed0117a4fe64fb3e7bb8"
ID = {"publisher": "publisher@1", "subscriber": "subscriber@1"}
MODES = {"paired":"paired", "suppress-send-defer-receive":"late",
         "suppress-receive":"quiet", "omit-receive-epoch":"partial"}


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")


def fixture(repo, *, legacy=False):
    git = fixture_git(repo)
    for file in sorted(HERE.glob("*.q")):
        source = HERE / "legacy" / file.name if legacy and file.name == "probe.q" else file
        shutil.copyfile(source, repo / file.name)
    git("add", ".")
    git("commit", "-qm", "Three loopback TCP connections between two long-lived q processes")
    return git("rev-parse", "HEAD")


def start(stack, q, repo, script, *arguments):
    proc = subprocess.Popen([q,script,*arguments,"-q"],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                            cwd=repo,env=dict(os.environ,QUDSPATH=""),bufsize=0)
    def cleanup():
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        for stream in (proc.stdin,proc.stdout,proc.stderr):
            stream.close()
    stack.callback(cleanup)
    return proc


def receive(proc):
    ready, _, _ = select.select([proc.stdout,proc.stderr],[],[],10)
    if proc.stderr in ready:
        raise RuntimeError(proc.stderr.readline().decode())
    if proc.stdout not in ready:
        raise TimeoutError("Timed out waiting for a native q response.")
    return json.loads(proc.stdout.readline())


def send(proc, expression):
    proc.stdin.write((expression+"\n").encode())
    proc.stdin.flush()


def end(proc, expression, recorded):
    query = expression + "\n" + (".rcprobe.finish[];\n" if recorded else "") + "exit 0\n"
    data, err = proc.communicate(query.encode(),timeout=8)
    if err or proc.returncode:
        raise ValueError(err.decode())
    rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    return rows[0], rows[1:]


def run(q, repo, plan, recorded):
    mode = "recorded" if recorded else "control"
    epochs = list(dict.fromkeys(m[0] for m in plan["messages"]))
    closes = []
    with ExitStack() as stack:
        server = start(stack,q,repo,"subscriber.q",mode)
        port = receive(server)["port"]
        if type(port) is not int or not 0 < port < 65536:
            raise ValueError("Expected an ephemeral loopback TCP listener")
        client = start(stack,q,repo,"publisher.q",str(port),mode)
        assert receive(client) == {"signal":"ready"}
        for ep in epochs:
            command = [f'.tx.open[`$"{ep}"]']
            for epoch, token, price, behavior in plan["messages"]:
                if epoch == ep:
                    command.append(f'.tx.send[`{token};{price};`{MODES[behavior]}]')
                    if ep == "epoch-2" and token == "orphan":
                        command.append(".tx.flush[]")
            send(client,";".join([*command,".tx.close[]","-1 .j.j (enlist `signal)!enlist `complete",""]))
            assert receive(client) == {"signal":"complete"}
            notice = receive(server)
            assert notice["signal"] == "closed"
            closes.append(notice["socket"])
        publisher, publog = end(client,'-1 .j.j `replies`opens`closes!(.tx.replies;.tx.opens;.tx.closes);',recorded)
        subscriber, sublog = end(server,'-1 .j.j `book`opens`closes!(.rx.book;.rx.opens;.rx.closes);',recorded)
    assert closes == subscriber["closes"]
    return dict(publisher=publisher,subscriber=subscriber), dict(publisher=publog,subscriber=sublog)


def prove(state, plan):
    pub, sub = state["publisher"], state["subscriber"]
    expected = [(e,t,v) for e,t,v,_ in plan["messages"]]
    assert pub["replies"] == list(range(1,len(expected)+1))
    assert [(r["epoch"],r["request"],r["price"]) for r in sub["book"]] == expected
    epochs = list(dict.fromkeys(row[0] for row in expected))
    assert [r["epoch"] for r in pub["opens"]] == epochs
    assert len(epochs) == len(sub["opens"]) == len(sub["closes"]) == len(pub["closes"]) == 3
    local = [r["socket"] for r in pub["opens"]]
    remote = [r["remoteSocket"] for r in pub["opens"]]
    assert local == pub["closes"] and remote == sub["opens"] == sub["closes"]
    assert all(row["socket"] == remote[epochs.index(row["epoch"])] for row in sub["book"])
    if len(set(local)) >= len(epochs) or len(set(remote)) >= len(epochs):
        raise ValueError("This run did not demonstrate numeric handle reuse at both endpoints.")


def manifest(repo, revision, runtime):
    paths = sorted(repo.glob("*.q"))
    sources = [dict(id=p.name,path=p.name,scope="revision",sha256=sha256(p.read_bytes()).hexdigest()) for p in paths]
    def locate(filename, token):
        lines = (repo / filename).read_text().splitlines()
        found = [i for i,line in enumerate(lines,1) if token in line]
        if len(found) != 1:
            raise ValueError(token)
        return dict(source=filename,line=found[0])
    sites = {label:locate(script, "`"+label+"]") for label,script in (
        ("sent","publisher-probe.q"),("received","subscriber-probe.q"),
        ("released","subscriber-probe.q"),("written","subscriber-probe.q"))}
    statement = locate("subscriber.q","`.rx.book insert")
    line = (repo / "subscriber.q").read_text().splitlines()[statement["line"]-1]
    statement["column"] = line.index("`.rx.book") + 1
    sites["written"]["write"] = dict(phase="after-success",statement=statement)
    return dict(schema_version=2,revision=revision,run_id="three-connections-1",scenario="Same q processes reconnect twice",
                producer="Synthetic negotiated q connection protocol",runtime=runtime,sources=sources,sites=sites,
                workload_sha256=sha256(PROTOCOL.read_bytes()).hexdigest(),
                streams=[dict(id=pid,label=role,log=role+".jsonl") for role,pid in ID.items()])


def main():
    opts=argparse.ArgumentParser(description=__doc__)
    opts.add_argument("--q",default="q")
    opts.add_argument("--out",type=Path,required=True)
    opts.add_argument("--fixture-only",action="store_true")
    opts.add_argument("--historical-fixture-only",action="store_true",help="Rebuild the original v1 synthetic Git revision.")
    args=opts.parse_args()
    args.out.mkdir(parents=True,exist_ok=False)
    repo=args.out/"repo"
    revision=fixture(repo,legacy=args.historical_fixture_only)
    if args.fixture_only or args.historical_fixture_only:
        print(revision)
        return
    runtime=subprocess.check_output([args.q,"-q"],cwd=repo,
                                    input='-1 "q ",string[.z.K]," ",string .z.k;\nexit 0\n',text=True).strip()
    plan=json.loads(PROTOCOL.read_bytes())
    control,empty=run(args.q,repo,plan,False)
    observed,logs=run(args.q,repo,plan,True)
    for state in (control,observed):
        prove(state,plan)
    assert not any(empty.values())
    # Numeric handles can legitimately vary between runs. Compare the entire business state apart from those handles.
    def business(state):
        rows = [{k:v for k,v in row.items() if k != "socket"} for row in state["subscriber"]["book"]]
        return state["publisher"]["replies"], rows
    assert business(control)==business(observed)
    save(args.out/"application.json",dict(control=control,instrumented=observed))
    save(args.out/"manifest.json",manifest(repo,revision,runtime))
    for role,rows in logs.items():
        (args.out/(role+".jsonl")).write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows))
    print(revision)


if __name__=="__main__":
    main()
