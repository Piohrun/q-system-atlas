"""Build a six-process asset, code, peer-contract and dynamic-load review from two synthetic Git revisions."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git


def create(repo):
    commit = fixture_git(repo)
    scripts = {
        "Audit": ".audit.rows:{count x}\n",
        "Book": ".book.mark:{[t] update px:2*px from t}\n",
        "Feed": ".feed.rows:{count x}\n",
        "Mirror": 'system "l ",getenv `MIRROR_RULES\n',
        "Pricing": ".price.fee:{[size] 2*size}\n",
        "Risk": ".risk.total:{sum x}\n",
    }
    paths = {name: name.lower()+".q" for name in scripts}
    rules = {name: dict(files=[], launch_flags=[], runtime_id="synthetic-q-runtime-v1", complete=True) for name in scripts}
    rules["Feed"].update(files=["config/feed.json"], launch_flags=["-s", "2"],
                         contracts={"trade.upd": {"path": "schemas/trade.json", "consumers": ["Risk"]}})
    config = dict(schema_version=1, processes={name: [path] for name, path in paths.items()},
                  load_contexts={name: {"entrypoint": path} for name, path in paths.items()}, release_inputs=rules)
    for sub in ("config", "schemas"):
        (repo / sub).mkdir()
    for head in (False, True):
        if head:
            scripts["Book"] = ".book.mark:{[t] update px:2*px from `trade}\n"
            scripts["Pricing"] = ".price.fee:{[size] 3*size}\n"
            rules["Feed"]["launch_flags"] = ["-s", "4"]
        for name, q_source in scripts.items():
            (repo / paths[name]).write_text(q_source)
        (repo / "config/feed.json").write_text(json.dumps({"batch": 200 if head else 100})+"\n")
        fields = ["sym", "px", "size"] if head else ["sym", "px"]
        (repo / "schemas/trade.json").write_text(json.dumps({"columns":fields})+"\n")
        (repo / ".qatlas.json").write_text(json.dumps(config, indent=2, sort_keys=True)+"\n")
        commit("add", ".")
        commit("commit", "-qm", "Candidate release" if head else "Deployed release")


def build(out, work):
    repo = work / "repo"
    create(repo)
    args = ["--repo", str(repo), "--base", "HEAD~", "--head", "HEAD", "--cache", str(work/"cache.sqlite")]
    model = json.loads(subprocess.check_output([ROOT/"qatlas", "review", *args, "--format", "json"]))
    by_name = {row["process"]: row for row in model["release_impact"]["processes"]}
    instances = []
    for role in ("Audit", "Feed", "Pricing", "Risk"):
        base = by_name[role]["base"]
        if not base["complete"]:
            raise ValueError(f"Unexpected {role} gaps in the synthetic launch inventory: {base['gaps']}")
        instances.append(dict(process=role, instance=role.lower()+"-01", build_revision=model["base"],
                              release_sha256=base["release_sha256"], reload_history_complete=True, reloads=[]))
    # This is a constructed receipt for the demo, not a live or measured instance.
    path = "pricing.q"
    digest = hashlib.sha256((repo / path).read_bytes()).hexdigest()
    instances.append(dict(instances[2], instance="pricing-02", reloads=[dict(path=path, sha256=digest)]))
    receipt = work / "deployment.json"
    receipt.write_text(json.dumps(dict(schema_version=1, kind="atlas-deployment-receipt", captured_at="2026-01-15T09:00:00Z",
                                       instances=instances), indent=2)+"\n")
    subprocess.run([ROOT/"qatlas", "bundle", *args, "--deployment-receipt", receipt, "--out", out], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="qatlas-release-example-") as temp:
        build(args.out.resolve(), Path(temp))
