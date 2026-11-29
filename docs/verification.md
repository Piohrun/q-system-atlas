# What Atlas has been checked against

Atlas 0.4 matched 34 of 34 source claims across seven historical kdb+tick and TorQ changes. The archived 0.2 CLI matched 25. Five changes guided the fixes. Two further changes supplied nine held-out checks. A green check means that the report surfaced the specified evidence at the selected revision. This sample does not establish accuracy across all q programs. [Cases, expected answers and source citations](public-reviews.md)

Synthetic replays exercise observable effects such as the price stored after an update. Public corpus audits measure parser coverage and explicit gaps. A separate reviewer exercise measures time and comprehension. [Pilot protocol and materials](../examples/pilot/README.md)

Agent-labelled, pre-frozen source questions extend the historical review benchmark. The first public/synthetic batch found six gaps in 48 questions on the 0.4.0 tag. A second, independent public batch recorded the first-run results separately. [Static source acceptance](static-acceptance.md)

## Checks added in the development version

- **Function index against q's parser.** Native q 4.1 grouped and parsed the committed text of TorQ, the TorQ Finance Starter Pack, KX kdb, kdb-tick and resQ 2.4.1 without evaluating it. Across 2,843 functions and 4,129 references to indexed functions, the index disagreed with q on 389 names or references at commit `ddcca74` and on 2 now. Both remaining sites apply a named function through a trap, which the same syntax uses to amend data. [Method, results and limits](../examples/native_index/README.md)
- **Malformed inputs.** A structural fuzzer damaged each field of real resQ 2.4.1 reports, coverage and mutation reports, Atlas state captures and traces, about 12,600 variants in all. Each run ended with a review or a one-line error. A token-level mutation of 414 real q files produced 16,560 sources and 1,500 two-revision repositories. The analyzer withheld what the grammar rejected and raised no exception.
- **resQ releases.** The frozen case-source protocol gave identical identities and declaration lines on resQ 2.3.0 and 2.4.1. [resQ project guide](resq.md)

## Checks added in 0.4

- **History.** Across nine TorQ first-parent changes, two commits altered the selected startup function. One changed a use of the subscriptions table's `table` field. Across three kdb+tick transitions, one changed the selected subscriber function. Seven specific expectations check this evidence, including source lines. [History cases](history.md)
- **Test planning.** The repricing review led to the passing row-count test and three possible downstream readers with no attributable test in the supplied capture. In Jenkins, both JUnit jobs supplied verdicts. The resQ job also supplied per-test function hits. [Evidence rules](test-plan.md)
- **Source inspection.** Search checks include UTF-8 byte columns, filenames with punctuation, a file with parser recovery, a symlink, invalid text, and a locally modified worktree. The command ran with only Git and Python on PATH. [Source browser](source.md)
- **Nested runtime calls.** Two native q workers transferred one synthetic price. Eight boundary events produced one correlated delivery and three paired function intervals. A separate test retained 64 of 10,000 attempted boundaries and reported all 9,936 drops. The recorder benchmark includes recording and export costs. [Native replay and timings](instrumentation.md)

## Reproduce a review

```sh
python3 -m unittest discover -s tests -v
./qatlas system-demo --out ./demo-one
./qatlas system-demo --out ./demo-two
diff -r ./demo-one ./demo-two
```

On a Linux host that allows unprivileged user namespaces, prefix the test, indexing or rendering command with `unshare --user --map-root-user --net --` to repeat it without network access. Pre-stage Git, Python, cc and Tree-sitter as described in the README. The unit suite uses local Git repositories, including a file-transport partial-clone fixture. Tests exercise preservation of missing blobs and read-only handling of application working files.

| Engineer's question | Verified workflow | Boundary |
| --- | --- | --- |
| What can call this function, and which scripts load it? | Explorer follows `.gateway.prices` to `.risk.latest`. The index resolves applications against the selected revision and follows whole-component script-path matches, including reverse lookups. | A source application can index data. A q load can depend on the process working directory or a computed command. |
| Where does this code sit in the system? | Architecture opens a process, namespace and function with its source. Shared functions appear in each declared process. | The manifest supplies deployment labels. |
| Did that message reach the RDB? | Each native replay recorded subscription, a filtered quote, a trade send, the corresponding receive, insert and pricing call. The viewer links the send and receive; the generic importer reproduces a run from separate JSONL streams. | Independent process clocks cannot establish message identity. Missing records, reused IDs and conflicting event order are exposed. |
| Which fields affect gross exposure? | The source shows price and size as value inputs, desk as the grouping field and active as a filter. Fixtures cover functional qSQL, updates and joins, plus an upstream and downstream walk across two named results. | Projected, grouped and filtered fields have different effects. Runtime namespaces and unknown schemas bound the trace. |
| What changed beyond the Git text? | A change to a single q symbol target preserves the row count yet doubles the stored prices. Review output places both captured measurements next to the source diff and test result. Other fixtures cover layout-only changes, possible moves, changed caller resolution and indirect consumers. | A measured outcome belongs to the supplied scenario. One duration per revision is insufficient to call a regression. |
| Did someone already implement this? | Duplicate search groups `.desk.notional` and `.risk.notional` and displays the definitions, process labels and capability labels. | The matcher recognizes whole-function syntax and selected parameter renames. Different implementations can compute the same thing. |
| Who owns repricing and which test ran it? | Searching “marks” finds the declared owner, linked implementation, observed coverage and the exact test source containing `n musteq 2`. | Declared test IDs and observed per-test hits have separate provenance. |
| Can a newcomer follow a change without assistance? | The three-stop walkthrough resolves symbols at the selected commit. Its exported document passed Microsoft CodeTour's pinned JSON schema and the viewer flags stale anchors. | The walkthrough is authored. These are navigation checks, not a human onboarding study. |
| Can a CI job publish review evidence? | A disposable Jenkins LTS 2.580.2 controller and separate worker ran three builds. The resQ JSON/coverage and passing JUnit builds succeeded. Jenkins recorded the failed JUnit case and served its review artifacts. | Generic JUnit supplies verdicts. Other distributions called resQkit need to emit a supported format. [Jenkins verification](jenkins.md) |
| What is still unknown? | Explorer shows dynamic applications, unresolvable peers, cross-process candidates, system-namespace calls and parser recovery with source locations. | An absence of recognized sites cannot rule out dynamically constructed code. |

