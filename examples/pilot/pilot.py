#!/usr/bin/env python3
"""Prepare, grade and summarize a local two-condition comprehension exercise."""
import argparse
import hashlib
import json
import shutil
import os
import re
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from fixtures import CASES, HERE, materials, verify_native
from grading import DECISION_RULES, PROTOCOL, add_commands as add_grading_commands, digest, encode, file_receipt
from local_materials import load_local

QUESTIONS = {
    "behavior": "What changed in the q rule, and what output did the supplied replay observe before and after?",
    "consumer": "Which other function can consume the change? Trace its source-level connection and explain what can differ.",
    "test": "What did the check assert in each revision, and why can it pass while the observed result changes?",
    "unknown": "Which destination or handler remains unresolved? Explain why and name an observation that would settle it.",
}
SEQUENCES = (
    ((0, "source"), (1, "atlas")),
    ((0, "atlas"), (1, "source")),
    ((1, "source"), (0, "atlas")),
    ((1, "atlas"), (0, "source")),
)

def zip_packet(path, files):
    with ZipFile(path, "w") as archive:
        for name, data in sorted(files.items()):
            item = ZipInfo(name, (2000, 1, 1, 0, 0, 0))
            item.external_attr = 0o100644 << 16
            item.compress_type = ZIP_DEFLATED
            archive.writestr(item, data)


def assignment(seat, case_names):
    pid = f"P{seat:03d}"
    return [{"participant": pid, "period": n, "case": case_names[case], "condition": mode}
            for n, (case, mode) in enumerate(SEQUENCES[(seat - 1) % 4], 1)]


def instructions(row, seconds, response_file, prompts):
    atlas = ("Open atlas/index.html in a local browser. You may also inspect all the raw materials."
             if row["condition"] == "atlas" else "Use the raw materials and your usual local Git and text tools.")
    questions = "\n".join(f"{i}. {q}" for i, q in enumerate(prompts.values(), 1))
    return f"""# Review {row['period']}

Open this packet when the facilitator starts the session. Start your timer as you open the materials. You have {seconds} seconds. {atlas} Use the tools assigned for this review and work independently.

Read `MATERIALS.md` for this case's source and evidence locations. The selected Git commits are in `revisions.json`.

{questions}

Write your answers in `{response_file}`. Cite each underlying file and line, or the exact side and key of a recorded observation. A supported statement of uncertainty is a valid answer. For each answer, optionally record confidence as `low`, `medium` or `high` before receiving feedback. Leave unanswered items blank at the time limit.

Record your active elapsed seconds, including writing and citing answers. Set status to `completed` or `time_limit`. At the limit record {seconds} seconds. Return only that JSON file to the facilitator. Use the assigned anonymous ID and omit identifying details.
"""


def prepare(args):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,40}", args.cohort):
        raise ValueError("Use a short anonymous cohort code containing letters, digits, underscores or hyphens.")
    if not 1 <= args.participants <= 9999 or args.seconds < 1:
        raise ValueError("Choose 1 to 9999 anonymous seats and a positive time limit.")
    out = args.out.resolve()
    if out.exists():
        raise ValueError("Use a fresh study directory so existing responses are preserved.")
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        root = Path(tmp)
        study = root / "study"
        packets = study / "packets"
        packets.mkdir(parents=True)
        private = study / "facilitator"
        private.mkdir()
        (study / "returned").mkdir()
        if args.materials:
            kind = "local materials"
            assets, rubrics, questions = load_local(args.materials.resolve(), out, QUESTIONS)
        elif args.writers:
            from writer_materials import PLAN, materials as writer_materials
            kind = "synthetic changed writers"
            rubrics = json.loads((HERE / "writers/rubric.json").read_bytes())
            questions = PLAN["questions"]
            assets = {}
            for case in PLAN["cases"]:
                work = root / case
                work.mkdir()
                assets[case] = writer_materials(case, work)
        else:
            kind = "synthetic read changes"
            rubrics = json.loads((HERE / "rubric.json").read_bytes())
            questions = QUESTIONS
            assets = {}
            for case in CASES:
                work = root / case
                work.mkdir()
                assets[case] = materials(case, work)
        # Conditions, captures, rendered tools and prompts identify comparable packets.
        # Rerunning the same protocol against a newer Atlas build yields a separate study.
        content = {case: {name: hashlib.sha256(data).hexdigest() for name, data in sorted({**raw, **atlas}.items())}
                   for case, (raw, atlas) in assets.items()}
        cohort_materials = dict(kind=kind,
                                cases={name:json.loads(raw["revisions.json"]) for name,(raw, _) in assets.items()})
        arm_instructions = [instructions(dict(period=period, condition=condition), args.seconds,
                                         "response-ASSIGNED-ID.json", questions)
                            for period in (1,2) for condition in ("source","atlas")]
        study_id = digest([PROTOCOL, "archive-and-submission-receipts-v1", arm_instructions, cohort_materials, args.cohort, args.participants, args.seconds, SEQUENCES, list(assets),
                           questions, content, rubrics, DECISION_RULES])
        roster, receipts = [], {}
        for seat in range(1, args.participants + 1):
            for row in assignment(seat, list(assets)):
                token = digest([study_id, row])[:16]
                row["id"] = token
                roster.append(row)
                raw, atlas = assets[row["case"]]
                form = {"study": study_id, "id": token, "status": None, "elapsed_seconds": None,
                        "answers": {q: {"answer": "", "evidence": "", "confidence": None} for q in questions}}
                response_name = f"response-{token}.json"
                files = {**raw, response_name: encode(form), "START.md": instructions(row, args.seconds, response_name, questions).encode()}
                if row["condition"] == "atlas":
                    files.update(atlas)
                seat_dir = packets / row["participant"]
                seat_dir.mkdir(exist_ok=True)
                packet = seat_dir / f"period-{row['period']}.zip"
                zip_packet(packet, files)
                receipts[token] = file_receipt(packet)
        plan = {"protocol": PROTOCOL, "study": study_id, "cohort": args.cohort, "time_limit_seconds": args.seconds,
                "roster": roster, "materials": cohort_materials, "packet_receipts": receipts, "questions": questions, "decision_rules": DECISION_RULES, "rubric_sha256": digest(rubrics)}
        plan["plan_sha256"] = digest(plan)
        (private / "plan.json").write_bytes(encode(plan))
        (private / "rubric.json").write_bytes(encode(rubrics))
        shutil.copyfile(HERE / "grading.py", private / "grading.py")
        shutil.copyfile(HERE / "facilitator.md", private / "START.md")
        os.rename(study, out)
    print(f"{args.participants} anonymous seats ready in {out / 'packets'}. Give each reviewer one period at a time.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="Create counterbalanced offline reviewer packets.")
    inputs = prep.add_mutually_exclusive_group()
    inputs.add_argument("--materials", type=Path, help="Optional local two-case materials manifest.")
    inputs.add_argument("--writers", action="store_true", help="Use the changed writer, test and subscriber workload.")
    prep.add_argument("--out", required=True, type=Path)
    prep.add_argument("--participants", type=int, default=4)
    prep.add_argument("--cohort", default="pilot-1", help="Anonymous code to distinguish independent cohorts.")
    prep.add_argument("--seconds", type=int, default=900, help="Shared time limit per review, default 900.")
    add_grading_commands(commands)
    native = commands.add_parser("verify-native", help="Repeat the optional native checks against the captured q outputs.")
    native.add_argument("--q", default="q")
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            prepare(args)
        elif args.command == "verify-native":
            verify_native(args.q)
        else:
            args.action(args)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"pilot: {exc}\n")


if __name__ == "__main__":
    main()
