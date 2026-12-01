# Test evidence, guide freshness and deployment inputs

The offline PR review accepts optional evidence from a CI job or an approved local capture. Atlas reads these artifacts alongside the reviewed Git revisions.

## Read mutation and benchmark results

```sh
./qatlas bundle --repo /path/to/project --base BASE --head HEAD --out review \
  --head-report artifacts/test-results.json \
  --head-mutation artifacts/mutation-report.json
```

Open **Mutation and benchmarks**. For a surviving mutant with checked source, the changed function also lists the mutant beside its source diff, including the before/after `original` → `mutated` slice when recorded by resQ 2.6.1+. A survivor identifies a change that the mutant's selected tests let through. Some survivors are equivalent mutations, so open the expression and examine the assertions before treating it as a coverage gap.

A mutation report from a resQ release after 2.4.1 records `vcs` and `sources`: the commit, whether a tracked file differed from it, and the SHA-256 of each mutated source file, all taken before any mutant runs. Atlas compares them with the reviewed commit and its Git blobs, and also rejects a report whose `ci.commitSha` differs from the reviewed commit. When resQ 2.6.1+ records `runId`, `labels`, `ci`, or `summary.score`/`coveredScore`, Atlas surfaces them alongside the survivor list and in the review brief and `qatlas doctor --results`. A matching clean commit links each survivor to its source. A report that records another commit is rejected for that side. A dirty tree, or a file whose digest differs from the reviewed blob, leaves the affected survivors listed without source links, and the review says which. Atlas also withholds the links when resQ reports workspace changes during the run. Use `--base-mutation` for the base side.

A report from resQ 2.4.1 or earlier lacks a Git revision. For such a report a CI producer can record the reviewed commit, report bytes and source bytes from the clean checkout used for the mutation run, and pass the receipt with `--head-mutation-receipt` or `--base-mutation-receipt`. Atlas verifies the receipt against Git. Without it the results appear without source attribution.

```json
{
  "schema_version": 1,
  "kind": "atlas-resq-mutation-receipt",
  "clean_checkout": true,
  "revision": "FULL_GIT_COMMIT",
  "report_sha256": "SHA256_OF_MUTATION_REPORT",
  "sources": {"src/threshold.q": "SHA256_OF_TESTED_SOURCE"}
}
```

Pass a resQ v2 report with `benchmarkAnalysis` using the ordinary `--head-report` or `--base-report` switch. Atlas displays the runner's baseline path, method, classification, gate, sample counts, median effect and adjusted p-value. The resQ baseline is the configured baseline for that run and can be an unrelated historical commit. Run binding and workload or environment limits are visible alongside the results. [resQ mutation format](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/MUTATION.md) · [resQ performance baselines](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/PERFORMANCE.md)

### Attach coverage and benchmarks from separate runs

Pass `--evidence-manifest artifacts/atlas-evidence.json` to `qatlas review` or `qatlas bundle`. For Jenkins, set `ATLAS_EVIDENCE_MANIFEST=artifacts/atlas-evidence.json`. Write the manifest beside the directories it references.

```json
{
  "schema_version": 1,
  "head": {
    "report": "coverage-run/test-results.json",
    "coverage": "coverage-run/coverage.json",
    "benchmark_report": "benchmark-run/test-results.json"
  }
}
```

The primary `report` supplies correctness results and must match `coverage` by run ID and framework version. The `benchmark_report` supplies its own resQ v2 report with enabled `benchmarkAnalysis` and a distinct run ID. Both reports must record the reviewed commit and have no dirty-tree flag set when combining coverage and separate benchmarks. Atlas preserves the coverage attribution and displays the benchmark verdict, run ID and revision binding independently. The review JSON records the original manifest and report hashes.

Use the same fields under `base` for the base commit. Either side may also declare `state`, `trace`, `mutation`, or `mutation_receipt`. Use `junit` in place of `report` when only JUnit correctness results are available. Paths may be absolute or relative to the manifest file. Ordinary evidence flags can supply fields omitted from the manifest. Specify each field once.

## Run likely tests first

Attach revision-attributed resQ reports and coverage to an ordinary review. The JSON's `test_suggestions.test_files` lists existing head test paths with reasons from recorded hits, possible callers or readers, and declared test intent. The paths can be passed as separate arguments to resQ for an early run. Use repository-relative arguments such as `./tests/test_pricing.q`. `mutation_source_files` lists the changed q files with an indexed function change as possible mutation inputs. Keep the full CI gate. The suggestions reflect supplied evidence and can miss unobserved, dynamic or external dependencies. After a test changes, review its current assertions and rerun it.

