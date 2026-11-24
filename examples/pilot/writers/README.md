# Changed writer, test and subscriber study

This two-case crossover implements the original human-pilot tasks. Engineers identify the writer that changed, choose the test that exercised it and explain whether the evidence identifies a subscriber. The comparison is Git and resQ versus the same Git and resQ materials plus the offline Atlas review. The scored unit is a finished four-answer review, including its citations. Individual question completion times are unmeasured. [Project acceptance record](../../../docs/acceptance.md) · [Registered decision and timing definition](../README.md#preregistered-comprehension-decision)

## Prepare a cohort

```sh
python3 examples/pilot/pilot.py prepare --writers --cohort writer-round1 --participants 8 --seconds 900 --out ./writer-study
python3 examples/pilot/check_writer_packets.py --study ./writer-study
```

Give each reviewer only the assigned ZIP for their current period. Each case includes the before/after q code, an ordinary Git bundle, a capability entry, an authored walkthrough, a diff and native resQ exhibits. The source condition can inspect every underlying exhibit. The Atlas condition adds generated local pages. The four counterbalanced sequences distribute each case, condition and order equally within each block of four seats. Use the coordinator instructions to collect the two responses and grade masked answers. [Facilitator instructions](../facilitator.md)

The packet checker opens all ZIPs, compares raw exhibits byte-for-byte across conditions, validates both Git trees from the included history, checks that the native exhibits match their recorded files, and rejects prefilled responses or facilitator rubric text. A preparation with four seats verified eight blank packets. Packet parity and automated grading checks measure the tools. No engineer has participated in this study.

## Coordinator evidence

The pricing case uses the repricer and row-count assertion from the Atlas native repricing fixture. The stock case exercises an insert into a named movements table. Each case contains two passing tests. Only one test has a recorded function hit on the changed writer. The unchanged publisher takes its IPC handle from the caller. Both runs measured the table and the writer's return. Identifying an actual recipient would require a delivery capture with explicit process identities.

The expected values, rubric and prompts were committed before the native runs. On three fresh native runs of each revision, public resQ 2.3.0 and q 4.1 (2026.05.01) produced the same table values, test verdicts and per-test function attribution. Run IDs and timings identify individual executions. The table below summarizes the business observations used in the packets. [Registered workloads](protocol.json) · [Pricing observations](recorded/pricing/head/state.json) · [Stock observations](recorded/stock/head/state.json)

| Case | Both returns | Stored values at base | Stored values at head |
| --- | ---: | --- | --- |
| Pricing | 2 rows | 10, 20 | 20, 40 |
| Stock receipt | 3 rows | 3, 8, 12 | 3, 8, 7 |

Each portable test exhibit preserves the original run ID, clean Git revision, native runtime version, test IDs, source files, verdicts, assertion counts and warnings. The coverage exhibit preserves the original per-test measurement contexts. The portable files omit host and working-directory metadata and unrelated runner details. The receipt records the native output byte lengths and SHA-256 digests alongside the hashes of the portable files. Native q and resQ are needed only to repeat collection. Use a separate, already staged copy of the [pinned public resQ release](https://github.com/Piohrun/resq/tree/a3a84159bff04d218b53fcec11b932de42072728).

```sh
python3 examples/pilot/writer_materials.py --public-resq /staged/public-resq --keep-originals --out ./fresh-writer-captures
```

The capture runner builds disposable application repositories and executes each suite at a clean detached revision. With `--keep-originals`, each `originals/<case>/<side>/` folder contains the untouched native files for comparison with the receipt. The prepared study and its copied scoring script work offline. Keep results for this writer cohort, the synthetic query cohort and public Gateway/Reporter cohorts separate. They use different workloads, sources and questions. Cross-cohort inference would need a separately designed study.
