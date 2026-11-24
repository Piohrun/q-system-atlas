"""Run the preregistered native q workloads in fresh local processes, or stage their source only."""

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
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.demo import fixture_git

APP = ("application.q", "start.q", "disable.q", "resume.q")
CLOCK = "q .z.p UTC wall clock relative to process probe origin"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fixture(repo):
    git = fixture_git(repo)
    for name in APP:
        shutil.copyfile(HERE / name, repo / name)
    (repo / "start.q").write_text("\\t 250\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "Synthetic timer settings and business callback")
    shutil.copyfile(HERE / "start.q", repo / "start.q")
    git("add", "start.q")
    git("commit", "-qm", "Request 10 ms for the first timer window")
    return git("rev-parse", "HEAD")


def native(binary, root, mode, instrument):
    lines = [r"\l application.q", ".timer.busy:" + ("1b;" if mode == "busy" else "0b;")]
    if instrument:
        lines.append(r"\l observer.q")
    lines.append('-1 "NATIVE ",.j.j (string .z.K;string .z.k;.z.i);')
    lines.append('system "l start.q";' + (".obs.mark[4j];" if instrument else ""))
    (root / "launch.q").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with subprocess.Popen(
        [binary, "launch.q", "-q"],
        cwd=root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    ) as proc:
        pending = b""
        readers = [proc.stdout, proc.stderr]

        def receive(prefix):
            nonlocal pending
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    if line.startswith(prefix):
                        return json.loads(line[len(prefix) :])
                    if line.strip():
                        raise ValueError(f"Unexpected native q output: {line[:240]!r}")
                else:
                    ready, _, _ = select.select(readers, [], [], max(0, deadline - time.monotonic()))
                    if proc.stderr in ready:
                        error = os.read(proc.stderr.fileno(), 600)
                        if error:
                            raise ValueError(f"Native q error: {error!r}")
                        readers.remove(proc.stderr)
                    if proc.stdout in ready:
                        chunk = os.read(proc.stdout.fileno(), 65536)
                        if not chunk:
                            break
                        pending += chunk
            raise ValueError("Native q did not complete a checkpoint before the deadline")

        def send(command):
            proc.stdin.write(command.encode() + b"\n")
            proc.stdin.flush()

        try:
            version, build, pid = receive(b"NATIVE ")
            counters = [receive(b"CHECKPOINT ")]
            time.sleep(0.08)
            send('system "l resume.q";' + (".obs.mark[5j];" if instrument else ""))
            counters.append(receive(b"CHECKPOINT "))
            time.sleep(0.08)
            if instrument:
                send('.obs.mark[6j];-1 "ROWS ",.j.j .obs.rows;')
                rows = receive(b"ROWS ")
            else:
                rows = []
            send('-1 "FINAL ",.j.j (.timer.count;.timer.checksum;system "t");exit 0;')
            counters.append(receive(b"FINAL "))
            if proc.wait(timeout=3) != 0 or counters != [[6, 21, 0], [10, 55, 0], [10, 55, 0]]:
                raise ValueError(f"Unexpected final state in {mode}: {counters}")
            return dict(
                runtime=f"q {version} {build}",
                native_pid=pid,
                mode=mode,
                instrumented=instrument,
                checkpoints=counters,
                rows=rows,
            )
        finally:
            if proc.poll() is None:
                proc.kill()


def verify_workload():
    descriptor = json.loads((HERE / "workload.json").read_bytes())
    for name, value in descriptor["sha256"].items():
        if digest(HERE / name) != value:
            raise ValueError(f"Workload descriptor no longer identifies {name}")


def make_trace(observations, revision, run_id):
    sources = [dict(id=f, scope="revision", path=f, sha256=digest(HERE / f)) for f in APP]
    sources.append(
        dict(id="observer", scope="harness", path="observer.q", sha256=digest(HERE / "observer.q"))
    )
    verify_workload()
    events, processes, profiles = [], [], []
    for obs in observations:
        pid = f"{obs['mode']}@{obs['native_pid']}"
        rows = obs["rows"]
        pattern = (
            [(4, 10)] + [(1, 10), (2, 10)] * 6 + [(3, 0), (5, 20)] + [(1, 20), (2, 20)] * 4 + [(3, 0), (6, 0)]
        )
        if [(code, ms) for code, _, ms in rows] != pattern or obs["checkpoints"][-1][0] != 10:
            raise ValueError(
                "Finished process did not record the ten expected complete callbacks and five setting/window markers"
            )
        processes.append(dict(id=pid, label=obs["mode"], last_seq=len(rows), dropped=0, complete=True))
        total, calls = 0, 0
        for seq, (code, offset, ms) in enumerate(rows, 1):
            event = dict(process=pid, seq=seq, source="observer")
            if code == 1:
                entry, start = seq, offset
                event.update(
                    kind="call",
                    topic=".timer.tick",
                    line=7,
                    span=dict(id=entry, phase="enter", clock=CLOCK, offset_ns=offset),
                    implementation=dict(source="application.q", line=4, column=1, name=".timer.tick"),
                    timer=dict(
                        boundary="delivery",
                        requested_ms=ms,
                        registration=dict(source="application.q", line=10, column=7),
                    ),
                )
            elif code == 2:
                event.update(
                    kind="call",
                    topic=".timer.tick",
                    line=9,
                    span=dict(id=entry, phase="return", clock=CLOCK, offset_ns=offset),
                )
                total += offset - start
                calls += 1
            else:
                site = {3: "disable.q", 4: "start.q", 5: "resume.q"}.get(code)
                timer = dict(boundary="setting" if site else "window-end", clock=CLOCK, offset_ns=offset)
                if site:
                    # The guarded resume uses the literal system argument at UTF-8 byte column 26.
                    column = 26 if site == "resume.q" else 1
                    timer.update(requested_ms=ms, declaration=dict(source=site, line=1, column=column))
                elif code != 6:
                    raise ValueError(f"Unknown native observation code {code}")
                event.update(kind="timer", topic="q timer", line=4, timer=timer)
            events.append(event)
        if all(a[1] <= b[1] for a, b in zip(rows, rows[1:])):
            profiles.append(
                dict(
                    process=pid,
                    source="application.q",
                    line=4,
                    function=".timer.tick",
                    method="timed-calls",
                    clock=CLOCK,
                    count=calls,
                    duration_ns=total,
                )
            )
    return dict(
        kind="atlas-trace",
        schema_version=1,
        scenario="Native q light and busy timer callbacks",
        producer="atlas native timer observer v1",
        runtime=observations[0]["runtime"],
        revision=revision,
        workload_sha256=digest(HERE / "workload.json"),
        run_id=run_id,
        sources=sources,
        processes=processes,
        events=events,
        profiles=profiles,
    )


def write(path, data):
    path.write_text(json.dumps(data, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, required=True, help="Fresh directory for the reproducible application checkout."
    )
    parser.add_argument("--q", default="q")
    parser.add_argument(
        "--out", type=Path, help="Fresh output directory. Omit to stage source without running q."
    )
    args = parser.parse_args()
    if args.repo.exists() or args.out and (args.out.exists() or args.repo.resolve() == args.out.resolve()):
        parser.error("Choose fresh distinct repository and output directories")
    verify_workload()
    revision = fixture(args.repo)
    if not args.out:
        print(revision)
        return
    binary = shutil.which(args.q)
    if not binary:
        parser.error("Supply a locally licensed native q executable")
    args.out.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="atlas-timer-delivery-") as tmp:
        root = Path(tmp)
        for f in APP:
            shutil.copyfile(args.repo / f, root / f)
        shutil.copyfile(HERE / "observer.q", root / "observer.q")
        for n, modes in enumerate((("light", "busy"), ("busy", "light")), 1):
            rows = [native(binary, root, mode, instrument) for mode in modes for instrument in (False, True)]
            if len({r["runtime"] for r in rows}) != 1:
                raise ValueError("Runtime changed within a repeat")
            for mode in modes:
                plain, recorded = (r for r in rows if r["mode"] == mode)
                if plain["checkpoints"] != recorded["checkpoints"]:
                    raise ValueError(f"Business state differs with the observer enabled in {mode}")
            trace = make_trace([r for r in rows if r["instrumented"]], revision, str(uuid4()))
            write(
                args.out / f"native-{n}.json", dict(revision=revision, run_id=trace["run_id"], instances=rows)
            )
            write(args.out / f"trace-{n}.json", trace)


if __name__ == "__main__":
    main()
