"""Read two ordinary Atlas bundles and verify their immutable public source anchors."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import subprocess


QUESTIONS = Path(__file__).with_name("questions.json")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args])


def read_case(case, repo, directory):
    review, system = (json.loads((directory / "data" / f"{name}.json").read_bytes())
                      for name in ("review", "system"))
    if [review["base"], review["head"], system["revision"]] != [case["base"], case["head"], case["head"]]:
        raise ValueError(f"{case['name']} bundle revision mismatch")
    if review["analyzer"] != system["analyzer"]:
        raise ValueError("Mixed analyzers in bundle")
    sources = {}
    for side, blobs in case["blobs"].items():
        for path, oid in blobs.items():
            actual = git(repo, "rev-parse", case[side] + ":" + path).decode().strip()
            if actual != oid:
                raise ValueError(f"{side} blob mismatch for {path}")
            sources[side, path] = git(repo, "cat-file", "blob", oid).decode().splitlines()
    return review, system, sources


def site(rows, kind, line, target):
    return any(row["kind"] == kind and row["line"] == line and row["target"] == target for row in rows)


def timer(review, system, src):
    path = "generator.q"
    grouped = [r for r in review["startup_changes"] if r["path"] == path]
    facts = next(r for r in system["scripts"] if r["path"] == path)["startup_facts"]
    changed = next(c for c in review["changes"] if c["path"] == path and c["name"] == "publishTick")
    fn = changed["head"]
    rows = next((r for r in review.get("timer_changes", []) if r["path"] == path), {})
    config = all(any(f["kind"] == "timer-interval" and f.get("milliseconds") == n and f["line"] == 33
                     for f in rows.get(side, [])) for side, n in [("base",250),("head",1)])
    raw_config = all(any(v["line"] == 33 and v["text"] == "\\t " + str(n) for g in grouped for v in g[side])
                     for side, n in [("base",250),("head",1)])
    callback = site(facts, "timer-handler-reference", 32, "publishTick")
    raw_callback = site(facts, "assign-result-binding", 32, ".z.ts") and re.fullmatch(r"\s*\.z\.ts:\s*publishTick;?\s*", src["head", path][31])
    ipc = (site(fn["facts"], "possible-async-ipc", 26, "upd") and site(fn["facts"], "unresolved-peer", 26, "tpHandle")
           and site(facts, "unresolved-handle-resource", 4, "5000") and site(facts, "assign-result-binding", 4, "tpHandle")
           and system["runtime"] is None)
    return {
        "T1": ("indexed" if config else "source-assisted" if raw_config else "missing"),
        "T2": ("indexed" if callback and system["runtime"] is None else "source-assisted" if raw_callback else "missing"),
        "T3": ("indexed" if changed["basis"] == "Layout or comments changed" else "missing"),
        "T4": ("indexed" if ipc else "missing")
    }


def orderbook(review, system, src):
    path = "refactor-claude-2026-05/ob_mosim.q"
    changed = next(c for c in review["changes"] if c["path"] == path and c["name"] == ".sim.marketOrderImpact")
    fn = next(f for f in system["functions"] if f["name"] == ".sim.marketOrderImpact")
    origin = next(f for f in system["functions"] if f["name"] == ".replay.replayMessages")
    edit = changed.get("source_edits", {})
    source_available = (changed["basis"] == "q syntax changed"
                        and "book:.replay.replayMessages[" in src["base", path][53]
                        and "book:1_.replay.replayMessages[" in src["head", path][57]
                        and all(changed[s]["line"] <= n <= changed[s]["end_line"] for s,n in [("base",54),("head",58)]))
    exact_jump = all(any(row.get(side, {}).get("line") == row.get(side, {}).get("end_line") == n
                         for row in edit.get("regions", []))
                     for side,n in [("base",54),("head",58)])
    token = edit.get("executable", {})
    head_site, old_context = token.get("head", {}), token.get("base_context", {})
    token_jump = (token.get("status") == "changed" and token.get("operation") == "insert"
                  and (head_site.get("line"), head_site.get("column"), head_site.get("end_column")) == (58,10,12)
                  and (old_context.get("line"), old_context.get("column"), old_context.get("relation")) == (54,10,"next token")
                  and src["head",path][57].encode()[9:11] == b"1_")
    origin_link = (origin["path"] == "refactor-claude-2026-05/ob_replay.q" and origin["line"] == 72
                   and any(c["line"] == 58 and c["id"] == origin["id"] for c in fn["calls"]))
    caller = next(f for f in system["functions"] if f["name"] == ".sim.runScenario")
    caller_source = (any(c["name"] == caller["name"] and c["line"] == 68 for c in changed["callers"])
                     and caller["path"] == path and caller["line"] <= 70 <= caller["end_line"]
                     and "res[`book;idx]" in caller["source"].splitlines()[70 - caller["line"]])
    mapped_use = any(row["caller"] == caller["name"] and row["path"] == path and row["local"] == "res"
                     and row["assignment"]["line"] == 68 and row["lookup"]["line"] == 70 and row["key"] == "book"
                     and any(m["status"] == "listed" and m["key_site"]["line"] == 59 and m["expression"] == "book"
                             for m in row["matches"])
                     for row in changed["head"].get("return_key_consumers", []))
    return {
        "O1": ("source-assisted-exact" if source_available and (token_jump or exact_jump) else "source-assisted" if source_available else "missing"),
        "O2": ("indexed" if origin_link else "missing"),
        "O3": ("indexed" if mapped_use and caller_source else "source-assisted" if caller_source else "missing"),
        "O4": ("unobserved" if (system["runtime"] is None and review["evidence"] == {"base": None, "head": None}
                               and review["observations"] == [] and review["measurement_changes"] == []) else "missing")
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ["timer", "orderbook"]:
        parser.add_argument("--" + label + "-repo", type=Path, required=True)
        parser.add_argument("--" + label + "-bundle", type=Path, required=True)
    args = parser.parse_args()
    cases = []
    for case, repo, bundle, grade in zip(json.loads(QUESTIONS.read_bytes()), [args.timer_repo, args.orderbook_repo],
                                         [args.timer_bundle, args.orderbook_bundle], [timer, orderbook]):
        review, system, sources = read_case(case, repo, bundle)
        statuses = grade(review, system, sources)
        if list(statuses) != [key for key,_ in case["facts"]]:
            raise ValueError("Frozen question IDs differ from grader")
        cases.append(dict(name=case["name"], owner=case["owner"], base=case["base"], head=case["head"],
                          analyzer=review["analyzer"], source_coverage=review["source_coverage"], answers=statuses))
    print(json.dumps(dict(question_sha256=hashlib.sha256(QUESTIONS.read_bytes()).hexdigest(), cases=cases), indent=2))
    return int(any("missing" in case["answers"].values() for case in cases))


if __name__ == "__main__":
    raise SystemExit(main())
