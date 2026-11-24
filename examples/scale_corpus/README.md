# Qualify Atlas on a 1,024-file synthetic repository

The fixture models 128 copies of a q service with distinct namespaces, file paths and Git blobs. Each service has eight modules and 32 named functions. The head contains 1,024 q files totaling 188,552 bytes. Individual files are 158–244 bytes. This increases both file count and function count over the public TorQ benchmark, while keeping the bodies intentionally short. The modules cover feed decoding, normalization, validation, writes, reads, calculation, IPC and tests. A manifest assigns four process types and a capability. A two-step tour links the price predicate to the path that records an accepted row.

Eight service-specific predicates change from positive price to nonnegative price. The ordinary review should report exactly eight changed files and functions. Source search has a sparse case with one matching line and a common case with 128 matches and ten displayed rows. The generator also supports 1–625 shards for exploratory workloads. Only the frozen 128-shard fixture has a preregistered CI budget.

## Run the qualification

Stage Python, Git, the supported Tree-sitter executable and a prepared parser. Use a fresh synthetic repository and output directory. Point `--atlas` at a clean Git checkout of the version to test. All measured commands run serially.

```sh
python3 examples/scale_corpus/generator.py --repo /tmp/atlas-scale-source
unshare --user --map-root-user --net -- env QATLAS_PARSER_DIR=/staged/parser \
  python3 examples/scale_corpus/measure.py --atlas /staged/atlas --repo /tmp/atlas-scale-source --out ./measurements
```

Each repetition measures the head index, standalone Git review and full offline report bundle in fresh CLI processes. For each task the first process starts with an empty SQLite parse cache. The next uses that same task's populated cache. Operating-system filesystem pages may already be warm. The runner checks all output file hashes across cache modes and repetitions. It checks that bundled review JSON matches standalone review JSON, validates all linked reports, and compares the explorer's inventory to the index. The exact-text search reads committed Git objects directly. Its three repeated CLI runs do not use a parse cache. Each run returns the expected hits and omissions with identical bytes.

The default gate uses the median of three repetitions, measured wall-clock time and Linux `wait4` peak resident size per child invocation. It requires Linux, a prepared parser, no non-loopback interfaces and exactly the pinned revisions. A report contains time, memory, cache sizes, output byte lengths and hashes, analyzer fingerprint and tested Atlas commit. The runner retains both the raw data and the pass/fail assessment, including a failed resource check. Its exit status is 1 when a gate fails. [Predeclared budget](budget.json)

| Workload | Empty parse cache | Populated parse cache |
| --- | ---: | ---: |
| Index the head tree | 30 s | 8 s |
| Render a review | 60 s | 15 s |
| Build the whole local HTML/JSON bundle | 75 s | 25 s |

The source search budget is a 2-second median per query. Every measured process has a 512 MiB peak RSS ceiling. These limits are engineering choices for this fixture, not portable latency guarantees. The fixture stresses many distinct small modules and repeated cross-module relationships. Its behavior will differ from very large individual q files, heavily generated q or application-specific runtime captures.

## Recorded result on the 0.5 development candidate

The benchmark ran in a network namespace with zero non-loopback interfaces on Linux x86-64, Intel Core Ultra 7 155H, Python 3.15.2, Git 2.56.1 and Tree-sitter 0.26.11. The tested Atlas commit was `2bf854a27bff948ed6aeb0c38e6a3afc23b7dbe8`. Budgets, corpus revision IDs and verification rules were committed in `a3523d0` before this run. Timings used a shared workstation with the Atlas performance jobs run serially.

| Workload | Median cold | Median warm | Highest reported peak RSS |
| --- | ---: | ---: | ---: |
| Index | 4.4054 s | 0.1589 s | 61.5 MiB |
| Review | 4.6248 s | 0.3105 s | 61.5 MiB |
| Bundle | 4.7929 s | 0.4471 s | 86.0 MiB |

Exact search took a median of 0.0871 seconds for a unique definition and 0.0950 seconds for the 128-line IPC query. Both returned the expected counts and stable output bytes. All settings stayed within the registered time and memory budgets. Peak RSS comes from Linux process accounting and can include memory inherited from the benchmark launcher. [Measured samples, output bytes and hashes](observed/measurements.json) · [Budget assessment](observed/assessment.json)

All 1,024 files were available. Atlas indexed 4,096 functions, reported eight changes and retained 1,536 unresolved source sites. There were zero parser diagnostics. The complete bundle contained 10 files totaling 13,664,529 bytes. Its largest outputs were the system JSON (5,422,594 bytes) and the Explorer HTML (3,252,969 bytes). Every output hash agreed across three cold/warm pairs.

On this workload the main elapsed cost was building the initial parse cache. Starting with the populated 4,890,624-byte head index cache cut median indexing time from 4.4054 to 0.1589 seconds. Adding review data and HTML to the warm path raised the median to 0.4471 seconds for the full bundle. Exact source search and report generation met the thresholds with the existing implementation. These timings cover CLI artifact production. Browser interaction latency and the behavior of large individual files require separate measurements.
