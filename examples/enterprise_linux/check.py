"""Exercise a staged Atlas on the two public changes and a synthetic parser-error control."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
import socket
import subprocess
import sys


REVIEWS = {
    "timer": ("d34eb648cdff598d9e3198b75b5165965ecc78ad", "57d50c983ac625d6e8fbc6251f63cbefb2ae539d"),
    "orderbook": ("11a99eb4575ca1fc52407fcd6110c239edc2f1d1", "fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41"),
    "syntax": ("HEAD~", "HEAD"),
}


def run(*args):
    return subprocess.check_output(args, text=True).strip()


def make_control(repo):
    repo.mkdir()
    run("git", "-C", repo, "init", "-q")
    identity = ["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                "-c", "commit.gpgsign=false", "-C", repo]
    for i, source in enumerate((".feed.f:{[x] x+1}\n", ".feed.f:{[x] x+1\n")):
        (repo / "service.q").write_text(source, encoding="utf-8")
        run(*identity, "add", "service.q")
        date = f"2020-02-0{i+1}T12:00:00Z"
        subprocess.run([*identity, "commit", "-qm", f"syntax control {i}"], check=True,
                       env=dict(os.environ, GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date))


def check(atlas, repos, dest):
    dest.mkdir()
    if repos["syntax"] is None:
        repos["syntax"] = dest / "control-source"
        make_control(repos["syntax"])
    products = {}
    for case, (base, head) in REVIEWS.items():
        out = dest / case
        repo = repos[case]
        run(sys.executable, atlas / "qatlas", "bundle", "--repo", repo, "--base", base, "--head", head, "--out", out)
        review = json.loads((out / "data/review.json").read_bytes())
        if case == "timer":
            row, = review["timer_changes"]
            assert row["path"] == "generator.q"
            assert [[r.get("milliseconds") for r in row[s] if "milliseconds" in r] for s in ("base","head")] == [[250],[1]]
            assert row["head"][0]["candidates"] == [dict(name="publishTick",path="generator.q",line=9)]
        elif case == "orderbook":
            change, = review["changes"]
            assert change["name"] == ".sim.marketOrderImpact"
            token = change["source_edits"]["executable"]
            assert token["operation"] == "insert" and (token["head"]["line"],token["head"]["column"]) == (58,10)
        else:
            assert review["source_coverage"]["head"]["withheld"] == 1
            assert any(d["side"] == "head" and d["path"] == "service.q" and d["line"] >= 1
                       and "Grammar recovery" in d["message"] for d in review["diagnostics"])
        products[case] = {p.relative_to(out).as_posix(): sha256(p.read_bytes()).hexdigest()
                          for p in sorted(out.rglob("*")) if p.is_file()}
    return dict(python=platform.python_version(), git=run("git","--version"), cli=run("tree-sitter","--version"),
                libc=platform.libc_ver(), build_tools_on_path={s:shutil.which(s) is not None for s in ("cc","gcc","rustc","cargo")},
                network_devices=sorted(name for _,name in socket.if_nameindex()), products=products)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("atlas", *REVIEWS, "out"):
        p.add_argument("--"+key, type=Path, required=(key != "syntax"))
    args = p.parse_args()
    print(json.dumps(check(args.atlas,{key:getattr(args,key) for key in REVIEWS},args.out), indent=2, sort_keys=True))
