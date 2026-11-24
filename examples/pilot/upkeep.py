"""Measure time spent repairing a capability and walkthrough after a synthetic q refactor."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.cli import canonical
from atlas.demo import fixture_git
from atlas.index import labels
from atlas.repository import AtlasError, manifest
from atlas.system_demo import publish_directory
from atlas.workspace import snapshots

PROTOCOL = "q-atlas-manifest-upkeep-v1"
CAP = "Trade valuation"
SERVICE = "Valuation service"
TOUR = "Follow a valuation"
BASE_SOURCES = {
    "svc/margin.q": ".desk.margin:{[p;qty]p*qty}\n",
    "gateway/value.q": ".wire.value:{[p;qty].desk.margin[p;qty]}\n",
    "tests/margin.q": ".check.margin:{[].desk.margin[10;2]~20}\n",
    "tools/debug.q": ".risk.debug:{[x]show x}\n",
}
HEAD_SOURCES = {
    "risk/gross.q": "/ Called by the valuation gateway\n.risk.gross:{[p;qty]p*qty}\n",
    "gateway/value.q": ".wire.value:{[p;qty].risk.gross[p;qty]}\n",
    "tests/gross.q": ".check.gross:{[].risk.gross[10;2]~20}\n",
    "tools/debug.q": BASE_SOURCES["tools/debug.q"],
}
BASE_GUIDE = dict(schema_version=1, processes={SERVICE:["svc/*.q", "gateway/*.q"]},
                  capabilities={CAP:[".wire.value", ".desk.margin"]},
                  catalog={CAP:dict(owner="Pricing engineering", description="Value a trade using quantity and price.",
                                    aliases=["trade value"], tests=[".check.margin"])},
                  tours={TOUR:dict(steps=[
                      dict(path="gateway/value.q", symbol=".wire.value", description="The gateway receives price and quantity."),
                      dict(path="svc/margin.q", symbol=".desk.margin", description="The calculation multiplies price by quantity.")])})
CRITERIA = [
    "The service contains exactly the gateway and calculation source files.",
    "The capability contains exactly the gateway and calculation functions.",
    "The catalogue declares the current executable check, and retains its owner, description and aliases.",
    "The two walkthrough steps resolve to the gateway then the calculation, at their current paths.",
    "Both walkthrough steps retain their existing explanations.",
]
TICKET = """Maintain the Trade valuation capability after the source change.
Its service runs the gateway and the calculation. Its capability contains those two functions.
The debug utility and check belong outside that capability and service. Update the declared check.
Keep the existing catalogue owner, description and aliases. Keep the walkthrough's two explanations
and their order, with the first step opening the gateway and the second its current calculation.
Open revisions.json and inspect base/ and head/ before editing the supplied .qatlas.json.
Start the timer when opening the task. Include inspection, editing and checking in elapsed time.
Return session.json and your edited .qatlas.json together. At the time limit return work as it stands.
"""


def hash_bytes(raw):
    return sha256(raw).hexdigest()


def checks(raw, anchors, phase):
    """Evaluate applicable guide semantics using Atlas's manifest and pattern matching rules."""
    engine = ".desk.margin" if phase == "base" else ".risk.gross"
    test = ".check.margin" if phase == "base" else ".check.gross"
    result = dict(manifest_sha256=hash_bytes(raw), total=0, checks=[False]*len(CRITERIA), error=None)
    try:
        guide = manifest(raw)
    except (ValueError, TypeError) as exc:
        result["error"] = str(exc)
        return result
    paths = {s["name"]: s["path"] for s in anchors}
    desired = {".wire.value", engine}
    target = guide["catalog"].get(CAP, {})
    steps = guide["tours"].get(TOUR, {}).get("steps", [])
    member_paths = {s["path"] for s in anchors if SERVICE in labels(s["path"], guide["processes"])}
    member_names = {name for name in paths if CAP in labels(name, guide["capabilities"])}
    anchors_ok = [(s["path"], s["symbol"]) for s in steps] == [(paths[name], name) for name in (".wire.value", engine)]
    old = BASE_GUIDE["catalog"][CAP]
    marks = [member_paths == {paths[name] for name in desired}, member_names == desired,
             test in paths and target.get("tests") == [test] and all(target.get(k) == old[k] for k in ("owner", "description", "aliases")),
             anchors_ok, [s["description"] for s in steps] == [s["description"] for s in BASE_GUIDE["tours"][TOUR]["steps"]]]
    return dict(result, total=sum(marks), checks=marks)