All 135 Python tests passed with networking disabled. The release validation host used Python 3.15.2, Git 2.56.1, GCC 16.2.1 and Tree-sitter 0.26.11. Prepared-parser tests also removed the compiler from the analyst PATH. [Offline deployment](offline-parser.md)

Headless Firefox exercised all nine example pages at 1250 and 390 CSS pixels. Tests followed a query to its base and head lines, searched the selected file and the whole revision, opened the recorded assertion, traced commit history to source, and followed nested span, parent and IPC links. All pages fit both viewports. The generated pages required no remote resources. The repeated-profile report shows all twelve recorded runs and their distributions. [Profile measurements](profiles.md)

## Public source coverage

| Pinned project | Tracked q files accepted by the patched grammar | Indexed named definitions | Lineage operations | Operations with an explicit limitation |
| --- | ---: | ---: | ---: | ---: |
| TorQ | 218 / 218 | 1,166 | 659 | 607 |
| kdb+tick | 3 / 3 | 14 | 1 | 1 |

On TorQ, 24 lineage operations occur outside named function bodies. The run emitted 42 source diagnostics and identified 26 script load or computed system-command sites. The original unpatched grammar accepted 206 of the same 218 files. The patched grammar also passed all 256 upstream grammar cases. None of the public corpus files were executed. [TorQ revision](https://github.com/AquaQAnalytics/TorQ/tree/e901a32e044f14b7d3b3a6a117119ed8c6b36f99) · [kdb+tick revision](https://github.com/KxSystems/kdb-tick/tree/85c08ff192b0a103b323246c7300a37919be6159) · [Grammar patch and regeneration](../vendor/q-grammar/UPSTREAM)

An additional benchmark measures indexing, reviewing and generating a complete HTML and JSON bundle on a four-file, 527-line historical TorQ change. It records cold and warm times, file sizes, memory use and file equality. [0.4 results](scale-0.4.md) · [0.3 baseline](scale.md)

Run the public-source audit against already-staged clones.

```sh
python3 examples/audit_corpus.py /path/to/TorQ --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 --cache ./public-cache.sqlite
python3 examples/audit_corpus.py /path/to/kdb-tick --ref 85c08ff192b0a103b323246c7300a37919be6159
```

## Capture provenance

The synthetic base is `e1f22efea4f431851cf82a894753d91c10687fce`. The head is `2c333c8d3f7023b5a2528136f4d741a8e8aab8e7`. Both runs used public resQ 2.3.0 at `a3a84159bff04d218b53fcec11b932de42072728` in separate clean checkouts. The portable test artifacts retain the measured verdicts, state and attribution. Each IPC trace also identifies its harness sources and the actual application blob. [resQ source](https://github.com/Piohrun/resq/tree/a3a84159bff04d218b53fcec11b932de42072728) · [CodeTour validation schema](https://github.com/microsoft/codetour/blob/29955a004445d3fd2ad5df35dd00f9cc0400ba7d/schema.json)

To reproduce the optional native checks on a host with an already licensed q installation and public resQ:

```sh
q tests/fixtures/lineage.q -q < /dev/null
q tests/fixtures/attributes.q -q < /dev/null
q tests/fixtures/projections.q -q < /dev/null
q tests/fixtures/iterator_lineage.q -q < /dev/null
python3 examples/pilot/pilot.py verify-native
python3 examples/system/capture_tests.py --resq /path/to/resq/bin/resq --out ./measured-tests
python3 examples/replay/capture.py --ref HEAD~1 --run-id repeated-base --output ./before-trace.json
python3 examples/replay/capture.py --ref HEAD --run-id repeated-head --output ./after-trace.json
```

The native fixtures ran 33 checks across named-table updates, global modification, functional queries, value attributes, projections, iterator scope and projection construction. Four separate native runs also matched the archived pilot observations. Fresh timings vary. This host required access to its q license service to record fresh native evidence. Replaying recorded results and building the reports worked in a network-disabled namespace.

## Measure the benefit with a team

The ready-to-run pilot counterbalances two changes and two tool conditions. Each reviewer identifies the changed behavior, a downstream consumer, the matching assertion and one dependency the evidence leaves open. The facilitator collects time and citations, blinds the responses for grading, and computes paired results. Substitute two team-owned changes using the local materials manifest. No human responses have been collected for this release. [Pilot instructions](../examples/pilot/README.md)

## Run the synthetic language checks on an installed q

```sh
python3 examples/native_suite/check.py --q /opt/approved-q/q > native-checks.json
```

The optional verifier starts a fresh process and temporary working directory for each of eleven named Atlas fixtures. It identifies the executable's actual version, release date and platform and requires the fixture's expected final line, an empty error stream and a successful exit. An assertion that stops a script before its final line cannot count as a pass. The report includes the SHA-256 of each exercised source file. Repeat `--q` in the same command to qualify several staged runtimes.

Two runs on Linux q 4.1, release 2026.05.01, produced identical results. All 88 assertions passed, including named mutation versus value results, local query lineage, temporal commands, projections, conditional startup and deferred views. A deliberately failing synthetic script was rejected. The SQLite, parser and offline report workflows do not need q. Fresh verification uses the site's licensed installation. [Native results](../examples/native_suite/q-4.1-l64.json) · [Runner and fixture list](../examples/native_suite/check.py)

## Internal 0.5.0-rc.1 qualification

The isolated source at `29e5b24` passed 280 tests on both Python 3.10.20 and 3.15.2 with external networking disabled. The same source passed the frozen 48 public/synthetic questions, 20 KX questions, 14 paired schema questions, 18 join questions, 22 mutation-site checks and 566 generated qSQL result-label checks. Those are regression scores on disclosed examples. The initial scores remain in the individual studies. Eleven optional fixtures independently checked 88 assertions in native q 4.1. [Counts, corpus identities and release manifest](../examples/distribution/rc1/regressions.json) · [Native results](../examples/distribution/rc1/native-q.json)

Two independent offline builds produced identical source, prepared parser, demo, manifest and checksum files. Installing both the previous package and this candidate exercised fresh and cached review, retention of indexed evidence under both analyzers, and rollback. The pinned TorQ and 1,024-file synthetic workloads met their cold/warm budgets. [Upgrade and rollback](../examples/distribution/rc1/offline-upgrade.json) · [TorQ time and memory](../examples/distribution/rc1/torq-thresholds.json) · [Many-module timings](../examples/distribution/rc1/many-modules-thresholds.json) · [One large q module](../examples/large_module/README.md)

## Internal 0.5.0-rc.2 qualification

The frozen candidate at `8b5627a` passed the same 354 tests on four Python versions, including the EL9 system Python 3.9. Two independent offline builds matched across all five package files. The upgrade and rollback checks preserved earlier indexed evidence. An actual Jenkins controller and worker reproduced the expected outcomes from two passing jobs and a deliberately failing JUnit case, with all nine archived reviews verified. Eight semantic regression groups passed, and the licensed native q runtime passed 88 synthetic assertions. [Release qualification and original receipts](../examples/distribution/rc2/README.md)

All three fixed workloads stayed within their original time and memory limits. The cold/warm bundle medians were 5.203/0.622 seconds on TorQ, 5.300/0.695 seconds on 1,024 synthetic modules and 2.930/0.431 seconds on one 4,805-line module. Each bundle median exceeded its archived RC1 counterpart. The human pilot, maintenance and clone-triage outcomes remain unmeasured. [Per-workload comparison](../examples/distribution/rc2/rc1-comparison.json) · [Human acceptance](acceptance.md)

## Run the q semantic regressions on a staged installation

Use the checker from the Atlas version under evaluation. Supply local Git repositories for TorQ, its Finance Starter Pack, KX's public kdb samples, kdb+tick and the public order-book simulator. Include the historical branches and blobs pinned in the cases. All public application code is read from Git objects. The qSQL and mutation comparisons use the bundled native labels, so this command can run without a q license.

```sh
python3 examples/distribution/check_semantics.py \
  --torq /staged/TorQ.git --finance /staged/TorQ-Finance-Starter-Pack.git \
  --kx-samples /staged/kdb.git --tick /staged/kdb-tick.git \
  --orderbook /staged/orderbook-sim-q.git --out /tmp/atlas-semantic-results
```

The eight checks retain each original result, error output if present, its digest and the overall decision in `summary.json`. A missing Git object gives a failing exit while other independent checks still run. A run against commit `2580d38` with one TorQ staging mirror lacked a historical query-tracker blob. Its other seven checks passed. Supplying the complete staged objects passed all eight, including 22 mutation sites with zero false named targets and zero mismatches among 566 qSQL result shapes. These measurements cover the frozen cases. The human comprehension and upkeep measurements have their own acceptance record. [Frozen question design](static-acceptance.md) · [Human acceptance record](acceptance.md)
