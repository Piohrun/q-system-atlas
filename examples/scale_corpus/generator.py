"""Generate immutable synthetic q service revisions for Atlas scale checks."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.cli import canonical
from atlas.demo import fixture_git

# Each shard has source, local calls, explicit cross-module calls, table reads
# and writes, dynamic dispatch, IPC and tests. All blobs differ across shards.
# $ represents only the generated namespace prefix in these q source templates.
STAGES = {
    "feed": (
        "$.sym:{[row]row`sym}", "$.px:{[row]row`px}",
        "$.qty:{[row]row`qty}", "$.ingest:{[row]$.normalize[$.sym row;$.px row;$.qty row]}"),
    "normalize": (
        "$.price:{[p]`float$p}", "$.size:{[qty]`long$qty}",
        "$.packet:{[sym;p;qty](sym;p;qty)}", "$.normalize:{[sym;p;qty]$.packet[sym;$.price p;$.size qty]}"),
    "gate": (
        "$.allow:{[p]p>0}", "$.positive:{[qty]qty>0}", "$.ready:{[p;qty]($.allow p)&$.positive qty}",
        "$.accept:{[row]$.ready[$.px row;$.qty row]}"),
    "store": (
        "$.put:{[rows]`$.trades insert rows}", "$.count:{[]count $.trades}",
        "$.record:{[row]if[$.accept row;$.put enlist row]}", "$.latest:{[]last $.trades}"),
    "read": (
        "$.rows:{[s]select from $.trades where sym=s}", "$.sizes:{[s]exec qty from $.trades where sym=s}",
        "$.prices:{[s]exec px from $.trades where sym=s}", "$.book:{[s]$.rows s}"),
    "calc": (
        "$.amount:{[p;qty]p*qty}", "$.gross:{[s]sum $.amount[$.prices s;$.sizes s]}",
        "$.mean:{[s]avg $.prices s}", "$.measure:{[s]($.gross s;$.mean s)}"),
    "route": (
        "$.push:{[h;row](neg h)(`upd;row)}", "$.invoke:{[fn;x](get fn)x}",
        "$.send:{[h;s]$.push[h;$.measure s]}", "$.replay:{[fn;s]$.invoke[fn;$.book s]}"),
    "check": (
        "$.checkQty:{[]$.positive 1}", "$.checkReject:{[]not $.allow -1}",
        "$.checkPx:{[]2f~$.price 2}", "$.checkReady:{[]$.ready[1;1]}"),
}


def stage_source(shard, stage, changed=False):
    namespace = f".s{shard:04d}"
    body = list(STAGES[stage])
    if stage == "store":
        body.insert(0, "$.trades:([]sym:`symbol$();px:`float$();qty:`long$())")
    if stage == "gate" and changed:
        body[0] = "$.allow:{[p]p>=0}"
    return "\n".join(body).replace("$.", namespace+".") + "\n"


def project_guide():
    return dict(schema_version=1, processes={
        "Feed": ["*/feed.q", "*/normalize.q"], "RDB": ["*/store.q", "*/gate.q"],
        "Gateway": ["*/read.q", "*/calc.q", "*/route.q"], "Tests": ["*/check.q"]},
        capabilities={"Validate trades":[".s*.allow", ".s*.ready", ".s*.accept"]},
        catalog={"Validate trades":dict(owner="Synthetic market data", aliases=["eligibility"])},
        tours={"One trade": dict(steps=[
            dict(path="services/desk0000/gate.q", symbol=".s0000.allow", description="Inspect the price predicate."),
            dict(path="services/desk0000/store.q", symbol=".s0000.record", description="Locate its caller before storage.")])})


def generate(dest, shards=128):
    if not 1 <= shards <= 625:
        raise ValueError("Use 1 to 625 shards (8–5,000 tracked q files).")
    if dest.exists():
        raise ValueError("Choose a fresh directory for the synthetic repository.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        repo = Path(tmp)/"repo"
        git = fixture_git(repo)
        (repo/".qatlas.json").write_text(canonical(project_guide()),encoding="utf-8")
        changed = []
        for shard in range(shards):
            group = repo/f"services/desk{shard:04d}"
            group.mkdir(parents=True)
            for stage in STAGES:
                (group/(stage+".q")).write_text(stage_source(shard,stage),encoding="utf-8")
        git("add",".")
        git("commit","-qm","Baseline services")
        base = git("rev-parse","HEAD")
        for shard in range(0,shards,16):
            path = f"services/desk{shard:04d}/gate.q"
            (repo/path).write_text(stage_source(shard,"gate",changed=True),encoding="utf-8")
            changed.append(path)
        git("add","--update")
        git("commit","-qm","Accept zero-priced trades in the selected services")
        head = git("rev-parse","HEAD")
        repo.rename(dest)
    return dict(base=base, head=head, shards=shards, q_files=8*shards, definitions=32*shards,
                changed_q_files=len(changed), changed_paths=changed)


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo",type=Path,required=True)
    parser.add_argument("--shards",type=int,default=128)
    opts=parser.parse_args()
    try:
        print(canonical(generate(opts.repo, opts.shards)), end="")
    except (OSError,ValueError) as exc:
        parser.exit(1,f"scale: {exc}\n")