## Record the basis for a guide

When an engineer reviews a guide, save the matching process fingerprint from `release_impact.processes[].head`. Select the layer that supports the explanation. The topology layer uses `map_delta.algorithm`. The syntax and contract layers use `release_impact.algorithm`. Supply the saved file with `--guide-evidence`.

```json
{
  "schema_version": 1,
  "kind": "atlas-guide-evidence",
  "guides": [{
    "id": "How a trade reaches risk",
    "path": "docs/trade-routing.md",
    "process": "Risk",
    "layer": "topology",
    "algorithm": "atlas.source-map.v1",
    "reviewed_revision": "FULL_GIT_COMMIT",
    "sha256": "REVIEWED_TOPOLOGY_SHA256"
  }]
}
```

**Guide freshness** reports a changed fingerprint, an algorithm mismatch or gaps on the candidate. A matching fingerprint establishes that the modeled layer stayed the same. A human still reviews the guide's wording.

## Track an upstream contract

In the consumer repository, add an `external_contracts` mapping under a process's `release_inputs`. The pin is a reviewed SHA-256 for one named upstream wire artifact. The upstream project publishes that artifact using its own `release_inputs.contracts` declaration. Generate the upstream's review JSON and provide it to the consumer's review with `--upstream-review feed path/to/upstream-review.json`. Supply each local project label once.

```json
{
  "trade input": {
    "project": "feed",
    "process": "Publisher",
    "contract": "trade.upd",
    "sha256": "REVIEWED_ARTIFACT_SHA256"
  }
}
```

The consumer can receive an interface review while its local code stays unchanged. A missing upstream review or artifact leaves the dependency unverified. Project labels are supplied by the caller. The result records the upstream candidate commit and the supplied review's byte digest. This workflow compares declared interface artifacts and shows their provider path. Cross-repository calls and table lineage require additional source and deployment evidence. A wire-compatibility decision still needs the schema or a protocol test.

## Collect runtime and deployment evidence

The [supervisor adapter](../tools/collect_deployment_receipt.py) accepts a local JSON export from a deployment job or supervisor and emits the existing deployment receipt. Each launch uses a unique instance identity and records the full build revision and release fingerprint. Supply reloads in order and an active-instance checkpoint with the source's sequence high-water mark. Missing records keep reload history incomplete.

```json
{
  "schema_version": 1,
  "kind": "atlas-supervisor-export",
  "captured_at": "2026-01-15T09:00:00Z",
  "active": [{"process": "Risk", "instance": "risk-01", "sequence": 2}],
  "events": [
    {"kind": "launch", "process": "Risk", "instance": "risk-01", "sequence": 1,
     "build_revision": "FULL_GIT_COMMIT", "release_sha256": "APPROVED_BUILD_FINGERPRINT"},
    {"kind": "reload", "process": "Risk", "instance": "risk-01", "sequence": 2,
     "path": "risk/calc.q", "sha256": "LOADED_FILE_SHA256"}
  ]
}
```

Run `python3 tools/collect_deployment_receipt.py supervisor.json --out receipt.json` and supply the result with `--deployment-receipt`. The export is producer-reported evidence. Record the successful launch and reload at the actual deployment boundary. A supervisor integration is specific to the deployed service.

The [shared-boundary q example](../examples/boundary_capture/check.py) records one send and receive by composing probes with a shared unary transport and dispatcher. It generates source hashes automatically, compares the result with an uninstrumented control, and checks that a rejected send leaves no send event. Run `python3 examples/boundary_capture/check.py --out boundary.html` with a licensed q. It uses a single synthetic pipe stream. A reconnecting application should propagate connection-generation IDs using the [v2 trace format](runtime.md).


## Parser batching and rollout checks

Cold indexing batches up to 24 clean source files and 256 KiB per invocation. If a batch fails, Atlas retries each file through the existing single-file path. It preserves parser recovery and any whole-file exclusion. On three cold runs per mode, the 1,024-file synthetic workload went from 1,024 parser invocations to 43 and from a 4.50-second median to 1.98 seconds. A separate public 218-file TorQ snapshot went from 217 invocations to 10 and from 4.46 seconds to 3.77 seconds. Both workloads produced equal analysis snapshots across modes.

The [corpus audit](../examples/audit_corpus.py) reports exclusions without executing the application. Measure the team's rollout corpus locally. The [public pilot protocol](../examples/pilot/public_study.md) provides the time and accuracy comparison. Blank, verified study packets establish readiness to run the evaluation.
