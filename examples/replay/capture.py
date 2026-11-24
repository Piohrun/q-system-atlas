#!/usr/bin/env python3
"""Collect a bounded, two-process native trace of the bundled repricing function."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import create_demo
from atlas.repository import git, resolve
from atlas.runtime import load_trace

# Both harnesses replay the same input. Only the assertion on the final stored price differs.
SUBSCRIBER_BY_DIGEST = {
    "74548f62e1d8f7c83ff2360d6f860bef89ea21b7e46a2f068efad69dfd815ea0": "subscriber.base.q",
    "cebb32e6b8e2f8fb31b20a00a5dd175e4a15e609b26e8f06c0421dfde6949f55": "subscriber.q",
}
LABELS = {"tickerplant-1": "Tickerplant", "rdb-1": "Intraday RDB"}


def collect(q, cwd, profile):
    def start(script, *args):
        return subprocess.Popen([q, script, *args, "-q"], cwd=cwd, env={**os.environ, "QUDSPATH": ""},
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    hub = start("publisher.q")
    sink = None
    try:
        if not select.select([hub.stdout], [], [], 8)[0]:
            raise RuntimeError("Publisher failed to report its port")
        port = hub.stdout.readline().strip()
        if not port.isdigit():
            raise RuntimeError("Publisher failed to start the loopback fixture")
        sink = start("subscriber.q", port, "timed" if profile else "counts")
        sink.wait(timeout=8)
        suboutput, suberrors = sink.communicate()
        puboutput, puberrors = hub.communicate(".atrace.finish[];\nexit 0\n", timeout=8)
        if sink.returncode or hub.returncode or suberrors or puberrors:
            raise RuntimeError(f"Replay fixture failed: {suberrors}{puberrors}")
        return {p: [json.loads(s) for s in out.splitlines() if s.strip()]
                for p, out in (("tickerplant-1", puboutput), ("rdb-1", suboutput))}
    finally:
        for process in (sink, hub):
            if process is not None and process.poll() is None:
                process.kill()
            if process is not None:
                process.communicate()


def capture(repo, revision, q, cwd, profile, run_id):
    source = git(repo, "cat-file", "blob", revision + ":src/pricing.q")
    digest = hashlib.sha256(source).hexdigest()
    if digest not in SUBSCRIBER_BY_DIGEST:
        raise ValueError("Native replay requires a trusted synthetic base or head version of src/pricing.q")
    (cwd / "pricing.q").write_bytes(source)
    harness = {"probe": "probe.q", "publisher": "publisher.q", "subscriber": SUBSCRIBER_BY_DIGEST[digest]}
    for name, file in harness.items():
        shutil.copyfile(HERE / file, cwd / (name + ".q"))
    version = subprocess.run([q, "-q"], cwd=cwd, input='-1 string .z.K;\n-1 string .z.k;\nexit 0\n',
                             capture_output=True, text=True, timeout=8, check=True)
    if version.stderr or len(version.stdout.splitlines()) != 2:
        raise RuntimeError("Unable to read version from the supplied q runtime")
    raw = collect(q, cwd, profile)
    sources = [dict(id="pricing", path="src/pricing.q", scope="revision", sha256=digest)]
    locations = {}
    for name in ("publisher", "subscriber", "probe"):
        path = HERE / harness[name]
        sources.append(dict(id=name, path="examples/replay/" + path.name, scope="harness",
                            sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
        for i, line in enumerate(path.read_text().splitlines(), 1):
            for site in ("subscription", "filtered", "sent", "received", "inserted", "invoked"):
                if f";`{site};" in line:
                    locations[site] = {"source": name, "line": i}
    events, streams, profiles = [], [], []
    for pid, records in raw.items():
        end, = [r for r in records if r["record"] == "finish"]
        streams.append(dict(id=pid, label=LABELS[pid], last_seq=end["last_seq"], dropped=end["dropped"], complete=True))
        for rec in records:
            if rec["record"] == "event":
                e = dict(process=pid, **{k: rec[k] for k in ("seq", "kind", "topic", "correlation", "peer")},
                         **locations[rec["site"]])
                if rec["rows"] is not None:
                    e["rows"] = rec["rows"]
                events.append(e)
            elif rec["record"] == "profile" and profile:
                profiles.append(dict(process=pid, source="pricing", line=1, function=".desk.reprice",
                                     method="timed-calls", count=1, duration_ns=rec["duration_ns"], clock="q .z.p wall clock"))
    return dict(kind="atlas-trace", schema_version=1, scenario="One trade through the intraday RDB", revision=revision,
                producer="Atlas native replay probe v1", runtime="q " + " · ".join(version.stdout.splitlines()),
                run_id=run_id, sources=sources, events=events, processes=streams, profiles=profiles)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, help="Already-generated synthetic system demo repository.")
    p.add_argument("--ref", default="HEAD")
    p.add_argument("--q", default="q", help="Locally licensed q executable")
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--run-id", default="synthetic-replay-1", help="Local identifier for this capture.")
    p.add_argument("--without-profile", action="store_true", help="Skip timing the replayed function.")
    args = p.parse_args()
    q = shutil.which(args.q)
    if not q:
        sys.exit("Provide a locally licensed q executable with --q")
    with tempfile.TemporaryDirectory() as root:
        cwd = Path(root)
        repo = args.repo
        if repo is None:
            repo = cwd / "repo"
            create_demo(repo, system=True)
        revision = resolve(repo, args.ref)
        data = capture(repo, revision, q, cwd, not args.without_profile, args.run_id)
        target = cwd / "capture.json"
        target.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        checked = load_trace(target, revision, repo=repo)
        if ([e["kind"] for e in data["events"]] != ["subscribe", "filter", "send", "receive", "insert", "call"]
            or len(checked["deliveries"]) != 1 or checked["limitations"]):
            raise ValueError("Native capture did not show the expected local sequence and delivery")
        shutil.copyfile(target, args.output)


if __name__ == "__main__":
    main()
