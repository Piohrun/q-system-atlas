#!/usr/bin/env python3
"""Check seven real changes using the installed Atlas review CLI and local Git objects."""
import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


ATLAS = Path(__file__).resolve().parents[2] / "qatlas"
WDB = "code/processes/wdb.q"
START = "code/wdb/origstartup.q"
MERGE = "code/common/merge.q"
CHAIN = "code/processes/chainedtp.q"
HOOK = "code/common/dbwriteutils.q"
TICK = "tick/u.q"
CALLS = {"application-candidate", "call-candidate", "iterator-application-candidate"}
UPSTREAM = {"tick": "https://github.com/KxSystems/kdb-tick", "torq": "https://github.com/DataIntellectTech/TorQ"}


class Answers:
    def __init__(self, report):
        self.report = report
        self.changes = {(c["path"], c["name"]): c for c in report["changes"]}

    def change(self, path, name):
        return self.changes.get((path, name), {})

    def status(self, path, name, expected):
        return self.change(path, name).get("status") == expected

    def callers(self, path, name, caller_path, caller_name, line):
        return any((r["path"], r["name"], r["line"]) == (caller_path, caller_name, line)
                   for r in self.change(path, name).get("callers", []))

    def fact(self, path, name, side, line, kinds, target):
        definition = self.change(path, name).get(side) or {}
        return any(f["kind"] in kinds and (f["line"], f["target"]) == (line, target)
                   for f in definition.get("facts", []))

    def query(self, side, line, dataset, dest=None):
        definition = self.change(MERGE, ".merge.getpartchunks").get(side) or {}
        return any(op["line"] == line and any(i["name"] == dataset for i in op["inputs"])
                   and (dest is None or op["destination"]["name"] == dest)
                   for op in definition.get("lineage", []))


@dataclass(frozen=True)
class Question:
    key: str
    path: str
    line: int
    claim: str
    matches: bool
    side: str = "head"


def tick_schema(a):
    change = a.change(TICK, ".u.add")
    return [
        Question("edited", TICK, 14, "The subscriber schema edit is in .u.add.", a.status(TICK, ".u.add", "modified")),
        Question("caller", TICK, 16, ".u.sub can call .u.add at line 16.",
                 a.callers(TICK, ".u.add", TICK, ".u.sub", 16)),
        Question("unchanged", TICK, 16, "The comment-induced line shift leaves .u.sub unchanged.",
                 bool(change) and not a.change(TICK, ".u.sub")),
        Question("attribute", TICK, 14, "The new value-level amendment sets grouped on sym.",
                 any((f.get("attribute"), f.get("field"), f.get("scope")) == ("g", "sym", "value")
                     for f in change.get("added", []))),
        Question("no-write", TICK, 14, "That amendment adds no write to a named table or named column.",
                 bool(change) and not any(f["kind"] in {"write-table-by-name", "write-column-by-name"}
                                          for f in change["added"])),
    ]


def filtered_count(a):
    name = ".merge.getpartchunks"
    return [
        Question("edited", MERGE, 45, "The chunk calculation changed in .merge.getpartchunks.",
                 a.status(MERGE, name, "modified")),
        Question("old-count", MERGE, 51, "The old count referred directly to .merge.partsizes.",
                 a.query("base", 51, ".merge.partsizes"), "base"),
        Question("new-count", MERGE, 51, "The head counts the local input t.", a.query("head", 51, "t")),
        Question("filtered-input", MERGE, 47, "An earlier query builds t from .merge.partsizes.",
                 a.query("head", 47, ".merge.partsizes", "t")),
        Question("no-direct-read", MERGE, 51, "The new count has no direct .merge.partsizes input.",
                 a.query("head", 51, "t") and not a.query("head", 51, ".merge.partsizes")),
    ]


def chained_subscriptions(a):
    return [
        Question("service", CHAIN, 10, "The chained tickerplant adds root-level subdetails.",
                 a.status(CHAIN, "subdetails", "added")),
        Question("tablelist", CHAIN, 7, "The chained tickerplant also adds root-level tablelist.",
                 a.status(CHAIN, "tablelist", "added")),
        Question("client", "code/common/subscriptions.q", 102, ".sub.subscribe changes the client dispatch.",
                 a.status("code/common/subscriptions.q", ".sub.subscribe", "modified")),
        Question("caller", CHAIN, 11, "The new subdetails calls .ctp.sub at line 11.",
                 a.callers(CHAIN, ".ctp.sub", CHAIN, "subdetails", 11)),
        Question("each-left", CHAIN, 168, "The revised .ctp.sub still applies .u.sub at line 168.",
                 a.fact(CHAIN, ".ctp.sub", "head", 168, CALLS, ".u.sub")),
    ]


