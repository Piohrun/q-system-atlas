# Q System Atlas

Q System Atlas is an offline code browser and change-review tool for kdb+/q. A reviewer can start with a business name such as “intraday repricing”, open its implementation, follow possible callers and inspect what a test actually observed. Atlas can be driven by hand, a CI job or a personal agent using the same CLI and JSON.

For a pull request, open **Change review**. The pricing example shows what one added backtick changed. Both runs returned two rows and passed the row-count test. The stored prices changed from `[10, 20]` to `[20, 40]`. The change map leads to candidate readers and the test behind that result. The process map, column diagrams and IPC sequence answer different follow-up questions using the same offline bundle. [How to read the visual review](docs/visual-review.md)

## Try one review

From the Atlas directory, run:

```sh
./qatlas system-demo --out ./price-review --keep-repo ./example-project
```

Open `price-review/index.html` in a browser. No web server is needed.

1. From the architecture page, choose **Review changes**. In `.desk.reprice`, one backtick changes the target of a qSQL update. Both runs passed “preserve the row count” and returned two rows. The stored prices were `[10, 20]` before the edit and `[20, 40]` after it. Open **Test plan** to inspect the row-count assertion and the candidate price readers whose tests lack an attributed hit. Select a file location to inspect the exact base or head source.
2. Return to the explorer and search for **marks**. Open **Intraday repricing** to find the owning team, its functions and the test that executed the pricing code. **Walkthroughs → Follow an intraday price** leads from that write to a consumer in the risk report and to an IPC dispatch with an unknown peer.
3. Open **Runtime replay**. A tickerplant filtered a quote and sent a trade. Follow the delivery link to the receiving RDB, then inspect the insert and the pricing call. Open **Repeated profiles** for the measurements from six fresh processes on each revision. The median rose, and the two distributions overlap. Expand a site to inspect each reading.
4. Open **Change history** to locate the commit that introduced the write. **Source browser** searches the complete reviewed q files for a literal, including comments and dynamic dispatch strings.
5. Open **Publish one synthetic price and reprice the book** to follow the publisher’s send, the consumer’s receive, and the nested pricing call in a separately recorded run.
6. Open **Data lineage** and expand `.risk.exposure`. Price and size determine gross exposure, desk groups the records, and active selects the rows. **Duplicate candidates** lets you expand both notional definitions and compare their source.

The command reconstructs two synthetic Git commits and replays archived evidence captured from native q and public resQ 2.3.0. A rerun with the same inputs produces identical reports. The smaller `./qatlas demo --html review.html` example remains available.

On seven actual changes from TorQ and kdb+tick, Atlas 0.4 matched 34 checked source claims. One example is a hook that used to be defined as a literal function. The revised q code tries to retain a hook already installed in the running process. Atlas shows both assignments and marks the new value unresolved. [Historical cases and reproducible checks](docs/public-reviews.md)

The review also compares the underlying dependency map across commits and lists advisory release impact per declared process. A changed expression can leave the map intact, while a changed wire contract can send a consumer with identical local code to compatibility review. [Worked release comparison and deployment receipts](docs/release-impact.md)

CI can also attach resQ mutation and benchmark results, export candidate tests to run first, and check saved guide fingerprints or upstream contract pins. [Evidence setup and examples](docs/review-followons.md)

## Further investigations

A reviewer can also follow the [declared q startup order](docs/load-context.md), inspect [declared table and IPC identities](docs/deployment.md), compare [table schemas](docs/schemas.md) and [typed outcomes across inputs](docs/differential.md), investigate [unresolved dependencies](docs/gaps.md), review [repeated q statement blocks](docs/duplicates.md), and [export static OpenLineage job events](docs/openlineage.md). The [acceptance record](docs/acceptance.md) identifies the public and synthetic checks and the human outcomes still unmeasured.

In the second 0.5 release candidate, start from a changed q function to find the declaration and possible assertions behind a passing resQ case. The development version matches cases from any resQ 2.x report. A native stack comparison can show two callers swapping their callees even when each function’s own sample count stays the same. A reconnect capture can distinguish an old receipt from a new send after q reuses a socket handle. The archived examples run offline. [Shared test files](examples/case_source/README.md) · [Changed sampled calls](examples/stack_routes/README.md) · [Reused q handles](examples/reconnect/README.md)

In the development version, choose **Call paths** to ask how one function can reach another. In kdb+tick, asking how a subscription reaches table selection gives two clickable q expressions and the type check that guards the second call. [Call-path guide](docs/call-paths.md) · [What Atlas borrowed from Floorplan](examples/architecture_research/floorplan.md)

## Use it on a project

```sh
./qatlas doctor --repo /path/to/project
./qatlas bundle --repo /path/to/project --merge-base main --head feature/pricing \
  --cache ./atlas-cache.sqlite --out ./pricing-review
```

