# Measure manifest and walkthrough upkeep

An engineer maintaining the valuation service needs to repair its guide after a calculation moves from one q namespace and file to another. The gateway now calls the renamed calculation. The check's name and path change, and an unrelated debug function shares the new namespace. The base and head snapshots contain these four q files. The starting guide is correct at the base and stale at the head. The task measures the human cost of restoring it while preserving the parts that still apply.

## Prepare and run

```sh
python3 examples/pilot/upkeep.py prepare --cohort upkeep-01 --participants 4 --seconds 600 --out ./upkeep
mkdir ./upkeep-returns
```

Prepare after finalizing enrollment. The tool constructs two reproducible local Git commits, analyzes them with the ordinary Atlas parser, and records their commit and blob IDs, symbol locations, source hashes and the starting guide hash in the facilitator plan. For each seat give the reviewer their `packets/Pnnn/` folder and a copy of `source/`. Keep `facilitator/` with the organizer. Use a consistent editor and tool policy. Run this exercise separately from the comprehension sessions to avoid mixing maintenance time and reading time.

The reviewer starts a timer when opening the ticket, compares the two revisions, edits the real `.qatlas.json` file and checks the result. Include inspection, editing and validation time. They enter elapsed whole seconds in `session.json` and mark `completed` or `time_limit`. At the limit submit the current file and the full time allowance. An absent seat stays absent. Collect the two files under each participant directory, for example `upkeep-returns/P001/.qatlas.json` and `upkeep-returns/P001/session.json`.

```sh
python3 examples/pilot/upkeep.py score --study ./upkeep --responses ./upkeep-returns
```

## Fixed rubric

Each returned guide is paired with its original **on the same head revision**. The scorer uses Atlas's manifest validation and pattern-matching rules. It evaluates five requirements.

1. The intended service owns exactly the gateway and the calculation source files.
2. The capability includes exactly the gateway and the calculation functions. A wildcard that also includes the debug utility fails this check.
3. The catalogue links the current executable check and preserves the stated owner, description and aliases.
4. The two tour steps resolve to the gateway and the calculation at their current paths, in that order.
5. The tour retains the two existing explanations in order.

The result names the registered revisions, cites head source anchors, retains both manifest hashes and lists which checks were repaired or lost. An invalid guide earns zero and retains the validation error. Equivalent patterns that select the same fixture members receive equal credit. The exercise measures metadata maintenance on the known snapshot. It does not establish how those patterns will behave on future source.

With the shipped fixture, the unedited guide satisfies all five criteria on base commit `6163903776f6d7e9c0fcc0bb84cc41d63b104fad` and one on head commit `2ab5b9bf49c69aa9979212ed47754cb712cfe59a`. This baseline comes from deterministic checks. Human timing remains empty until a participant returns a session. The score gives the median active time for completed submissions and separately for complete five-check repairs, together with the denominators, timeouts and absences. Compare these observations to the team's maintenance workload before interpreting possible comprehension benefits.

Keep the original `packets/` alongside the registered source exhibits. Scoring checks each available seat’s starting manifest and, for newly prepared cohorts, the original instructions. The output records how many complete prepared packets were available to verify. A mismatch requires returning to the original materials. Missing or timed-out sessions stay visible, and only complete five-check repairs enter the full-repair time median. This is an absolute upkeep measurement for a specific edit. The paired 25% comprehension target applies to the separate review study.
