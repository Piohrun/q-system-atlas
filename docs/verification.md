# What Atlas has been checked against

The release checks cover two different questions. On small synthetic systems we know which source relationships and runtime effects to expect. On public q systems we measure how much the parser accepts and how often the analyzer reports gaps. The team’s review time and comprehension require a separate measurement with human reviewers.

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

All 81 Python tests passed with networking disabled. The release validation host used Python 3.15.2, Git 2.56.1, GCC 16.2.1 and Tree-sitter 0.26.11.

Headless Firefox exercised the architecture, capability search, test source, script loads, tour, table view, lineage, correlated delivery, impact report and sibling-report navigation at 1250 and 390 CSS pixels. The generated pages required no remote resources.

## Public source coverage

| Pinned project | Tracked q files accepted by the patched grammar | Indexed named definitions | Lineage operations | Operations with an explicit limitation |
| --- | ---: | ---: | ---: | ---: |
| TorQ | 218 / 218 | 1,158 | 650 | 598 |
| kdb+tick | 3 / 3 | 14 | 1 | 1 |

On TorQ, 24 lineage operations occur outside named function bodies. The run emitted 41 source diagnostics and identified 26 script load or computed system-command sites. The original unpatched grammar accepted 206 of the same 218 files. The patched grammar also passed all 256 upstream grammar cases. None of the public corpus files were executed. [TorQ revision](https://github.com/AquaQAnalytics/TorQ/tree/e901a32e044f14b7d3b3a6a117119ed8c6b36f99) · [kdb+tick revision](https://github.com/KxSystems/kdb-tick/tree/85c08ff192b0a103b323246c7300a37919be6159) · [Grammar patch and regeneration](../vendor/q-grammar/UPSTREAM)

On this host the TorQ audit took about 2.9 seconds with a cold parse cache and 0.4 seconds on a repeat run. Both runs were network-disabled and produced identical counts. These are single-host observations.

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
python3 examples/system/capture_tests.py --resq /path/to/resq/bin/resq --out ./measured-tests
python3 examples/replay/capture.py --ref HEAD~1 --run-id repeated-base --output ./before-trace.json
python3 examples/replay/capture.py --ref HEAD --run-id repeated-head --output ./after-trace.json
```

The nine native assertions cover value versus named-table updates, global modification, functional queries and a namespace-dependent write at invocation. A fresh timing capture will vary. The q runtime and its licensing are external to Atlas. This host required access to its license service to record fresh q evidence. Replaying the recorded results and building the static reports worked in a network-disabled namespace.

## Measure the benefit with a team

Use comparable changes from a team-owned project and counterbalance the order in which reviewers use Atlas and their current tools. Ask each reviewer to identify the changed behavior, a downstream consumer, the matching assertion, and one dependency the evidence leaves open. Record time to a correct source-backed answer and record incorrect claims of certainty. Compare both accuracy and elapsed time. This release has engineering verification on public and synthetic inputs. It has no measured reduction in human review time or cognitive debt yet.
