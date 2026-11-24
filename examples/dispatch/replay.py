"""Create the synthetic Git project or repeat instrumented and probe-free native runs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from atlas.cli import canonical
from atlas.demo import fixture_git
from atlas.import_trace import build_capture

SOURCE = "src/app.q"
EXPECTED = [{"phase": "return", "value": value, "result_type": -7} for value in (12, 20, 40)] + [
    {"phase": "error", "value": "type", "result_type": None},
    {"phase": "return", "value": "projection", "result_type": 104}]


def project(repo):
    git = fixture_git(repo)
    path = repo / SOURCE
    path.parent.mkdir()
    path.write_bytes((HERE / "app.q").read_bytes().replace(b"x+10", b"x+9"))
    (repo / ".qatlas.json").write_text('{"schema_version":1,"processes":{"worker":["src/*.q"]}}\n')
    git("add", ".")
    git("commit", "-qm", "Synthetic q dispatch base")
    shutil.copyfile(HERE / "app.q", path)
    git("add", ".")
    git("commit", "-qm", "Synthetic q dispatch candidate")
    return git("rev-parse", "HEAD")


def collect(q, enabled, repo, inputs):
    result = (".dr" if enabled else ".control") + (".work[]" if inputs == "mixed" else ".only[]")
    program = [f"\\l {SOURCE}", f".drresult:{result};",
               '-1 .j.j `runtime`business`combine_calls!("q ",string[.z.K]," ",string .z.k;.drresult;.dyn.calls);']
    if enabled:
        program.extend(["-1 .j.j each .dr.events;", "-1 .j.j `record`last_seq`dropped!(`finish;.dr.seq;0j);"])
    program.append("exit 0")
    driver = HERE / ("harness.q" if enabled else "control.q")
    proc = subprocess.run([q, str(driver), "-q"], input="\n".join(program) + "\n",
                          text=True, capture_output=True, cwd=repo, timeout=10)
    if proc.returncode or proc.stderr:
        raise ValueError(f"Native dispatch fixture failed: {proc.stderr or proc.stdout}")
    lines = [line for line in proc.stdout.splitlines() if line]
    result = json.loads(lines[0])
    return result, lines[1:]


def manifest(revision, runtime, run_id, inputs):
    app = (HERE / "app.q").read_bytes()
    harness = (HERE / "harness.q").read_bytes()
    app_lines, probe_lines = app.splitlines(), harness.splitlines()
    def probe_line(needle):
        return next(i for i, line in enumerate(probe_lines, 1) if needle in line)
    entry = probe_line(b"!(`event;token;")
    end = probe_line(b"!(`event;.dr.seq;")
    caller = dict(source="app", line=1, column=app_lines[0].index(b"operand[x]") + 1,
                  rule="unresolved-apply-or-index", owner=".dyn.route", subject="operand")
    sites = {site: dict(source="harness", line=entry, dispatch_site=caller) for site in ("plus", "times", "binary", "lookup", "unknown")}
    for site, line, name in (("plus", 2, ".dyn.add"), ("times", 3, ".dyn.scale"), ("binary", 5, ".dyn.combine")):
        sites[site]["implementation"] = dict(source="app", line=line, column=1, name=name)
    sites["finish"] = dict(source="harness", line=end)
    scenario = "Two lambdas and a dictionary at one q application" if inputs == "mixed" else "Dictionary lookup only"
    workload = sha256((HERE / "control.q").read_bytes() + b"\0" + inputs.encode()).hexdigest()
    return dict(schema_version=1, revision=revision, run_id=run_id, scenario=scenario, workload_sha256=workload,
                runtime=runtime, producer="Atlas synthetic dispatch harness", sites=sites,
                sources=[dict(id="app", path=SOURCE, scope="revision", sha256=sha256(app).hexdigest()),
                         dict(id="harness", path="examples/dispatch/harness.q", scope="harness", sha256=sha256(harness).hexdigest())],
                streams=[dict(id="worker-1", label="worker", log="worker.jsonl")])


def capture(q, repo, revision, out, run_id, inputs):
    control, empty = collect(q, False, repo, inputs)
    measured, lines = collect(q, True, repo, inputs)
    if control != measured or control["business"] != (EXPECTED if inputs == "mixed" else [EXPECTED[2]]) or control["combine_calls"] != 0 or empty:
        raise ValueError("The native control, instrumented run or expected business outcomes disagree.")
    out.mkdir()
    (out / "business.json").write_text(canonical(dict(control=control, instrumented=measured)))
    (out / "worker.jsonl").write_text("\n".join(lines) + "\n")
    spec = out / "manifest.json"
    spec.write_text(canonical(manifest(revision, measured["runtime"], run_id, inputs)))
    trace = build_capture(spec, repo, revision)
    (out / "trace.json").write_text(canonical(trace))
    return trace


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="New directory for the synthetic Git project.")
    parser.add_argument("--native-q", help="Installed q executable for a fresh capture.")
    parser.add_argument("--out", type=Path, help="New output directory for the native recordings.")
    parser.add_argument("--run-id", help="Unique identifier for this capture.")
    parser.add_argument("--inputs", choices=("mixed", "index-only"), default="mixed")
    args = parser.parse_args()
    if bool(args.native_q) != bool(args.out) or not (args.repo or args.out):
        parser.error("Choose --repo or supply both --native-q and --out.")
    with TemporaryDirectory() as tmp:
        repo = (args.repo or Path(tmp) / "app").resolve()
        revision = project(repo)
        if args.native_q:
            run_id = args.run_id or ("native-dispatch-example" if args.inputs == "mixed" else "native-index-only")
            capture(args.native_q, repo, revision, args.out, run_id, args.inputs)
        print(revision)
