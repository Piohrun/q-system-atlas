"""Score mutation target identities independently of sampled q invocation outcomes."""
import argparse
from collections import Counter, defaultdict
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
from atlas.demo import fixture_git
from atlas.workspace import snapshot
from examples.write_matrix import boundaries
from examples.write_matrix.native_cases import cases

FROZEN = {
    "queries.q": "6e64d6e9151ed27ced301e7d898a6d935d3287cafa13a73bf04402b264b17492",
    "source-labels.json": "ba896ceed38c58c010deae05c1f4f92d44aebcfeb8744a9f69f6337cb0f70030",
}


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def lineage_target(operations):
    if len(operations) != 1:
        return "missing or ambiguous site", None
    op, = operations
    dest = op["destination"]
    effect = op["effect"]
    if effect == "named-write" and dest["kind"] == "named-table":
        if dest.get("resolution") == "invocation-namespace":
            return "invocation namespace", None
        return "qualified named target", dest["name"]
    labels = {"binding-dependent": "runtime binding", "unresolved-named-write": "runtime binding",
              "table-value": "table value", "version-dependent-write": "version-dependent target",
              "invalid-write-specification": "invalid write specification"}
    return labels.get(effect, effect), None


def source(labelled):
    with TemporaryDirectory() as tmp:
        repo = Path(tmp) / "fixture"
        git = fixture_git(repo)
        shutil.copyfile(HERE / "queries.q", repo / "queries.q")
        git("add", "queries.q")
        git("commit", "-qm", "Frozen q mutation sites")
        snap = snapshot(repo, "HEAD")
    if set(labelled) != {name for _, name in snap.definitions}:
        raise ValueError("Parsed function set differs from the frozen mutation cases.")
    rows = []
    for name, (expected, target) in sorted(labelled.items()):
        definition = snap.definitions["queries.q", name]
        facts = {f["target"] for f in definition["facts"]
                 if f["kind"] == "write-table-by-name" and f.get("resolution") != "invocation-namespace"}
        observed, lineage = lineage_target(definition["lineage"])
        named = facts | ({lineage} if lineage else set())
        expected_targets = {target} if target else set()
        rows.append(dict(function=name, line=definition["line"], expected=expected, observed=observed,
                         expected_target=target, fact_targets=sorted(facts), lineage_target=lineage,
                         positive_targets=sorted(named), false_named=sorted(named - expected_targets),
                         correct=expected == observed and facts == expected_targets and lineage == target))
    return dict(revision=snap.revision, analyzer=snap.analyzer, source_sha256=snap.hashes["queries.q"], sites=rows)


PREPARE = '''.wm.target:([]v:1 2 3);
.wm.other:([]v:10 2 30);
rootbook:([]v:1 2 3);
.wm.alias:.wm.target;
.wm.events:([]sym:`A`A;time:1 3);
.wm.quotes:([]sym:`A`A;time:0 2;v:7 8);
.wm.pack:{[r] `status`qtype`value!(`ok;type r;r)};
.wm.err:{[e] `status`qtype`value!(`error;0Ni;e)};
'''
STATE = '`target`other`alias`rootbook`events`quotes!(.wm.target;.wm.other;.wm.alias;rootbook;.wm.events;.wm.quotes)'


def native(binary, trials):
    runs = []
    for trial in trials:
        # Only the fixed synthetic expressions in native_cases.py reach q.
        body = "\n".join([PREPARE, trial["prepare"], f".wm.before:{STATE};",
                          ".wm.ret:@[{[] .wm.pack " + trial["expression"] + "};::;.wm.err];",
                          f".wm.after:{STATE};",
                          '-1 .j.j `runtime`before`after`returned!("q ",string[.z.K]," ",string .z.k;.wm.before;.wm.after;.wm.ret);',
                          "exit 0", ""])
        proc = subprocess.run([binary, "queries.q", "-q"], cwd=HERE, input=body,
                              text=True, capture_output=True, timeout=8)
        if proc.returncode or proc.stderr or len(proc.stdout.splitlines()) != 1:
            raise ValueError(f'{trial["function"]} / {trial["trial"]}: q failed: {proc.stderr or proc.stdout}')
        runs.append(dict(function=trial["function"], trial=trial["trial"], **json.loads(proc.stdout)))
    return runs


def check_native(trials, runs):
    expected = {(t["function"], t["trial"]): t for t in trials}
    if len(runs) != len(expected) or {(r["function"], r["trial"]) for r in runs} != set(expected):
        raise ValueError("Native result identities differ from the frozen scenario set.")
    for run in runs:
        trial = expected[run["function"], run["trial"]]
        for key in ("before", "after", "returned"):
            if trial[key] != run[key]:
                raise ValueError(f'{trial["function"]} / {trial["trial"]}: {key} {run[key]!r} '
                                 f'differs from independent expectation {trial[key]!r}')


def score(static, trials, runs):
    families = {t["function"]: t["family"] for t in trials}
    totals = defaultdict(Counter)
    for row in static["sites"]:
        count = totals[families[row["function"]]]
        count["source_sites"] += 1
        count["correct"] += row["correct"]
        count["positive_target_sites"] += bool(row["positive_targets"])
        count["false_named_target_sites"] += bool(row["false_named"])
        count["uncertain_target_sites"] += row["observed"] in {"runtime binding", "invocation namespace", "version-dependent target"}
    for run in runs:
        count = totals[families[run["function"]]]
        count["native_trials"] += 1
        count["state_changed"] += run["before"] != run["after"]
        count["q_errors"] += run["returned"]["status"] == "error"
    return {family: dict(c) for family, c in sorted(totals.items())}


def check(*, q=None):
    for file, digest in FROZEN.items():
        if sha256((HERE / file).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Source or labels differ from the frozen mutation corpus: {file}")
    labelled = json.loads((HERE / "source-labels.json").read_text())["sites"]
    trials = cases()
    recorded = HERE / "recorded"
    raw = native(q, trials) if q else json.loads((recorded / "native.json").read_text())
    check_native(trials, raw)
    out = source(labelled)
    out.update(labels_sha256=FROZEN["source-labels.json"], runtime=sorted({r["runtime"] for r in raw}),
               by_construct=score(out, trials, raw), native_trials=len(raw))
    controls = boundaries.capture(q) if q else json.loads((recorded / "functional-boundaries.json").read_text())
    out["supplementary_functional_controls"] = boundaries.summarize(controls)
    boundaries.compare_source(controls)
    return out, raw, controls


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native-q", help="Collect fresh synthetic outcomes with an installed, licensed q.")
    parser.add_argument("--out", type=Path, help="Fresh directory for source-and-native results.")
    args = parser.parse_args()
    out, native_rows, controls = check(q=args.native_q)
    if args.out:
        args.out.mkdir()
        (args.out / "source.json").write_text(canonical(out))
        (args.out / "native.json").write_text(canonical(native_rows))
        (args.out / "functional-boundaries.json").write_text(canonical(controls))
    counts = Counter()
    for family in out["by_construct"].values():
        counts.update(family)
    print(canonical(dict(frozen_sites=dict(counts), supplementary_controls=out["supplementary_functional_controls"])))
    raise SystemExit(0 if counts["correct"] == counts["source_sites"] and not counts["false_named_target_sites"] else 1)