`doctor` checks Python, Git, the Tree-sitter CLI, the q grammar and the checkout, and names the step to take when one is missing. `bundle` reads committed Git blobs from both revisions without checking out or executing the application. `--merge-base BRANCH` answers “what changed on this branch?” by starting at the merge base of that branch and the head. Use `--base REV` to name the base commit yourself. Open the resulting `index.html` for one workspace with System, Change review, Lineage, Runtime when captured, and Source. Use **Open separately** for a report’s direct local URL. Keep the directory together to follow links between reports. The `data/` directory contains the corresponding machine-readable results. Bundles preserve the reviewed inputs as one unit. Use a fresh output directory for a different run. An identical build can reuse the same destination.

A personal coding agent can use the [Atlas review skill](skills/atlas-review/SKILL.md) with these same local files.

With source alone you can navigate definitions, candidate callers and callees, script loads, named tables and columns, and analysis gaps. To add your team's process names, capabilities, owners, test IDs and walkthroughs, commit the optional `.qatlas.json` manifest in the application repository. Declarations are read separately at each revision. The [example manifest](examples/system/sources/.qatlas.json) and [explorer guide](docs/explorer.md) describe the format.

### Attach evidence from an existing replay or test job

```sh
./qatlas bundle --repo /path/to/project --base main --head HEAD --out ./rdb-review \
  --base-report before/test-results.json --base-coverage before/coverage.json \
  --head-report after/test-results.json --head-coverage after/coverage.json \
  --base-state before/state.json --head-state after/state.json \
  --base-trace before/trace.json --head-trace after/trace.json
```

Each input is optional. Supply a report when attaching resQ coverage. `--head-results DIR` or `--base-results DIR` takes `test-results.json`, `coverage.json` and `mutation-report.json` from one resQ output directory when they are present. [Review a project tested with resQ](docs/resq.md)

| Evidence | How Atlas uses it |
| --- | --- |
| resQ v2 report and coverage | Accepts any resQ 2.x release. Matches the recorded revision and run IDs when available. Dirty or user-assigned revisions stay visible. File-specific, per-test hits associate tests with source. Aggregate counts cannot identify which test ran a function. |
| JUnit XML | `--base-junit` or `--head-junit` supplies that side's case verdicts. JUnit records are explicitly assigned to a revision by the caller and carry no inferred q coverage. |
| State capture | Matches the scenario name, qualified function, Git path and digest of the measured source file. Added, changed and missing values remain distinguishable, including JSON null. [Example](examples/system/evidence/head/state.json) |
| Trace and profile | Verifies revision-scoped source digests and line bounds. Per-process sequences and propagated IDs connect recorded sends and receives. Profile comparisons require the same scenario, collector, runtime, process instance ID, source path, method and clock or sampling interval. A capture can be read on its own. [Runtime guide](docs/runtime.md) |
| Repeated profiles | Pass `--workload workload.json --base-run before/runs/*.json --head-run after/runs/*.json` to include a separate report with individual readings, sample sizes, medians and ranges. Atlas gives reasons for withholding a comparison when captures are incomplete or incompatible. [Profile guide](docs/profiles.md) |

The Jenkins recipe archives the full offline workspace before applying the head-test gate. A single evidence manifest can attach separate resQ coverage and benchmark runs for the same commit. Atlas and resQ can be upgraded independently. [Jenkins integration](docs/jenkins.md)

### Reopen evidence after the checkout is gone

A CI agent can save the source index and the test evidence together. A developer can then query a copy of the SQLite file offline. Use the full commit emitted by the index command for `FULL_COMMIT`. Supply a stable project name when indexing several repositories into the same store.

```sh
./qatlas index --repo /path/to/project --ref HEAD --project desk --store ./desk.sqlite
./qatlas attach --repo /path/to/project --ref HEAD --project desk --store ./desk.sqlite \
  --report artifacts/test-results.json --coverage artifacts/coverage.json
./qatlas evidence .desk.reprice --revision FULL_COMMIT --project desk --store ./desk.sqlite
```

The lookup includes original file spans and the attribution behind each recorded observation. [Evidence store](docs/evidence-store.md) · [Offline test and replay receipts](docs/stored-observations.md) · [Source citations checked across 1,110 public revisions](docs/history-audit.md)

### Focus on one question

The following commands use the synthetic Git repository created above.

```sh
./qatlas explore --repo ./example-project --html system.html
./qatlas history .desk.reprice --repo ./example-project --base HEAD~1 --head HEAD
./qatlas search .desk.reprice --repo ./example-project --ref HEAD
./qatlas catalog marks --repo ./example-project
./qatlas table trade.px --repo ./example-project
./qatlas lineage .risk.exposure --repo ./example-project
./qatlas duplicates --repo ./example-project --format json
./qatlas trace examples/replay/trace.json --repo ./example-project --html replay.html
./qatlas tour "Follow an intraday price" --repo ./example-project --output repricing.tour
./qatlas review --repo ./example-project --base HEAD~1 --head HEAD --format brief
./qatlas review --repo ./example-project --base HEAD~1 --head HEAD --json review.json
```

