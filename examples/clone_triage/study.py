"""Prepare and score blinded, source-backed q clone reviews offline."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys


PROTOCOL = "atlas-clone-triage-v1"
READERS = ("R1", "R2")
RULES = dict(minimum_pairs_per_mode=8, minimum_both_actionable_percent=70,
             minimum_both_source_match_percent=90, maximum_median_slower_review_seconds=180,
             time_limit_seconds=600, independent_reviewers=list(READERS))
PROMPT = """Read each pair independently, in the supplied order, using the pinned source if useful.
For source_match, enter yes if the excerpts show a common operation or expression,
no if the similarity is incidental, or unsure if available evidence is insufficient.
For worth_following, enter yes if you would inspect both sites when changing one,
no if you would maintain them independently, or unsure if you need more context.
These are separate decisions. No behavioral equivalence or refactoring is implied.
Record active elapsed_seconds per pair. Stop at 600 seconds and enter unsure for
each question still open. A brief reason is optional.
"""


def canonical(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2, sort_keys=True) + "\n"


def digest(obj):
    return sha256(canonical(obj).encode()).hexdigest()


def evidence(snap, item):
    definition = snap.definitions[item["path"], item["name"]]
    # Earlier whole-function reports expose only line numbers. The definition
    # in the same snapshot supplies their exact columns.
    line, end = item["line"], item["end_line"]
    col = item.get("column", definition["column"])
    end_col = item.get("end_column", definition["end_column"])
    rows = [s.encode() for s in snap.source_lines[item["path"]][line-1:end]]
    rows[-1] = rows[-1][:end_col-1]
    rows[0] = rows[0][col-1:]
    source = b"\n".join(rows).decode()
    if source[:len(item["source"])] != item["source"] or (not item.get("source_truncated") and source != item["source"]):
        raise ValueError("A duplicate excerpt differs from the source in its stated Git revision.")
    ref = dict(name=item["name"], path=item["path"], blob=snap.blobs[item["path"]], line=line, column=col,
               end_line=end, end_column=end_col, source_sha256=sha256(source.encode()).hexdigest())
    return dict(evidence_id=digest([snap.revision, ref]), **ref, excerpt=source[:4096],
                excerpt_truncated=len(source) > 4096)


def make_case(seed, left, right):
    sites = sorted((left, right), key=lambda s: digest([seed, s["evidence_id"]]))
    return dict(id=digest([seed, [s["evidence_id"] for s in sites]])[:24], sites=sites)


def function_pair(left, right):
    return tuple(sorted((s["path"], s["name"]) for s in (left, right)))


def sample(snap, reports, seed, count):
    selected, seen = [], set()
    for mode in ("blocks", "functions"):
        report = reports[mode]
        groups = sorted(report["groups"], key=lambda g: digest([seed, mode, g["fingerprint"]]))
        accepted = 0
        for group in groups:
            members = sorted(group["members"], key=lambda m: digest([seed, m["path"], m["name"], m["line"],
                                                                      m.get("column"), m["end_line"]]))
            # A single group gets a single vote irrespective of member count.
            first = members[0]
            second = next((m for m in members[1:] if m["name"] != first["name"]), members[1])
            key = function_pair(first, second)
            if key in seen:
                continue
            seen.add(key)
            pair = make_case(seed, evidence(snap, first), evidence(snap, second))
            selected.append(dict(**pair, mode=mode, fingerprint=group["fingerprint"]))
            accepted += 1
            if accepted == count:
                break
    # Mix pairs from distinct groups into the same blinded packet. They have no
    # assigned ground truth and are summarized separately from detector yields.
    controls = []
    for i, a in enumerate(selected):
        for b in selected[i+1:]:
            left, right = a["sites"][0], b["sites"][1]
            if left["name"] == right["name"] or left["path"] == right["path"] and left["line"] == right["line"]:
                continue
            key = function_pair(left, right)
            if key not in seen:
                seen.add(key)
                case = make_case(seed, left, right)
                controls.append(dict(**case, mode="context", fingerprint=None))
    controls.sort(key=lambda case: digest([seed, "context", case["id"]]))
    return selected + controls[:4]


def make_documents(snap, repository_id, seed, count):
    from atlas.duplicates import find_duplicate_blocks, find_duplicates
    from atlas.render import safe_text
    if not 1 <= count <= 32 or not repository_id.strip() or not seed.strip():
        raise ValueError("Provide a repository identifier, a seed, and 1 to 32 pairs per mode.")
    reports = dict(functions=find_duplicates(snap), blocks=find_duplicate_blocks(snap))
    artifacts = {mode: digest(report) for mode, report in reports.items()}
    cases = sample(snap, reports, seed, count)
    if not cases:
        raise ValueError("These reports contain no candidate pairs.")
    schedule = []
    for case in cases:
        sites = [{k: v for k, v in site.items() if k not in {"excerpt", "excerpt_truncated"}} for site in case["sites"]]
        schedule.append(dict(id=case["id"], mode=case["mode"], fingerprint=case["fingerprint"], evidence=sites))
    plan = dict(protocol=PROTOCOL, criteria=RULES, repository=repository_id, revision=snap.revision, seed=seed,
                wanted_per_mode=count, artifacts=artifacts, source_diagnostics=len(snap.diagnostics),
                block_search_limits=reports["blocks"]["search_limits"], cases=schedule)
    packets = {}
    for reader in READERS:
        packet = [f"Repository {repository_id}\nRevision {snap.revision}\n\n{PROMPT}"]
        responses = []
        for case in sorted(cases, key=lambda c: digest([seed, reader, c["id"]])):
            packet.append(f'\nPair {case["id"]}')
            for i, e in enumerate(case["sites"], 1):
                where = f'{e["path"]}  {e["line"]}:{e["column"]} to {e["end_line"]}:{e["end_column"]}'
                packet.append(safe_text(f'\nSite {i}  {e["name"]}\n{where}\nEvidence {e["evidence_id"]}\n{e["excerpt"]}'))
                if e["excerpt_truncated"]:
                    packet.append("[Excerpt ends here. Use the pinned range for the full source.]")
            responses.append(dict(case=case["id"], source_match=None, worth_following=None, elapsed_seconds=None, reason=""))
        packets[reader] = ("\n".join(packet) + "\n", responses)
    plan["task_body_sha256"] = {r:sha256(body.encode()).hexdigest() for r,(body, _) in packets.items()}
    study = digest(plan)
    docs = {f"facilitator/{mode}.json": canonical(report) for mode, report in reports.items()}
    docs["facilitator/plan.json"] = canonical(dict(study=study, **plan))
    docs["facilitator/grade.py"] = Path(__file__).read_text(encoding="utf-8")
    for reader, (body, responses) in packets.items():
        docs[f"packets/{reader}/tasks.txt"] = f"Study {study}\n" + body
        docs[f"packets/{reader}/{reader}.json"] = canonical(dict(study=study, reviewer=reader, reviews=responses))
    return docs


def responses(plan, directory):
    if not directory.is_dir():
        raise ValueError("Choose an existing directory containing returned JSON forms.")
    expected = {c["id"] for c in plan["cases"]}
    data = {}
    for path in sorted(directory.glob("*.json")):
        form = json.loads(path.read_bytes())
        if not isinstance(form, dict) or form.get("study") != plan["study"] or form.get("reviewer") not in READERS:
            raise ValueError(f"{path.name} belongs to another study or reviewer.")
        reader = form["reviewer"]
        if reader in data:
            raise ValueError("Two submitted forms identify the same reviewer.")
        rows = form.get("reviews")
        if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("case"), str) for r in rows):
            raise ValueError("Expected review rows containing case IDs.")
        if len(rows) != len(expected) or {r["case"] for r in rows} != expected:
            raise ValueError("Keep exactly one row per assigned case. Leave unanswered rows blank.")
        data[reader] = {}
        for r in rows:
            if set(r) != {"case", "source_match", "worth_following", "elapsed_seconds", "reason"} or not isinstance(r["reason"], str):
                raise ValueError("A review row has unexpected fields or a non-text reason.")
            marks = (r["source_match"], r["worth_following"])
            t = r["elapsed_seconds"]
            if marks == (None, None) and t is None and not r["reason"]:
                continue
            if any(x not in ("yes", "no", "unsure") for x in marks) or type(t) is not int or not 1 <= t <= RULES["time_limit_seconds"]:
                raise ValueError("Each answered pair needs two judgments and 1 to 600 whole elapsed seconds.")
            data[reader][r["case"]] = r
    return data


def score(study_dir, directory):
    plan = json.loads((study_dir / "facilitator/plan.json").read_bytes())
    if (plan.get("protocol") != PROTOCOL or plan.get("criteria") != RULES or
        digest({k:v for k,v in plan.items() if k != "study"}) != plan.get("study")):
        raise ValueError("Unrecognized or modified study plan.")
    for mode in ("functions", "blocks"):
        raw = (study_dir / "facilitator" / f"{mode}.json").read_bytes()
        if sha256(raw).hexdigest() != plan["artifacts"][mode]:
            raise ValueError(f"The {mode} report differs from the preregistered artifact.")
    checked = []
    for reader, expected in plan.get("task_body_sha256", {}).items():
        path = study_dir / "packets" / reader / "tasks.txt"
        if path.is_file():
            header, _, body = path.read_bytes().partition(b"\n")
            if header != f"Study {plan['study']}".encode() or sha256(body).hexdigest() != expected:
                raise ValueError(f"{reader} task text differs from the registered source packet.")
            checked.append(reader)
    incomplete_packet = "task_body_sha256" in plan and set(checked) != set(READERS)
    answers = responses(plan, directory)
    results = {}
    for mode in ("functions", "blocks", "context"):
        ids = [c["id"] for c in plan["cases"] if c["mode"] == mode]
        paired, marks, times = 0, Counter(), []
        for case in ids:
            rows = [answers[r][case] for r in READERS if case in answers.get(r, {})]
            if len(rows) == len(READERS):
                paired += 1
                times.append(max(r["elapsed_seconds"] for r in rows))
                for key in ("source_match", "worth_following"):
                    if all(r[key] == "yes" for r in rows):
                        marks[key] += 1
                    if len({r[key] for r in rows}) > 1:
                        marks[key + "_disagreements"] += 1
        complete = sum(case in values for case in ids for values in answers.values())
        elapsed = median(times) if times else None
        decision = "insufficient reviews"
        if mode == "context":
            decision = "descriptive only"
        elif len(ids) < RULES["minimum_pairs_per_mode"]:
            decision = "insufficient candidate groups"
        enough = paired == len(ids) and paired >= RULES["minimum_pairs_per_mode"]
        if mode != "context" and enough:
            met = (100 * marks["worth_following"] >= RULES["minimum_both_actionable_percent"] * paired
                   and 100 * marks["source_match"] >= RULES["minimum_both_source_match_percent"] * paired
                   and elapsed <= RULES["maximum_median_slower_review_seconds"])
            decision = "meets local follow-up criteria" if met else "below local follow-up criteria"
            if incomplete_packet:
                decision = "task files unavailable for a local decision"
        readers = {}
        for reader in READERS:
            submitted = [answers[reader][case] for case in ids if case in answers.get(reader, {})]
            readers[reader] = dict(submitted=len(submitted), missing=len(ids)-len(submitted),
                                   at_time_limit=sum(r["elapsed_seconds"] == RULES["time_limit_seconds"] for r in submitted))
            for key in ("source_match", "worth_following"):
                readers[reader][key] = {value:sum(r[key] == value for r in submitted) for value in ("yes", "no", "unsure")}
        results[mode] = dict(planned_pairs=len(ids), by_reviewer=readers, submitted_reviews=complete, paired_reviews=paired,
                             both_worth_following=marks["worth_following"], both_source_match=marks["source_match"],
                             source_match_disagreements=marks["source_match_disagreements"],
                             worth_following_disagreements=marks["worth_following_disagreements"],
                             median_slower_review_seconds=elapsed, decision=decision)
    return dict(study=plan["study"], revision=plan["revision"], repository=plan["repository"],
                task_packet_verification=dict(registered="task_body_sha256" in plan, verified=checked), results=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmd = parser.add_subparsers(dest="command", required=True)
    p = cmd.add_parser("prepare")
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--repository-id", required=True)
    p.add_argument("--ref", default="HEAD")
    p.add_argument("--seed", required=True)
    p.add_argument("--per-mode", type=int, default=12)
    p.add_argument("--cache", type=Path)
    p.add_argument("--out", type=Path, required=True)
    s = cmd.add_parser("score")
    s.add_argument("--study", type=Path, required=True)
    s.add_argument("--responses", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
            from atlas.system_demo import publish_directory
            from atlas.workspace import snapshot
            docs = make_documents(snapshot(args.repo, args.ref, args.cache), args.repository_id, args.seed, args.per_mode)
            publish_directory(args.out, docs)
            print(f"Prepared study in {args.out}.")
        else:
            print(canonical(score(args.study, args.responses)), end="")
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")


if __name__ == "__main__":
    main()
