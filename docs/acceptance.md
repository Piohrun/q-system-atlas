# Atlas acceptance record

Work on the three-day request started at 2026-11-24 15:09:28 UTC. Seventy-two hours of uninterrupted work from that point would reach 2026-11-27 15:09:28 UTC. Calendar age and the dates on previous release artifacts do not measure active work. The proposed human comprehension target, maintenance cost and clone-review usefulness have no participant results.

| Original question | Evidence and current status |
| --- | --- |
| Can reviewers trace a real change to its source, downstream consumers and tests? | The 0.4 public-history checks exercised seven changes. The two public Jenkins/resQ/JUnit checks and the synthetic repricing example establish specific tool behaviors. [Verification](verification.md) |
| What does the analyzer miss? | The frozen blind-to-output assessment used 48 agent-authored questions. On the original tag 42 were correct, four known answers were marked unresolved and two were missed. Any later run on these same questions is a regression check. [Construct-level results](static-acceptance.md) |
| Did the callback deliver, reject or store the message? | Two repeated native runs compared six replies and three subscriber states against probe-free controls. An accepted message with an absent receive marker stays unmatched. [Workload, original observations and reader](../examples/replay_matrix/README.md) |
| Can a reviewer distinguish evidence files from different builds? | Reviews record raw byte length and SHA-256 for results, coverage, scenario state and traces. Per-source digest and revision checks remain separately available. [Evidence checks](test-plan.md) |
| Can the full workflow run offline within a declared CI budget? | All six cold/warm CI checks passed on the isolated candidate. Median complete bundle generation took 3.22 s cold and 0.35 s warm over 218 head files. [Predeclared budget, raw measurements and hashes](ci-budget.md) |
| Does Atlas reduce time to a correct, source-backed explanation? | The matched review protocol exists. No participating engineers, paired outcomes or time-saving estimate have been recorded. [Protocol](../examples/pilot/README.md) |
| How much effort keeps the capability and tour records useful? | The [maintenance exercise](../examples/pilot/upkeep.md) uses the same reviewed manifest before and after a source change, with a five-part rubric. Human maintenance time is unmeasured. |
| Are clone suggestions worth a reviewer's time? | The detector produces source-linked candidates. Participant judgments of usefulness, false positives and review time remain unmeasured. [Candidate rules](duplicates.md) |

Use published evidence for each claim. A fresh schema validation, a test count, or a synthetic replay measures a software property. Time to understanding and the value of the findings require observations of people using Atlas.

The 1,024-file synthetic system contains 4,096 functions and eight changed predicates. Its three cold/warm pairs met the separate predeclared limits; the ten output files were byte-identical across six builds. The synthetic corpus and the TorQ measurements describe different workloads. [Generator and measurements](../examples/scale_corpus/README.md)

The source, native grammar and complete demo archives for the timed candidate were rebuilt twice from clean materializations of Git blobs without network access. All archive and manifest bytes matched. [Rebuild procedure](offline-parser.md#rebuild-a-distribution-from-an-exact-atlas-commit)