def make_documents(participants, cohort, seconds):
    if not (1 <= participants <= 9999 and 1 <= seconds <= 86400 and cohort.strip()):
        raise ValueError("Supply 1–9999 seats, a cohort identifier and a time limit of 1–86400 seconds.")
    sources = dict(base=BASE_SOURCES, head=HEAD_SOURCES)
    guide = canonical(BASE_GUIDE)
    with TemporaryDirectory() as tmp:
        repo = Path(tmp) / "repo"
        git = fixture_git(repo)
        refs = {}
        for side, files in sources.items():
            if side == "head":
                for removed in set(BASE_SOURCES) - set(files):
                    (repo / removed).unlink()
            for name, code in {**files, ".qatlas.json":guide}.items():
                path = repo / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_text(code, encoding="utf-8")
            git("add", "-A")
            git("commit", "-qm", side)
            refs[side] = git("rev-parse", "HEAD")
        anchors = {}
        for side, snap in zip(sources, snapshots(repo, list(refs.values()))):
            anchors[side] = [dict(name=n, path=p, line=d["line"], blob=snap.blobs[p])
                             for (p,n), d in sorted(snap.definitions.items())]
    raw = {f"source/{phase}/{path}":code for phase, files in sources.items() for path, code in files.items()}
    raw["source/revisions.json"] = canonical(refs)
    roster = [f"P{i:03d}" for i in range(1, participants+1)]
    instructions = TICKET + f"\nTime limit: {seconds} seconds. Source revisions are in the separate source folder.\n"
    plan = dict(ticket_sha256=hash_bytes(instructions.encode()), protocol=PROTOCOL, cohort=cohort, seconds=seconds, seats=roster, revisions=refs, anchors=anchors,
                criteria=CRITERIA, starting_manifest_sha256=hash_bytes(guide.encode()),
                source_sha256={p:hash_bytes(data.encode()) for p,data in raw.items()},
                starting_base=checks(guide.encode(), anchors["base"], "base"),
                starting_head=checks(guide.encode(), anchors["head"], "head"))
    study = hash_bytes(canonical(plan).encode())
    docs = dict(raw)
    docs["facilitator/plan.json"] = canonical(dict(study=study, **plan))
    docs["facilitator/starting.qatlas.json"] = guide
    for seat in roster:
        folder = f"packets/{seat}"
        docs[f"{folder}/START.txt"] = instructions
        docs[f"{folder}/session.json"] = canonical(dict(study=study, seat=seat, revisions=refs, status=None, elapsed_seconds=None))
        docs[f"{folder}/.qatlas.json"] = guide
    return docs


def score(study_dir, returned):
    plan = json.loads((study_dir / "facilitator/plan.json").read_bytes())
    if (not isinstance(plan, dict) or plan.get("protocol") != PROTOCOL or plan.get("criteria") != CRITERIA
            or hash_bytes(canonical({k:v for k,v in plan.items() if k != "study"}).encode()) != plan.get("study")):
        raise ValueError("Study plan differs from the registered upkeep task.")
    for file, digest in plan["source_sha256"].items():
        if hash_bytes((study_dir / file).read_bytes()) != digest:
            raise ValueError("A source exhibit differs from the registered task.")
    before = (study_dir / "facilitator/starting.qatlas.json").read_bytes()
    if hash_bytes(before) != plan["starting_manifest_sha256"]:
        raise ValueError("Starting manifest differs from the registered task.")
    packet_count = 0
    for seat in plan["seats"]:
        packet = study_dir / "packets" / seat
        if (packet / ".qatlas.json").is_file() and (packet / "START.txt").is_file():
            if hash_bytes((packet / ".qatlas.json").read_bytes()) != plan["starting_manifest_sha256"]:
                raise ValueError(f"{seat} packet's starting manifest differs from the registered task.")
            if "ticket_sha256" in plan and hash_bytes((packet / "START.txt").read_bytes()) != plan["ticket_sha256"]:
                raise ValueError(f"{seat} packet's instructions differ from the registered task.")
            packet_count += 1
    results = []
    for folder in sorted(returned.iterdir()):
        if not folder.is_dir() or folder.name not in plan["seats"] or folder.is_symlink():
            raise ValueError("Use one return directory per registered anonymous seat.")
        form = json.loads((folder / "session.json").read_bytes())
        if (not isinstance(form, dict) or form.get("study") != plan["study"] or form.get("seat") != folder.name
                or form.get("revisions") != plan["revisions"]):
            raise ValueError("Session belongs to a different revision, study or seat.")
        t = form.get("elapsed_seconds")
        if (type(t) is not int or not 1 <= t <= plan["seconds"] or form.get("status") not in ("completed","time_limit")
                or form["status"] == "time_limit" and t != plan["seconds"]):
            raise ValueError("Use a valid elapsed time and mark a timeout at the full limit.")
        after = checks((folder / ".qatlas.json").read_bytes(), plan["anchors"]["head"], "head")
        results.append(dict(seat=folder.name, status=form["status"], elapsed_seconds=t, baseline=plan["starting_head"], submitted=after,
                            checks_repaired=[i+1 for i,(a,b) in enumerate(zip(plan["starting_head"]["checks"],after["checks"])) if b and not a],
                            checks_lost=[i+1 for i,(a,b) in enumerate(zip(plan["starting_head"]["checks"],after["checks"])) if a and not b]))
    complete = [r for r in results if r["status"] == "completed"]
    repaired = [r for r in complete if r["submitted"]["total"] == len(CRITERIA)]
    return dict(protocol=PROTOCOL, study=plan["study"], revisions=plan["revisions"], criteria=CRITERIA,
                enrolled=len(plan["seats"]), prepared_packets_present=packet_count,
                missing=len(plan["seats"])-len(results), completed=len(complete),
                timeouts=len(results)-len(complete), completed_full_repairs=len(repaired),
                median_completed_seconds=median(r["elapsed_seconds"] for r in complete) if complete else None,
                median_full_repair_seconds=median(r["elapsed_seconds"] for r in repaired) if repaired else None,
                starting_manifest_on_base=plan["starting_base"], starting_manifest_on_head=plan["starting_head"],
                head_anchors=plan["anchors"]["head"], results=results)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--cohort", required=True)
    p.add_argument("--participants", type=int, default=4)
    p.add_argument("--seconds", type=int, default=600)
    s = sub.add_parser("score")
    s.add_argument("--study", type=Path, required=True)
    s.add_argument("--responses", type=Path, required=True)
    args = cli.parse_args()
    try:
        if args.command == "prepare":
            publish_directory(args.out, make_documents(args.participants, args.cohort, args.seconds))
            print(f"Prepared upkeep exercise in {args.out}.")
        else:
            print(canonical(score(args.study, args.responses)), end="")
    except (ValueError, OSError) as exc:
        cli.exit(1, f"upkeep: {exc}\n")


if __name__ == "__main__":
    main()
