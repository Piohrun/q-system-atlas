# Offline CI envelope

The project fixed its Linux budget in commit `723e71d`, before timing the next candidate. The workload compares the public TorQ Anycache revision against its parent, with 214 q files at base and 218 at head. We measured isolated candidate `2bf854a27bff948ed6aeb0c38e6a3afc23b7dbe8`. All 179 candidate tests passed with external networking disabled. An earlier assembly missed a Python module; its isolated tests caught the failure before timing.

| Operation | Cold median / limit | Warm median / limit | Highest measured peak RSS |
| --- | --- | --- | ---: |
| Index head | 2.94 / 10 s | 0.11 / 2 s | 51.8 MiB |
| Write review JSON and HTML | 3.10 / 12 s | 0.24 / 3 s | 53.0 MiB |
| Build the default offline bundle | 3.22 / 15 s | 0.35 / 4 s | 77.1 MiB |

Each median uses three independent invocations. Each cold run starts with an empty Atlas parse cache and its paired warm run reuses that cache. The filesystem may have cached Git blobs. Every invocation's Linux peak resident size stayed below the 256 MiB limit. The benchmark verified the selected revisions and identical output hashes across the cold and warm builds. These limits apply to this workload and host class. [Limits](../examples/ci-budget.json) · [Raw observations](ci-budget-observations.json) · [Decision and digests](ci-budget-result.json) · [Previous release measurements](scale-0.4.md)

```sh
export QATLAS_PARSER_DIR=/opt/atlas/parser
unshare --user --map-root-user --net -- python3 examples/bench_review.py \
  --repo /staged/TorQ --base 4be4fc3457bf1a838e976ff2e9892b2babe8c1c3 \
  --head 6097ce59849b786252738fa032e439e17879009f --repeats 3 > measurements.json
python3 examples/check_ci_budget.py measurements.json
```

The second command exits 1 when a measured limit fails or the workload, isolation or repetition checks disagree with the recorded conditions. The raw artifact contains host versions, counters, times, memory and SHA-256 digests of the generated documents.

With the later technical candidate `acdda8c`, 236 offline tests passed. The same six TorQ timing and memory checks passed on fresh cold/warm pairs. Median index times were 3.51 s cold and 0.13 s warm, review times were 3.68 s and 0.32 s, and complete bundle times were 3.87 s and 0.44 s. Peak RSS was 91.1 MiB across these invocations. The figures describe this host and revision. [Raw measurement series](ci-budget-acdda8c-observations.json) · [Decisions against the original thresholds](ci-budget-acdda8c-result.json) · [Two offline rebuilds and upgrade checks for this revision](../examples/distribution/acdda8c.json)
