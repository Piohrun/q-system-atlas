# Cost of a source-backed change review in Atlas 0.4

The TorQ Anycache change introduces 59 definitions across four new q files. A reviewer can now open the complete Git source for either side, search across the selected revision, and see the test-evidence status of every changed binding. On a 218-file head tree the full offline bundle took a median **4.58 seconds with an empty parse cache** and **0.53 seconds with a populated cache**. The bundle occupied 13,593,118 bytes across nine files. [Upstream change](https://github.com/DataIntellectTech/TorQ/commit/6097ce59849b786252738fa032e439e17879009f)

## Repeated CLI measurements

Each cell shows the median elapsed seconds from three independent CLI invocations. Each cold/warm pair gets its own SQLite file. Both releases used a prepared grammar, the same public commit pair and the same shared Linux host. Filesystem pages could already be cached. The two release measurements were taken at different times. [Previous benchmark](scale.md) · [Raw 0.4 measurements and output hashes](scale-0.4-observations.json)

| Workload | 0.3 cold | 0.3 warm | 0.4 cold | 0.4 warm |
| --- | ---: | ---: | ---: | ---: |
| Index head | 3.56 s | 0.13 s | 3.44 s | 0.12 s |
| Build standalone review HTML and JSON | 3.92 s | 0.28 s | 4.26 s | 0.39 s |
| Build the complete source-only bundle | 4.41 s | 0.39 s | 4.58 s | 0.53 s |

The cold bundle time ranged from 4.46 to 5.57 seconds. The highest Linux `wait4` peak resident size among the six 0.4 bundle invocations was 76.2 MiB. A complete bundle grew by 1,250,761 bytes, about 10.1%. The new two-revision source browser accounts for 863,696 bytes. The bundled review HTML, including its new source links and test plan, grew from 1,736,678 to 2,081,655 bytes. The bundled review JSON grew from 2,205,411 to 2,246,902 bytes.

## What the larger bundle contains

- Atlas found 214 q files at the baseline and 218 at the head, 1,166 indexed head definitions and 42 head source diagnostics. Every tracked q file in this corpus was available to the parser. It executed no TorQ code.
- The source browser lists 218 paths across both revisions. Its 217 distinct source blobs were reconstructed from the page's line records and final-newline flags. Every reconstructed payload matched its original Git blob ID.
- In a network-isolated Firefox session, a whole-project search for `setter.savecachedowntodisk` found one line at the head and zero at the baseline. Clicking the head result opened the definition at `code/processes/setter.q:6`. [Setter source](https://github.com/DataIntellectTech/TorQ/blob/6097ce59849b786252738fa032e439e17879009f/code/processes/setter.q#L6)
- The review includes a test-plan entry for each of the 59 new definitions. Each entry identifies the baseline definition as absent and reports that no head test run was supplied. No test executions or coverage were inferred from public source.
- All nine bundle files had identical hashes on cold and warm runs and across all repetitions. The standalone and bundled review JSON also matched byte for byte. The standalone HTML embeds its own excerpts and the bundled HTML links to the neighboring source page.
- This workload measures the default source-only bundle. Generating an optional multi-commit history or attaching captured test runs, profiles or IPC events adds work. [Measured history example](history.md) · [Test evidence](test-plan.md)

## Reproduce on a local clone

Use Linux, Python, Git, a matching staged Tree-sitter CLI and a prepared parser directory. The recorded host used x86-64, Python 3.15.2, Git 2.56.1, SQLite 3.53.4 and Tree-sitter CLI 0.26.11. The timed invocations ran in a network namespace without external interfaces. The frozen source snapshot had analysis rules fingerprint `efa75511da68b8845ac739231ff1d5c97c13bb13143463210d8ad66056f8ee7a`. The separate history checker also passed all seven public-source checks with this snapshot.

```sh
export QATLAS_PARSER_DIR=/opt/atlas/parser
unshare --user --map-root-user --net -- python3 examples/bench_review.py \
  --repo /staged/TorQ --base 4be4fc3457bf1a838e976ff2e9892b2babe8c1c3 \
  --head 6097ce59849b786252738fa032e439e17879009f --repeats 3 > measured.json
```

The elapsed times cover generating the output files. The runner verifies the hash and count assertions after stopping the timer. A separately generated bundle using the measured snapshot supplied the blob, test-plan and Firefox checks. [Benchmark runner](../examples/bench_review.py) · [Prepared parser setup](offline-parser.md)
