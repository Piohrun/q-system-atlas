# Review a project tested with resQ

Atlas reads the files a resQ run already writes. It never runs resQ or q. This page gives the shortest route from an existing resQ job to a review that attributes tests to changed q, and names the causes when evidence arrives without attribution.

## Set up once

```sh
./qatlas doctor --repo /path/to/project
```

The check reports Python, Git, the Tree-sitter CLI and whether the q grammar can be compiled or loaded from `QATLAS_PARSER_DIR`. With `--repo` it adds the resolved commit, clone depth, the number of tracked q files and the validity of an optional `.qatlas.json`. A failed check ends with a nonzero status and the step to take. [Compiler-free hosts](offline-parser.md) · [Disconnected workstations](toolchain.md)

Keep resQ's output out of Git's view. Add the report directory to the project's `.gitignore` before the first run, or write reports outside the checkout.

```gitignore
artifacts/
```

A resQ test report marks the tree dirty when Git lists an untracked file. The first job step's report directory therefore marks the second step's run dirty. Atlas keeps the verdicts of a dirty run and withholds its function hits, changed-line coverage and test source matches, because the executed source may differ from the commit.

A resQ report that records `run.vcs.trackedDirty` and `run.vcs.untrackedSources` says what kind of difference Git saw. When no tracked file differed and no q file was untracked, Atlas binds the run to its commit and notes that the checkout held untracked files that were not q source. The `.gitignore` entry is then a convenience. Reports from resQ 2.4.1 and earlier carry the dirty flag alone and need it.

## Run resQ, then Atlas

Run resQ on the commit under review. These are the steps from resQ's own CI recipe.

```sh
resq test tests/ -isolate -junit -json -outDir artifacts/tests
resq cover tests/ --source src/ -cov-statements -cov-branches -cov-contexts -json -outDir artifacts/coverage
resq mutate src/ -since origin/main -json -outDir artifacts/mutation
```

Build the review from the same checkout.

```sh
./qatlas bundle --repo . --merge-base origin/main --out atlas-review \
  --head-results artifacts/coverage \
  --head-mutation artifacts/mutation/mutation-report.json
```

resQ writes paths relative to its project directory. When the q project lives in a subdirectory of the repository, run resQ there as usual and pass the repository root as `--repo`. A report that records `run.vcs.pathBase` states that directory, and Atlas matches tests, hits and mutants under it. For a report without the field Atlas finds the one directory under which the reported files are tracked and says so in the review. Two subprojects with the same relative layout are then told apart by the start directory resQ recorded. Either way the directory appears as `evidence.head.working_directory`.

`--merge-base BRANCH` reviews what the head adds to that branch. Use `--base REV` to name the base commit yourself. `--head-results DIR` takes `test-results.json`, `coverage.json` and `mutation-report.json` from one resQ output directory when they are present. The separate flags `--head-report`, `--head-coverage` and `--head-mutation` remain available, and `--base-results` does the same for a run of the base commit. Name each artifact once.

To see how a run will bind before building a review:

```sh
./qatlas doctor --repo . --results artifacts/coverage
```

It prints the number of reported executions, the revision binding and every limitation the review would carry.

## What each resQ output adds

| resQ command | Atlas reads | The review gains |
| --- | --- | --- |
| `resq test -json` | `test-results.json` | A verdict for each case, the commit the run recorded, and (on resQ 2.6.1+ `full`/`results` profiles) structured assertion failures, parsed error backtraces and skip/pending reasons. |
| `resq cover -cov-contexts -json` | `test-results.json` and `coverage.json` from the same run | The tests that entered each changed function, test files to run first, and the declaration and possible assertions behind a case. |
| the same with `-cov-statements -cov-branches` | the same two files | Hit counts and branch outcomes on changed lines. Function hits also survive a source file that several test files load. |
| `resq mutate -json` | `mutation-report.json` | Surviving mutants beside the changed function, plus mutation scores, run metadata and before/after mutant snippets when recorded. |
| `-benchmark-gate` | `benchmarkAnalysis` in the report | The runner's baseline, classification and gate. A separate benchmark run attaches through an [evidence manifest](review-followons.md#attach-coverage-and-benchmarks-from-separate-runs). |
| `-junit` | the XML file, with `--head-junit` | Verdicts only. JUnit carries no q coverage. |

Sharded runs join into one report with `resq-merge`. Pass its output directory as `--head-results`.

## Supported resQ releases

Atlas accepts resQ report schema 2 and coverage schema 2 from any resQ 2.x release. Reports and coverage must come from the same run and release.

