"""Instrument one shared sender and receiver in a synthetic two-process pipe harness."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from atlas.cli import canonical, write_file
from atlas.demo import fixture_git
from atlas.import_trace import build_capture
from atlas.runtime import validate_trace
from atlas.runtime_view import render_runtime_document


SENDER = r'''
.frame:`topic`peer`id!(`trade;"receiver";"trade-1");
.transport:{[payload] -1 payload;17};
.rejected:{[payload] '"closed"};
.deliver:{[sender]
 code:sender "12";
 if[17<>code;exit 4]};
'''
RECEIVER = r'''
.frame:`topic`peer`id!(`trade;"sender";"trade-1");
.dispatch:{[payload] 2*.j.k payload};
.consume:{[router]
 result:router read0 0;
 -1 string result};
'''


def run(stage, repo, revision, q, enabled):
    for role, body in (("sender", SENDER), ("receiver", RECEIVER)):
        prelude = '\\l probe.q\n\\l boundary.q\n.atlasbuf.init[64];\n' if enabled else ""
        if role == "sender":
            command = '.deliver[.atlasboundary.send[.transport;.frame;]];' if enabled else ".deliver .transport;"
            if enabled:
                command += '\nif[not "closed"~@[.atlasboundary.send[.rejected;.frame;];"12";{x}];exit 6];'
        else:
            command = '.consume[.atlasboundary.receive[.dispatch;.frame;]];' if enabled else ".consume .dispatch;"
        trailer = f'\n`:{role}.jsonl 0:.atlasbuf.finish[];' if enabled else ""
        (stage / f"{role}.q").write_text(prelude + body + command + trailer + "\nexit 0\n")
    send = subprocess.run([q, "sender.q", "-q"], cwd=stage, input=b"", capture_output=True, check=True, timeout=20)
    recv = subprocess.run([q, "receiver.q", "-q"], cwd=stage, input=send.stdout, capture_output=True, check=True, timeout=20)
    if send.stderr or recv.stderr or recv.stdout.strip() != b"24":
        raise RuntimeError(f"Synthetic boundary replay failed: {send.stderr!r} {recv.stderr!r} {recv.stdout!r}")
    if not enabled:
        return None
    sources = []
    for name in ("probe", "boundary", "sender", "receiver"):
        file = stage / f"{name}.q"
        sources.append(dict(id=name, path=f"harness/{name}.q", scope="harness",
                            sha256=hashlib.sha256(file.read_bytes()).hexdigest()))
    sites = {}
    for symbol in ("transportSent", "transportReceived"):
        line, = [i for i, line in enumerate((stage / "boundary.q").read_text().splitlines(), 1) if "`" + symbol + ";" in line]
        sites[symbol] = dict(source="boundary", line=line)
    streams = [dict(id=role, label=role.title(), log=f"{role}.jsonl") for role in ("sender", "receiver")]
    manifest = dict(schema_version=1, revision=revision, run_id="boundary-pipe", producer="Atlas boundary fixture",
                    scenario="Deliver one price to the shared dispatcher", runtime="native q",
                    sources=sources, sites=sites, streams=streams)
    spec = stage / "manifest.json"
    spec.write_text(canonical(manifest))
    trace = build_capture(spec, repo, revision)
    view = validate_trace(trace, revision, repo=repo)
    if len(view["events"]) != 2 or len(view["deliveries"]) != 1:
        raise RuntimeError("The rejected send or successful delivery was misattributed.")
    return view


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--q", default="q")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="qatlas-boundary-") as tmp:
        stage = Path(tmp)
        repo = stage / "repo"
        git = fixture_git(repo)
        (repo / "app.q").write_text("app:{x}\n")
        git("add", "app.q")
        git("commit", "-qm", "Synthetic harness revision")
        revision = git("rev-parse", "HEAD")
        shutil.copyfile(HERE / "boundary.q", stage / "boundary.q")
        shutil.copyfile(HERE.parent / "instrumentation/probe.q", stage / "probe.q")
        run(stage, repo, revision, args.q, False)
        view = run(stage, repo, revision, args.q, True)
        write_file(args.out, render_runtime_document(view))


if __name__ == "__main__":
    main()
