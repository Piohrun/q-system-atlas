"""Blind manual grading and deterministic paired summaries for an Atlas pilot."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from statistics import median

LEGACY_PROTOCOL = "q-atlas-comprehension-v1"
PROTOCOL = "q-atlas-comprehension-v2"
DECISION_RULES = dict(minimum_enrolled=4, minimum_timing_coverage_percent=75,
                      reduction_in_median_correct_seconds_percent=25, minimum_paired_correct_answer_gain=0,
                      minimum_paired_cited_answer_gain=0, require_balanced_timing_sequences=True,
                      require_all_periods_returned_and_completed=True)


def encode(obj):
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n").encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def file_receipt(path):
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(block)
            digest.update(block)
    return dict(bytes=size, sha256=digest.hexdigest())


def packet_verification(study, plan):
    if "packet_receipts" not in plan:
        return dict(status="legacy plan without archive receipts", planned=len(plan["roster"]), verified=0)
    verified = 0
    for r in plan["roster"]:
        file = study / "packets" / r["participant"] / f"period-{r['period']}.zip"
        if file.is_file():
            if file_receipt(file) != plan["packet_receipts"].get(r["id"]):
                raise ValueError(f"{r['participant']} period {r['period']}: packet differs from its registered bytes.")
            verified += 1
    complete = verified == len(plan["roster"])
    return dict(status="all prepared archives verified" if complete else "packet archives unavailable",
                planned=len(plan["roster"]), verified=verified)


def read_responses(study, directory):
    plan = json.loads((study / "facilitator/plan.json").read_bytes())
    if plan["protocol"] not in (PROTOCOL, LEGACY_PROTOCOL):
        raise ValueError("Unrecognized pilot protocol.")
    if plan["protocol"] == PROTOCOL and (plan.get("decision_rules") != DECISION_RULES or
            digest({k: v for k, v in plan.items() if k != "plan_sha256"}) != plan.get("plan_sha256")):
        raise ValueError("The preregistered plan or decision rules differ from the prepared cohort.")
    if plan["protocol"] == PROTOCOL and hashlib.sha256((study / "facilitator/rubric.json").read_bytes()).hexdigest() != plan.get("rubric_sha256"):
        raise ValueError("The grading rubric differs from the preregistered cohort.")
    roster = {r["id"]: r for r in plan["roster"]}
    found = {}
    if not directory.is_dir():
        raise ValueError("Choose a responses directory.")
    for path in sorted(directory.glob("*.json")):
        doc = json.loads(path.read_bytes())
        if (not isinstance(doc, dict) or doc.get("study") != plan["study"] or
                not isinstance(doc.get("id"), str) or doc["id"] not in roster):
            raise ValueError(f"{path.name}: response belongs to another packet or study.")
        token = doc["id"]
        if token in found:
            raise ValueError(f"{path.name}: duplicate response for one period.")
        duration = doc.get("elapsed_seconds")
        if type(duration) is not int or not 0 < duration <= plan["time_limit_seconds"]:
            raise ValueError(f"{path.name}: enter positive whole elapsed seconds within the time limit.")
        if (doc.get("status") not in ("completed", "time_limit") or
                doc["status"] == "time_limit" and duration != plan["time_limit_seconds"]):
            raise ValueError(f"{path.name}: use completed or time_limit, recording the limit for time_limit.")
        answers = doc.get("answers")
        if not isinstance(answers, dict) or answers.keys() != plan["questions"].keys():
            raise ValueError(f"{path.name}: keep all four answer fields.")
        for item in answers.values():
            if (not isinstance(item, dict) or set(item) not in ({"answer", "evidence"}, {"answer", "evidence", "confidence"})
                    or not all(isinstance(item[k], str) for k in ("answer", "evidence"))):
                raise ValueError(f"{path.name}: each item requires answer and evidence text.")
            if item.get("confidence") not in (None, "low", "medium", "high") or (item.get("confidence") and not item["answer"].strip()):
                raise ValueError(f"{path.name}: use low, medium or high confidence for an answer, or leave it null.")
        found[token] = doc
    return plan, roster, found


def grade_id(study_id, token, answers):
    return digest([study_id, token, answers])[:24]

def masked_answers(answers):
    return {q: {k: a[k] for k in ("answer", "evidence")} for q, a in answers.items()}


def blind(args):
    plan, roster, responses = read_responses(args.study, args.responses or args.study / "returned")
    if not responses:
        raise ValueError("Collect at least one completed or timed-out response before grading.")
    rows = []
    for token, doc in responses.items():
        rows.append({"id": grade_id(plan["study"], token, doc["answers"]), "case": roster[token]["case"],
                     "answers": masked_answers(doc["answers"]), "marks": {
                         q: {"correct": None, "cited": None, "overclaim": None} for q in plan["questions"]}})
    rows.sort(key=lambda r: r["id"])
    # Exclusive creation protects marks already entered by the grader.
    with args.out.open("xb") as stream:
        stream.write(encode({"study": plan["study"], "questions": plan["questions"],
                             "submitted_forms_sha256": digest(responses), "rows": rows}))
    print(f"{len(rows)} masked responses ready. Give the grader the generated file and the facilitator rubric.")


def score(study, directory, grade_path=None):
    plan, roster, responses = read_responses(study, directory)
    if grade_path is None and responses:
        raise ValueError("Provide the completed masked grades for the returned responses.")
    document = json.loads(grade_path.read_bytes()) if grade_path else {"study": plan["study"], "rows": []}
    if not isinstance(document, dict) or document.get("study") != plan["study"] or not isinstance(document.get("rows"), list):
        raise ValueError("Grades belong to another study or have an invalid format.")
    packets = packet_verification(study, plan)
    sealed = document.get("submitted_forms_sha256")
    if responses and (sealed is not None or "packet_receipts" in plan) and sealed != digest(responses):
        raise ValueError("Returned answers, status or elapsed seconds differ from the masked grading file. "
                         "Reconcile the original submissions before grading again.")
    grades = {}
    for g in document["rows"]:
        if not isinstance(g, dict) or not isinstance(g.get("id"), str) or g["id"] in grades:
            raise ValueError("Invalid or repeated grade ID.")
        grades[g["id"]] = g
    by_person = {}
    statuses = {mode: Counter(completed=0, time_limit=0, missing=0) for mode in ("source", "atlas")}
    for token, row in roster.items():
        person = by_person.setdefault(row["participant"], {})
        case, mode = row["case"], row["condition"]
        if token not in responses:
            statuses[mode]["missing"] += 1
            continue
        doc = responses[token]
        answers = doc["answers"]
        gid = grade_id(plan["study"], token, answers)
        g = grades.pop(gid, None)
        if g is None or g.get("answers") != masked_answers(answers) or g.get("case") != case:
            raise ValueError("Response or case differs from the masked grading file. Regenerate grades for the current responses.")
        marks = g.get("marks")
        if not isinstance(marks, dict) or marks.keys() != plan["questions"].keys():
            raise ValueError("All four questions need marks.")
        points = overclaims = correct = cited = rated = high = false_confidence = high_uncited = 0
        for q, mark in marks.items():
            if (not isinstance(mark, dict) or set(mark) != {"correct", "cited", "overclaim"} or
                    any(type(v) is not bool for v in mark.values())):
                raise ValueError(f"Set all three marks for grade {gid} {q} to true or false.")
            if (mark["correct"] or mark["overclaim"]) and not answers[q]["answer"].strip():
                raise ValueError("A blank answer cannot receive a correctness point or contain an overclaim.")
            if mark["cited"] and (not mark["correct"] or not answers[q]["evidence"].strip()):
                raise ValueError("A citation point requires a correct answer and an evidence reference.")
            points += int(mark["correct"]) + int(mark["cited"])
            overclaims += int(mark["overclaim"])
            correct += int(mark["correct"])
            cited += int(mark["cited"])
            confidence = answers[q].get("confidence")
            rated += int(confidence is not None)
            high += int(confidence == "high")
            high_uncited += int(confidence == "high" and not mark["cited"])
            false_confidence += int(confidence == "high" and (not mark["correct"] or mark["overclaim"]))
        person[mode] = {"case": case, "period": row["period"], "status": doc["status"],
                        "points": points, "overclaims": overclaims, "seconds": doc["elapsed_seconds"],
                        "correct": correct, "cited": cited, "confidence_rated": rated, "high_confidence": high,
                        "false_high_confidence": false_confidence, "high_without_citation_credit": high_uncited}
        statuses[mode][doc["status"]] += 1
    if grades:
        raise ValueError("Grading file contains a review absent from the current responses.")
    pairs = [p for p in by_person.values() if len(p) == 2]
    finished = [p for p in pairs if all(r["status"] == "completed" for r in p.values())]
    supported = [p for p in finished if all(r["points"] == 8 and not r["overclaims"] for r in p.values())]

    def delta(rows, field):
        return median([p["atlas"][field] - p["source"][field] for p in rows]) if rows else None

    decision = assessment(plan, by_person, supported)
    if packets["status"] == "packet archives unavailable" and decision["status"] in ("meets local criteria", "below local criteria"):
        decision["status"] = "packet archives unavailable for a local decision"
    return {"protocol": plan["protocol"], "study": plan["study"], "cohort": plan.get("cohort"),
            "materials": plan.get("materials"), "packet_verification": packets, "max_points_per_case": 8,
            "enrolled": len(by_person), "graded_responses": len(responses), "status_by_condition": statuses,
            "paired_scored": len(pairs), "paired_completed": len(finished), "paired_full_credit_without_overclaims": len(supported),
            "median_paired_atlas_minus_source": {"points": delta(pairs, "points"), "overclaims": delta(pairs, "overclaims"),
                                                "completed_seconds": delta(finished, "seconds"),
                                                "full_credit_without_overclaims_seconds": delta(supported, "seconds")},
            "registered_assessment": decision,
            "by_participant": by_person}



def assessment(plan, people, supported):
    modes = ("source", "atlas")
    coverage, counts, by_case = {}, {}, {}
    metrics = ("correct", "cited", "overclaims", "confidence_rated", "high_confidence",
               "false_high_confidence", "high_without_citation_credit")

    capped, correct_times = {}, {}
    for mode in modes:
        rows = [person[mode] for person in people.values() if mode in person]
        qualified = [r for r in rows if r["status"] == "completed" and r["points"] == 8 and not r["overclaims"]]
        counts[mode] = {key: sum(r.get(key, 0) for r in rows) for key in metrics}
        for case in sorted({r["case"] for r in plan["roster"]}):
            assigned = sum(r["condition"] == mode and r["case"] == case for r in plan["roster"])
            case_rows = [r for r in rows if r["case"] == case]
            eligible_times = [p[mode]["seconds"] for p in supported if p[mode]["case"] == case]
            by_case.setdefault(case, {})[mode] = dict(
                assigned=assigned, returned=len(case_rows), missing=assigned-len(case_rows),
                timeouts=sum(r["status"] == "time_limit" for r in case_rows),
                paired_eligible=len(eligible_times), median_paired_eligible_seconds=median(eligible_times) if eligible_times else None,
                **{key:sum(r.get(key, 0) for r in case_rows) for key in metrics})
        coverage[mode] = dict(scheduled=len(people), returned=len(rows), missing=len(people)-len(rows),
                              timeouts=sum(r["status"] == "time_limit" for r in rows),
                              correct_completed=len(qualified), correct_but_other_period_ineligible=len(qualified)-len(supported))
        capped[mode] = median([r["seconds"] for r in qualified] +
                              [plan["time_limit_seconds"]] * (len(people)-len(qualified))) if rows else None
        correct_times[mode] = median(p[mode]["seconds"] for p in supported) if supported else None
    def reduction(values):
        return 100 * (values["source"] - values["atlas"]) / values["source"] if all(values.values()) else None
    by_sequence = []
    enrolled = len(people)
    for case in sorted({r["case"] for r in plan["roster"]}):
        for first_mode in modes:
            seats = {r["participant"] for r in plan["roster"] if r["period"] == 1 and r["case"] == case and r["condition"] == first_mode}
            eligible = sum(1 for p in supported if p[first_mode]["period"] == 1 and p[first_mode]["case"] == case)
            by_sequence.append(dict(first_case=case, first_condition=first_mode, enrolled=len(seats), paired_correct=eligible))
    timing_cells = [cell["paired_correct"] for cell in by_sequence]
    balanced = len(timing_cells) == 4 and min(timing_cells) > 0 and len(set(timing_cells)) == 1
    missing = any(c["missing"] or c["timeouts"] for c in coverage.values())
    enough = enrolled >= DECISION_RULES["minimum_enrolled"] and 100*len(supported) >= DECISION_RULES["minimum_timing_coverage_percent"]*enrolled
    denominator = 100 - DECISION_RULES["reduction_in_median_correct_seconds_percent"]
    improvement = bool(supported) and 100*correct_times["atlas"] <= denominator*correct_times["source"]
    no_loss = (counts["atlas"]["correct"] >= counts["source"]["correct"] + DECISION_RULES["minimum_paired_correct_answer_gain"]
               and counts["atlas"]["cited"] >= counts["source"]["cited"] + DECISION_RULES["minimum_paired_cited_answer_gain"])
    status = "insufficient paired evidence"
    if plan["protocol"] == LEGACY_PROTOCOL:
        status = "no preregistered decision for this legacy cohort"
    elif enough and balanced and not missing and len({r["enrolled"] for r in by_sequence}) == 1:
        status = "meets local criteria" if improvement and no_loss else "below local criteria"
    return dict(status=status, coverage=coverage, by_condition=counts, by_case=by_case, sequence_coverage=by_sequence,
                paired_correct_median_seconds=correct_times, paired_correct_reduction_percent=reduction(correct_times),
                median_within_person_reduction_percent=median(reduction({m:p[m]["seconds"] for m in modes}) for p in supported) if supported else None,
                cap_assigned_median_seconds=capped, cap_assigned_reduction_percent=reduction(capped),
                complete_enrollment_correctness_no_loss=no_loss if not missing else None)

def add_commands(commands):
    masked = commands.add_parser("blind", help="Prepare anonymous answers and an empty marks sheet.")
    scored = commands.add_parser("score", help="Print paired descriptive outcomes as JSON.")
    for sub in (masked, scored):
        sub.add_argument("--study", required=True, type=Path)
        sub.add_argument("--responses", type=Path, help="Defaults to the study's returned directory.")
    masked.add_argument("--out", required=True, type=Path)
    scored.add_argument("--grades", type=Path, help="Required when any responses have been returned.")
    masked.set_defaults(action=blind)
    scored.set_defaults(action=print_score)


def print_score(args):
    report = score(args.study, args.responses or args.study / "returned", args.grades)
    print(encode(report).decode(), end="")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    add_commands(cli.add_subparsers(dest="command", required=True))
    options = cli.parse_args()
    try:
        options.action(options)
    except (ValueError, OSError) as exc:
        cli.exit(1, f"pilot: {exc}\n")
