# Cost of reviewing a public q change

The TorQ Anycache change adds 527 lines of q in four files, including a new 349-line setter process. Atlas indexed 218 q files and 1,166 named definitions at the head revision. Its review identified 59 changed definitions. With an administrator-prepared parser, building the full source-only explorer and review took **4.41 seconds with an empty parse cache** and **0.39 seconds with the same cache populated**. Both runs wrote 12,342,357 bytes with identical file digests. [TorQ change](https://github.com/AquaQAnalytics/TorQ/commit/6097ce59849b786252738fa032e439e17879009f)

The smaller kdb+tick control changes a grouped attribute on a subscriber schema. Both revisions contain three q files. Atlas indexed 14 head definitions and reported 1 changed definition. Each corpus records the cost of a particular historical change on one shared machine. A team can substitute its own revisions to measure local review cost. [kdb+tick change](https://github.com/KxSystems/kdb-tick/commit/afc67eda6dfbb2ca89322f702db23ee68c2c7be3)

## Time and memory

Elapsed seconds are the median of three independent process invocations per cell. Each cold/warm pair used its own SQLite file. Compiled mode builds the shipped grammar in a new temporary directory for each invocation. Prepared mode verifies and loads an existing grammar library. The one-time preparation step is outside the measurements.

| Operation | Parser | TorQ cold | TorQ warm | kdb+tick cold | kdb+tick warm |
| --- | --- | ---: | ---: | ---: | ---: |
| Index the head tree | Compiled | 4.18 | 0.47 | 0.51 | 0.46 |
| Index the head tree | Prepared | 3.56 | 0.13 | 0.13 | 0.08 |
| Write standalone review HTML and JSON | Compiled | 4.35 | 0.71 | 0.55 | 0.47 |
| Write standalone review HTML and JSON | Prepared | 3.92 | 0.28 | 0.16 | 0.11 |
| Write the full source-only bundle | Compiled | 4.59 | 0.76 | 0.50 | 0.46 |
| Write the full source-only bundle | Prepared | 4.41 | 0.39 | 0.16 | 0.10 |

Cold prepared TorQ bundles ranged from 4.19 to 4.53 seconds. The highest peak resident size across the prepared commands was 72.2 MiB for TorQ and 28.0 MiB for kdb+tick. Compile-on-demand commands reported 78.4–80.1 MiB across both corpora. Linux `wait4` reports the largest resident size charged to the command or a reaped child, including the C compiler. Measuring combined memory across concurrent processes requires a different instrument. [All 72 timings, RSS readings and output digests](scale-observations.json)

## Disk and coverage

| Output | TorQ bytes | kdb+tick bytes |
| --- | ---: | ---: |
| Standalone review HTML | 1,736,605 | 13,005 |
| Standalone review JSON | 2,205,411 | 11,812 |
| Explorer HTML | 2,702,716 | 48,978 |
| System JSON | 4,202,305 | 21,362 |
| Full source-only bundle (8 files) | 12,342,357 | 100,139 |
| Two-revision parse cache | 2,686,976 | 32,768 |

The TorQ index emitted 42 source diagnostics and withheld 0 files. The review reported 3,894 unresolved head sites. The tick index emitted 1 source diagnostic and withheld 0 files. Its review reported 14 unresolved head sites. Reports came entirely from Git source. Runtime captures, test evidence, team declarations and authored tours are outside this experiment.

## Repeat the experiment

Start from an Atlas checkout and locally staged Git repositories containing these commit pairs and their q blobs. Measurements used Linux x86-64 on an Intel Core Ultra 7 155H with btrfs, Python 3.15.2, Git 2.56.1, Tree-sitter CLI 0.26.11, SQLite 3.53.4 and GCC 16.2.1. The tested Atlas 0.3.0 analysis rules fingerprint was `a7cdc9772441cf881e07f00a03814045c58b3ce6536dd850975a32bbf101213c`. Cold means the Atlas cache started empty. The operating system could reuse filesystem pages. The network namespace contained only the loopback interface.

```sh
mkdir -p "$PWD/bench-tmp"
export TMPDIR="$PWD/bench-tmp"
unset QATLAS_PARSER_DIR
run_bench() {
  unshare --user --map-root-user --net -- python3 examples/bench_review.py "$@"
}
measure_pair() {
  run_bench --repo /staged/TorQ --base 4be4fc3457bf1a838e976ff2e9892b2babe8c1c3 \
    --head 6097ce59849b786252738fa032e439e17879009f > "torq-$1.json"
  run_bench --repo /staged/kdb-tick --base 0ef58b62a4f8a625265185e902f4122dc1ab72ff \
    --head afc67eda6dfbb2ca89322f702db23ee68c2c7be3 > "tick-$1.json"
}
measure_pair compiled
unshare --user --map-root-user --net -- ./qatlas prepare-parser --out "$TMPDIR/admin-parser"
export QATLAS_PARSER_DIR="$TMPDIR/admin-parser"
measure_pair prepared
```

The runner calls the head snapshot API in a fresh Python process for the index case. It uses the public `qatlas review` and `qatlas bundle` commands for the report cases. Timing stops after the subprocess exits. The runner then verifies the selected revisions, checks explorer counts against the index, checks the linked reports exist, compares SHA-256 for every artifact across repetitions, and checks that the standalone and bundled review JSON are identical. The two parser modes also produced identical outputs for both projects. [Benchmark runner](../examples/bench_review.py)
