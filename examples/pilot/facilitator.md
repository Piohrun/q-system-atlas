# Facilitate this cohort

Keep this directory with the coordinator. Hand out the ZIPs under `../packets/` individually. Reviewers only need their ZIPs, a text editor and a local browser for the Atlas condition. The assignment table, case names, questions and time limit are in `plan.json`.

Assign seats in order before anyone opens a packet. Give out period 1, start the stopwatch, collect the returned `response-*.json`, then hand out period 2. Use the same time limit and working rules in both periods. Place returned forms in `../returned/`. Missing sessions stay absent. Time-limited forms retain their unfinished answers. Wait until both periods end before sharing the rubric or discussing results.

## Mark answers

From the top of the unpacked study directory, run the following with Python 3.10 or newer. The coordinator can score responses using the files in this directory alone.

```sh
python3 facilitator/grading.py blind --study . --out marks.json
```

Give a grader `marks.json` and `facilitator/rubric.json`. Keep the plan, packet IDs and timings with the coordinator. The grader reads each question, answer and case-specific expectation, then sets each mark to `true` or `false`.

- **correct** awards one point for a substantively correct explanation in the reviewer’s own words.
- **cited** awards a second point when the correct explanation is supported by an identifiable source location or recorded observation. The unknown question needs the source of uncertainty and an observation that would resolve it.
- **overclaim** flags an unsupported claim about execution, behavior or a runtime destination. Count this separately from points. Blank answers receive three false marks.

Preserve all IDs and answers while marking. Where possible, review disagreements before revealing the conditions.

## Summarize the results

```sh
python3 facilitator/grading.py score --study . --grades marks.json > results.json
```

Each case offers eight points. The median calculations first subtract the source outcome from the Atlas outcome for each reviewer. Positive points mean more correct, cited answers. Negative seconds mean less time in the Atlas condition. Inspect the eligible pair counts, completion status, unaudited assumptions, case and order. The more selective timing measure includes only pairs with full credit and zero overclaims in both periods. Unobserved comparison groups produce JSON null.

The v2 plan also preregisters a 25% reduction in median fully correct and cited review time, with no decrease in the cohort's correct answers or correct citations. Inspect `registered_assessment` for enrollment, selection, sequence balance, time-limit sensitivity and self-rated confidence coverage. It reports a local decision only for balanced, sufficiently complete paired data. The grader does not see confidence ratings. The separate upkeep task has its own timer, returned files and score.

Keep the original assigned ZIPs in `packets/` with the scoring copy. Current plans verify these bytes and seal each set of returned forms at the moment you generate masked grades. Reconcile any mismatch against the original submission before regrading. Use the `by_case` breakdown to inspect differences between the two workloads, and report the study ID and case revisions with any local finding. Keep separate cohorts separate. A high-confidence correct answer without citation credit appears in its own count. Record human time only from actual participants who followed the protocol.