def replay_limit(a):
    name = ".wdb.replaymaxrowcheck"
    return [
        Question("helper", WDB, 558, "The patch introduces the replay row-limit checker.",
                 a.status(WDB, name, "added")),
        Question("threshold", "code/wdb/writedown.q", 14, "It adds the standalone replay threshold function.",
                 a.status("code/wdb/writedown.q", ".wdb.replaymaxrows", "added")),
        Question("projected", WDB, 551, "The body assigned as the replayupd projection changed.",
                 a.status(WDB, ".wdb.replayupd", "modified")),
        Question("projected-caller", WDB, 555, "The projected replayupd applies the checker at line 555.",
                 a.callers(WDB, name, WDB, ".wdb.replayupd", 555)),
        Question("iterator-caller", START, 23, "Startup's inline each lambda calls the checker at line 23.",
                 a.callers(WDB, name, START, ".wdb.startup", 23)),
        Question("field", START, 21, "Startup reads the table column of .sub.SUBSCRIPTIONS.",
                 a.fact(START, ".wdb.startup", "head", 21, {"read-column-name"}, ".sub.SUBSCRIPTIONS.table")),
        Question("dynamic", WDB, 559, "The table obtained through value t stays unresolved.",
                 a.fact(WDB, name, "head", 559, {"unresolved-value"}, "t")),
        Question("no-false-call", WDB, 559, "The conditional using q's if adds no .wdb.if application.",
                 a.status(WDB, name, "added") and not a.fact(WDB, name, "head", 559, CALLS, ".wdb.if")),
    ]


def rebound_hook(a):
    c = a.change(HOOK, ".save.postreplay")
    return [
        Question("no-removal", HOOK, 82, "The head still assigns the hook name; a definitive removal is unsupported.",
                 bool(c) and c["status"] != "removed"),
        Question("lookup", HOOK, 82, "Atlas locates the runtime-dependent head assignment at this line.",
                 c.get("status") == "uncertain" and any(r["line"] == 82
                 for r in c.get("runtime_bindings", {}).get("head", []))),
    ]


def replay_sort(a):
    path = "code/processes/tickerlogreplay.q"
    callee = ".replay.applysortandattr"
    before = ".replay.finishreplay"
    after = ".replay.initandrun"
    old = a.change(path, before)
    return [
        Question("old-call", path, 173, "finishreplay called the sorter before the change.",
                 a.fact(path, before, "base", 173, CALLS, callee), "base"),
        Question("no-old-call", path, 168, "The old finishreplay call site disappears in the head.",
                 bool(old.get("head")) and not any(f["kind"] in CALLS and f["target"] == callee
                                                  for f in old["head"]["facts"])),
        Question("new-call", path, 416, "The sort invocation moves into initandrun.",
                 a.fact(path, after, "head", 416, CALLS, callee)),
        Question("reset", path, 414, "initandrun explicitly rebinds the global path list before replay.",
                 a.fact(path, after, "head", 414, {"replace-binding-by-name"}, ".replay.pathlist")),
        Question("iterator", path, 415, "initandrun applies replaylog across the supplied logs.",
                 a.fact(path, after, "head", 415, CALLS, ".replay.replaylog")),
        Question("unchanged-sorter", path, 144, "The patch moves callers without editing applysortandattr itself.",
                 bool(old) and not a.change(path, callee)),
    ]


def discovery_wait(a):
    path = "code/processes/gateway.q"
    at = 535
    report = a.report
    changed = any(r["path"] == path and r["status"] == "modified" for r in report["changed_files"])
    site = any(r["path"] == path and r["line"] == at and r["side"] == "head"
               and ".servers.DISCOVERYREGISTER" in r["source"] for r in report["source_sites"])
    return [
        Question("top-level", path, at, "Review locates the changed top-level gateway statement.",
                 any(r["path"] == path and r["line"] == at and r["side"] == "head"
                     and "top-level" in r["message"].lower() for r in report["diagnostics"])),
        Question("no-function", path, at, "The startup edit introduces no changed named gateway function.",
                 changed and all(p != path for p, _ in a.changes)),
        Question("guard", path, at, "The changed source excerpt exposes DISCOVERYREGISTER as a wait condition.",
                 site),
    ]