Matching a case to its declaration relies on resQ's test identity algorithm `resq-test-case-id-v3`, which resQ keeps for the 2.x line. Atlas recomputes the parent test ID from the reported file, suite and title before it shows a source candidate, and withholds the match when a report names another release line or another identity algorithm. The frozen [case-source corpus](../examples/case_source/README.md) gave identical identities and declaration lines on resQ 2.3.0 and 2.4.1.

`run.vcs.trackedDirty`, `run.vcs.untrackedSources` and `run.vcs.pathBase` are optional additions to the report. Atlas uses them when present and falls back to the dirty flag and to path matching when they are absent.

Structured per-test diagnostics (`failureDetails`, `errorDetail` and `skipReason`) added in resQ 2.6.1 (`full` and `results` profiles) are also optional. Atlas validates, sanitizes, rebases and renders them across HTML, text, brief, test-plan, overview and SQLite evidence views, and links backtrace frames to the source browser when the run is verified against the reviewed commit. Reports from `telemetry` profiles or earlier resQ 2.x releases that omit these fields continue to work unchanged.

A mutation report from a resQ release after 2.4.1 records the commit and the SHA-256 of each mutated source file. Atlas checks both against the reviewed commit and links each survivor to its source. Reports from resQ 2.6.1+ also record `runId`, `labels`, `ci` (Atlas rejects a report whose `ci.commitSha` differs from the reviewed commit), `summary.score`/`coveredScore`, and per-mutant `original`/`mutated` slices. A report from 2.4.1 or earlier carries none of these provenance fields; its survivors are listed without source links unless the job supplies a [mutation receipt](review-followons.md#read-mutation-and-benchmark-results).

## When evidence arrives without attribution

| The review or the command says | Cause | What to change |
| --- | --- | --- |
| `resQ recorded a dirty working tree` | Git listed a modified or untracked file when the run started. The message adds a changed tracked file or the number of untracked q files when resQ recorded them. Without that detail an earlier step's report directory is the usual cause. | Commit or remove the changed source. For a report directory, ignore it or write it outside the checkout. |
| `resQ recorded untracked files in the checkout, none of them q source` | The same situation, reported by a resQ that records what kind of difference Git saw. | Nothing. The run is bound to its commit. |
| `run.vcs.sha differs from the requested Git revision` | The job tested another commit than the one passed as `--head`, for example a merge commit the CI system created. The message names both commits. | Review the commit resQ recorded. |
| `Cannot resolve ... This is a shallow clone` | The base commit is absent from a depth-limited CI checkout. | Fetch the base commit or the target branch history. |
| `No per-test coverage contexts were supplied` | The coverage run omitted `-cov-contexts`. | Add the option. |
| `None of the N q files this run reports is tracked at the reviewed commit` | The report comes from another tree, names files by absolute path, or records a `pathBase` the commit does not have. | Run resQ inside the reviewed checkout. |
| `The paths this run reports resolve under several directories` | Two subprojects share a layout and the report carries no working directory to choose by. | Supply the report as resQ wrote it. It records the directory in `run.cwd`. |
| `No test context recorded a coverage hit` | Function-only coverage lost its probes when a later test file loaded the same source again. | Add `-cov-statements` so statement hits identify the function. |
| `resQ recorded statement hits and no function-entry metric` | Several test files loaded one source file. resQ kept the statement probes. | Nothing. Atlas took the function hit from a statement directly in the function body and says so. |
| A test file is listed as withheld source after `Grammar recovery` | The file uses a layout that resQ's loader accepts and a q script does not, such as a closing brace in the first column. | Nothing. The test verdicts, coverage and declaration matching use the report and the committed bytes. |

A rejected input names the side, the artifact and the file, for example `head resQ report (artifacts/coverage/test-results.json): ...`.

## Observed with resQ 2.4.1

These runs used native q 4.1 and resQ 2.4.1. Both behaviours belong to resQ and affect what reaches Atlas; later resQ 2.6.x releases address them, while Atlas retains its fallbacks for older captures.

- Two test files that each load `src/pricing.q` with `\l` gave `Coverage: 0% functions (0/3)` with seven passing tests. One test file alone gave 100%. The statement and branch probes kept their hits in the same run.
- `tools/validate_report.py` rejected the report of `resq cover` without `-cov-statements` (`coverage.gates.completeness.measurable: disagrees with denominator`) and of `-cov-statements` without `-cov-branches` (the same message for `coverage.gates.branches`). `resq-merge` validates its inputs, so shards from those modes did not merge. Shards with both options merged and bound normally.