The review also flags a walkthrough step when the q source it explains changes, and lists functions newly matched by a capability pattern. Expand **Capabilities and walkthroughs to review** to inspect the original instruction and the source at both revisions.

In the change review, **Changed q queries** shows the source on each side. **Potential source impact** connects added, removed, rewritten or reordered writes with readers. Changing only the formula for a mark leads to readers of that mark. Changing a filter can affect every field written by the update. An unqualified symbol such as `trade` can refer to different tables as the invocation namespace changes. [Impact guide](docs/impact.md)

To include a longer history in the same bundle, pass `--history .desk.reprice --history-base EARLIER_COMMIT`. For a field, use `--history-kind field --history .risk.trade.price`. Additional head captures can be supplied with repeated `--replay FILE` options. [Change history](docs/history.md) · [Test planning](docs/test-plan.md) · [Source browser](docs/source.md) · [Buffered q instrumentation](docs/instrumentation.md)

The lineage command also supports `--direction upstream` and `--direction downstream` for named dataset or field dependencies. It retains source locations and the role of each dependency. [Lineage guide](docs/lineage.md)

The duplicate finder groups whole functions by their concrete syntax, ignoring layout and comments. It also recognizes parameter renames in supported arithmetic expressions. It retains significant operators, literals, grouping and global names. Similar implementations that use different algorithms require human judgment. Use `--min-tokens` to tune the smallest candidate.

## Offline operation

On Linux, provide Python 3.9+, Git (2.29+ for reconstructing the example), `cc` with C11 support and the Tree-sitter CLI. The tested CLI is **0.26.11** with `parse --lib-path --lang-name q --xml` support. Copy this source and pre-stage those system tools using your normal software distribution. Run `./qatlas --help` for all commands. Python uses only its standard library. The pinned grammar and C headers are included. Static analysis, replay and rendering use no network, models, embeddings or API keys.

By default Atlas compiles its grammar in a temporary directory once per indexing invocation. For compiler-free analyst machines, an administrator runs `./qatlas prepare-parser --out ./parser` once on a compatible host and distributes that directory. Set `QATLAS_PARSER_DIR` to its absolute path. Git, Python and the matching Tree-sitter CLI remain prerequisites for analysis. [Offline deployment guide](docs/offline-parser.md) · [Stage the CLI and parser for an analyst host with Python and Git](docs/toolchain.md)

The optional SQLite cache stores parse results keyed by Git blob identity and the implementation/tool version. Each revision still resolves declarations, paths and relationships separately. Static report data includes the Atlas version, parser CLI version and a fingerprint of the analysis implementation. The HTML, JSON and optional cache can contain application source. Store them with the same access controls as the repository. A browser can read the HTML without the analysis toolchain. Fresh runtime capture requires an instrumented test process and a locally licensed q installation.

## Try it with four reviewers

Run `python3 examples/pilot/pilot.py prepare --participants 4 --cohort round1 --out ./study`. Each reviewer gets two changes, one with Atlas and one with their usual source materials. Both conditions receive the same underlying evidence for a given change. The facilitator can compare the time it took to give a correct, source-backed explanation, and count unsupported claims. The kit includes two runnable exercises and supports a team's own revisions. [Facilitator instructions](examples/pilot/README.md)

## Analysis scope

A source link identifies a possible relationship at that revision. A runtime link identifies an event in a particular recorded run. An owner, tour step or process assignment is an authored declaration. Atlas displays the source or observation supporting each.

The index considers tracked regular `.q` files up to 4 MiB. A non-UTF-8 footer after a verified script terminator is omitted with an exact byte range. [Source coverage](docs/source.md#scripts-with-a-non-utf-8-footer) Recovery, ambiguous redefinitions, incomplete measurements and unresolvable dynamic evaluation are visible in the reports. Computed handles, generated code, runtime schemas and process startup configuration can change what actually executes. Parse acceptance alone does not establish the accuracy of every inferred relationship. To measure the index on your own code, compare it with q's own parser: `python3 examples/native_index/check.py --repo /path/to/project --native-q q` lists any function name or reference where the two differ, without evaluating the project. [Method and public results](examples/native_index/README.md)

## Development

```sh
python3 -m unittest discover -s tests -v
```

The Git reader, parser, lineage and change analysis, evidence adapters and HTML renderers live under `atlas/`. The project's own code is MIT-licensed. The vendored grammar and Tree-sitter headers retain their original notices. The grammar pin and regeneration procedure are documented alongside the C source. [Design and research decisions](docs/design.md) · [Upstream provenance](vendor/q-grammar/UPSTREAM) · [Verification and scope](docs/verification.md) · [Public-system benchmark](docs/scale-0.4.md)