CASES = [
    ("tick", "subscription-schema", "0ef58b62a4f8a625265185e902f4122dc1ab72ff",
     "afc67eda6dfbb2ca89322f702db23ee68c2c7be3", tick_schema),
    ("torq", "filtered-count", "89bf00dd202e0400ddc65647519adb8a6aeaa4ad",
     "13d8819b40afb120736b1866841539af83b0f23d", filtered_count),
    ("torq", "chained-subscription", "b3a76c08a09ec81f3727ab99e7f696a90d817cc1",
     "96359e65f50a062d097801025e8d3bea83f035a3", chained_subscriptions),
    ("torq", "replay-limit", "18e4f073f7ec35bd0a1ac51aab06b5f516438baa",
     "7e9f4bcda2986709e6fc68c768d01931d462e602", replay_limit),
    ("torq", "guarded-hook", "d6e83d8a55eb3c8aaa997e792bf92fdbf1a780c4",
     "7e77714a62fb49dc42b11500a96bcfa535ce9a19", rebound_hook),
    ("torq", "replay-sort", "d844917fa9f13ba7963b0646cd7e16cdf15bbe1f",
     "1ee63fab0cdaf0cc983cc82dc43ed8f9d3d7fc65", replay_sort),
    ("torq", "discovery-wait", "c7ab3674234bc34247f74a4211652ca81e66b8a2",
     "c52c9673d1a2e0777af9b6d1c8c01e9c3c9fbb9a", discovery_wait),
]


def evaluate(project, case, base, head, questions, report):
    if (report["base"], report["head"]) != (base, head):
        raise ValueError(f"Evidence revision mismatch in {case}")
    results = []
    for q in questions(Answers(report)):
        rev = base if q.side == "base" else head
        anchor = f"{UPSTREAM[project]}/blob/{rev}/{q.path}#L{q.line}"
        results.append(dict(key=q.key, claim=q.claim, matched=q.matches, source=anchor))
    return dict(case=case, project=project, base=base, head=head, questions=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tick", type=Path, required=True, help="Local kdb-tick repository with pinned history")
    parser.add_argument("--torq", type=Path, required=True, help="Local TorQ repository with pinned history")
    parser.add_argument("--atlas", type=Path, default=ATLAS, help="Optional second Atlas CLI to compare versions")
    parser.add_argument("--json", action="store_true", help="Emit every answer and source permalink")
    args = parser.parse_args()
    cases = []
    with TemporaryDirectory(prefix="atlas-public-reviews-") as tmp:
        analyzer = None
        for project, case, base, head, questions in CASES:
            cmd = [args.atlas.resolve(), "review", "--repo", getattr(args, project), "--base", base,
                   "--head", head, "--cache", Path(tmp) / "cache.sqlite", "--format", "json"]
            try:
                run = subprocess.run(cmd, stdout=subprocess.PIPE)
            except OSError as exc:
                parser.exit(2, f"Could not start the Atlas CLI: {exc}\n")
            if run.returncode:
                parser.exit(2, f"Could not analyze {case}. Check locally available commits, blobs and prerequisites.\n")
            report = json.loads(run.stdout)
            if not isinstance(report.get("analyzer"), dict):
                parser.exit(2, "This checker requires an Atlas review with analyzer provenance (0.2.0+).\n")
            if analyzer is not None and analyzer != report["analyzer"]:
                parser.exit(2, "The analyzer changed between review cases. Repeat with one build.\n")
            analyzer = report["analyzer"]
            cases.append(evaluate(project, case, base, head, questions, report))
    answers = [q for c in cases for q in c["questions"]]
    matched = sum(q["matched"] for q in answers)
    if args.json:
        print(json.dumps(dict(schema_version=1, analyzer=analyzer, matched=matched, total=len(answers), cases=cases), indent=2))
    else:
        for c in cases:
            print(f'{c["case"]}  {sum(q["matched"] for q in c["questions"])}/{len(c["questions"])}')
            for q in c["questions"]:
                if not q["matched"]:
                    print(f'  Missed: {q["claim"]}  {q["source"]}')
        print(f"{matched}/{len(answers)} source claims matched.")
    return 0 if matched == len(answers) else 1


if __name__ == "__main__":
    raise SystemExit(main())
