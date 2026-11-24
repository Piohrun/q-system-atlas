"""Compare a native q IPC run with an uninstrumented control on loopback."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git
from atlas.runtime import validate_trace

PEERS = ("book-a", "book-b@1", "book-b@2")
EXPECTED = {
    "replies": ["filtered", 1, 1, "badPrice", 1, 2],
    "remaining": 0,
    "sinks": {
        "book-a": {"prices": [11], "errors": 0},
        "book-b@1": {"prices": [11], "errors": 1},
        "book-b@2": {"prices": [17, 23], "errors": 0},
    },
}
SCRIPTS = ("sink.q", "publisher.q", "sink-probe.q", "publisher-probe.q", "probe.q")
SITES = ("subscribed", "unsubscribed", "filtered", "sent", "received", "inserted")


def create_fixture(repo, *, rejections=False):
    git = fixture_git(repo)
    for name in SCRIPTS:
        source = HERE.parent / "replay/probe.q" if name == "probe.q" else HERE / name
        shutil.copyfile(source, repo / name)
    if rejections:
        with (repo / "sink-probe.q").open("ab") as probe:
            probe.write((HERE / "rejection-probe.q").read_bytes())
        sink = repo / "sink.q"
        current = sink.read_bytes()
        if current.count(b"if[px<0;") != 1:
            raise ValueError("Missing synthetic subscriber boundary change")
        sink.write_bytes(current.replace(b"if[px<0;", b"if[px<1;"))
        git("add", ".")
        git("commit", "-qm", "Synthetic subscriber rejects prices below one")
        sink.write_bytes(current)
    git("add", ".")
    title = "Accept zero prices in synthetic subscriber" if rejections else "Synthetic native IPC acceptance workload"
    git("commit", "-qm", title)
    return git("rev-parse", "HEAD")


def records(stdout):
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def run(q, directory, mode):
    env = dict(os.environ, QUDSPATH="")
    sinks, ports = {}, []
    try:
        for peer in PEERS:
            sink = subprocess.Popen([q, "sink.q", peer, mode, "-q"], cwd=directory, env=env, stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            sinks[peer] = sink
            if not select.select([sink.stdout], [], [], 12)[0]:
                raise RuntimeError(f"{peer} did not open its local test port")
            port = sink.stdout.readline().strip()
            if not port.isdigit():
                raise RuntimeError(f"{peer} did not announce its port")
            ports.append(port)
        hub = subprocess.run([q, "publisher.q", *ports, mode, "-q"], cwd=directory, env=env,
                             capture_output=True, stdin=subprocess.DEVNULL, text=True, timeout=20)
        if hub.returncode or hub.stderr:
            raise RuntimeError(f"Publisher failed: {hub.stderr}")
        stages = records(hub.stdout)
        results = [r for r in stages if "replies" in r]
        if len(results) != 1:
            raise ValueError("Expected the publisher's application replies")
        state = dict(results[0], sinks={})
        logs = {"tp": [r for r in stages if "record" in r]}
        # Read the business table and the rejection count separately from the event stream.
        finish = ".atrace.finish[];\n" if mode == "recorded" else ""
        query = '-1 .j.j `prices`errors!(.epoch.book`price;.epoch.errors);\n' + finish + "exit 0\n"
        for peer, sink in sinks.items():
            out, err = sink.communicate(query, timeout=10)
            if sink.returncode or err:
                raise RuntimeError(f"{peer} failed: {err}")
            rows = records(out)
            snapshots = [r for r in rows if "prices" in r]
            if len(snapshots) != 1:
                raise ValueError(f"Missing application state for {peer}")
            state["sinks"][peer] = snapshots[0]
            logs[peer] = [r for r in rows if "record" in r]
        return state, logs
    finally:
        for proc in sinks.values():
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                stream.close()


def trace(repo, logs, revision, runtime, *, rejections=False):
    site_names = (*SITES, "rejected") if rejections else SITES
    sources, sites, processes, events = [], {}, [], []
    for name in SCRIPTS:
        data = (repo / name).read_bytes()
        sources.append(dict(id=name, path=name, scope="revision", sha256=hashlib.sha256(data).hexdigest()))
        for number, line in enumerate(data.decode().splitlines(), 1):
            for site in site_names:
                if "`" + site + ";" in line:
                    if site in sites:
                        raise ValueError(f"Ambiguous probe site {site}")
                    sites[site] = dict(source=name, line=number)
    if set(sites) != set(site_names):
        raise ValueError("Could not find each synthetic probe site")
    # Producer declaration. The wrapper emits the write marker after a successful
    # callback. The callback's q statement is a second, separately verified site.
    spelling = "`.epoch.book insert enlist px"
    statements = [(n, line.index(spelling) + 1) for n, line in enumerate((repo / "sink.q").read_text().splitlines(), 1)
                  if spelling in line]
    if len(statements) != 1:
        raise ValueError("Expected a unique synthetic business insert")
    line, column = statements[0]
    for peer, items in sorted(logs.items()):
        end, = [r for r in items if r["record"] == "finish"]
        label = "Tickerplant" if peer == "tp" else "Subscriber " + peer
        processes.append(dict(id=peer, label=label, complete=True, last_seq=end["last_seq"], dropped=end["dropped"]))
        for row in items:
            if row["record"] == "event":
                fields = ("kind", "topic", "seq", "peer", "correlation", "rows")
                event = {key: row[key] for key in fields if row.get(key) is not None}
                if row["site"] == "inserted":
                    event["write"] = dict(phase="after-success", statement=dict(source="sink.q", line=line, column=column))
                events.append(dict(event, process=peer, **sites[row["site"]]))
    return dict(kind="atlas-trace", schema_version=1, revision=revision, scenario="Fan-out and subscriber restart",
                producer="Native synthetic q IPC fixture", runtime=runtime,
                run_id=("fanout-reconnect-rejection-1" if rejections else "fanout-reconnect-1"),
                sources=sources, processes=processes, events=events, profiles=[])


def verify(repo, raw, state, control, *, rejections=False):
    if state != EXPECTED or control != EXPECTED:
        raise ValueError(f"Application outcomes differ from the expected replies or state: {state}, {control}")
    checked = validate_trace(raw, raw["revision"], repo=repo)
    episodes = [row for group in checked["subscriptions"] for row in group["intervals"]]
    if len(episodes) != 3 or any(row["status"] != "both markers recorded" for row in episodes):
        raise ValueError("Expected three distinct subscription lifecycles")
    if len(checked["write_observations"]) != 4 or any(
            row["phase"] != "after-success" or row["statement"]["source"] != "sink.q" for row in checked["write_observations"]):
        raise ValueError("Expected four separate successful callback markers citing the synthetic insert")
    deliveries = sorted((d["recipient"], d["correlation"]) for d in checked["deliveries"])
    expected = sorted([("book-a", "fanout"), ("book-b@1", "fanout"), ("book-b@1", "bad"), ("book-b@2", "fanout")])
    if deliveries != expected or not any("ack-only" in g and "unmatched send" in g for g in checked["limitations"]):
        raise ValueError(f"Unexpected delivery evidence: {deliveries}, {checked['limitations']}")
    counts = Counter(e["kind"] for e in checked["events"])
    expected_counts = dict(filter=1, subscribe=3, unsubscribe=3, send=5, receive=4, insert=4)
    if rejections:
        expected_counts["reject"] = 1
        rejected = [(e["process"],e["peer"],e["correlation"]) for e in checked["events"] if e["kind"] == "reject"]
        if rejected != [("book-b@1","tp","bad")]:
            raise ValueError(f"Unexpected subscriber rejection evidence: {rejected}")
    if counts != expected_counts:
        raise ValueError(f"Unexpected event counts: {counts}")
    if any(e["kind"] == "insert" and e["correlation"] == "bad" for e in checked["events"]):
        raise ValueError("Rejected callback emitted a write marker")
    return checked


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    parser.add_argument("--rejections", action="store_true", help="Add a rejection probe and two reviewable Git revisions")
    parser.add_argument("--fixture-only", action="store_true", help="Rebuild the source repository for the archived capture without starting q")
    parser.add_argument("--out", type=Path, required=True, help="Fresh output directory for evidence and fixture repository")
    args = parser.parse_args()
    q = shutil.which(args.q)
    if not q and not args.fixture_only:
        parser.error("Provide a licensed q executable")
    destination = args.out.resolve()
    if destination.exists():
        parser.error("Choose a new output directory")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix=".atlas-replay-") as tmp:
        output = Path(tmp) / "verified"
        output.mkdir()
        repo = output / "repo"
        revision = create_fixture(repo, rejections=args.rejections)
        if args.fixture_only:
            output.rename(destination)
            print(revision)
            return
        version = subprocess.run([q, "-q"], input='-1 string[.z.K]," ",string .z.k;\nexit 0\n',
                                 text=True, capture_output=True, check=True, timeout=8, cwd=repo)
        if version.stderr or not version.stdout.strip():
            raise RuntimeError("Could not identify native q")
        control, control_logs = run(q, repo, "control")
        if any(control_logs.values()):
            raise ValueError("Control unexpectedly emitted probe data")
        observed, logs = run(q, repo, "recorded")
        raw = trace(repo, logs, revision, "q " + version.stdout.strip(), rejections=args.rejections)
        validated = verify(repo, raw, observed, control, rejections=args.rejections)
        evidence = {"trace.json": raw, "application.json": dict(control=control, instrumented=observed)}
        for name, data in evidence.items():
            (output / name).write_text(json.dumps(data, sort_keys=True, indent=2) + "\n")
        output.rename(destination)
        print(f"{len(validated['deliveries'])} verified deliveries. Both application outcome sets matched.")


if __name__ == "__main__":
    main()
