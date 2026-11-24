"""Build both reference bundles with a clean Atlas Git archive and verify source answers in the input revisions."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from time import perf_counter

HERE = Path(__file__).resolve().parent


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True)


def build(atlas, ref, repos, out):
    protocol = json.loads((HERE / "protocol.json").read_text())
    origin = git(atlas, "rev-parse", "--verify", ref + "^{commit}").strip()
    out.mkdir()
    source = out / "code"
    source.mkdir()
    with subprocess.Popen(["git", "-C", atlas, "archive", origin], stdout=subprocess.PIPE) as archive:
        subprocess.run(["tar", "-x", "-C", source], stdin=archive.stdout, check=True)
        if archive.wait():
            raise ValueError("Could not stage the selected Atlas Git tree")
    env = dict(os.environ)
    env.pop("QATLAS_PARSER_DIR", None)
    stats = {}
    for name, path in repos.items():
        case = protocol["corpora"][name]
        original = git(path, "show", case["head"] + ":" + case["path"]).splitlines()
        if original[case["line"] - 1] != case["line_text"] or original[case["hit_line"] - 1] != case["hit_text"]:
            raise ValueError("Source answer differs from registered evidence at " + case["path"])
        cmd = [source / "qatlas", "bundle", "--repo", path, "--base", case["base"], "--head", case["head"], "--out", out / name]
        start = perf_counter()
        with subprocess.Popen(cmd, stdout=subprocess.DEVNULL, env=env) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
            if proc.returncode:
                raise subprocess.CalledProcessError(proc.returncode, cmd)
        stats[name] = dict(cold_bundle_seconds=round(perf_counter() - start, 4), bundle_process_peak_rss_kib=usage.ru_maxrss)
    (out / "build.json").write_text(json.dumps(dict(atlas_revision=origin, corpora=stats), indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", type=Path, default=HERE.parents[1])
    parser.add_argument("--atlas-revision", required=True)
    parser.add_argument("--torq", type=Path, required=True)
    parser.add_argument("--synthetic", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.atlas, args.atlas_revision, {"torq": args.torq.resolve(), "synthetic": args.synthetic.resolve()}, args.out.resolve())
