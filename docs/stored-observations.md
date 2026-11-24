# Keep recorded evidence beside the source index

A CI job can index a revision once and attach original test, state or trace artifacts as they arrive. Each attachment has a content-derived ID, the role, size and SHA-256 of its original files, and an explicit attribution basis. A reviewer can subsequently query the SQLite file without the original checkout, q, a compiler or the parser.

```sh
./qatlas index --project rates --repo ./application --ref HEAD --store ./atlas.sqlite
./qatlas attach --project rates --repo ./application --ref HEAD --store ./atlas.sqlite \
  --report ./artifacts/test-results.json --coverage ./artifacts/coverage.json
./qatlas attach --project rates --repo ./application --ref HEAD --store ./atlas.sqlite --state ./artifacts/state.json
./qatlas attach --project rates --repo ./application --ref HEAD --store ./atlas.sqlite --trace ./artifacts/trace.json
./qatlas evidence .desk.reprice --project rates --store ./atlas.sqlite --revision FULL_COMMIT --format json
```

Each invocation attaches one observation category. Use `--junit FILE` for JUnit verdicts. Reattaching byte-identical inputs reuses the existing observations. Changed bytes constitute a separate attachment, even if the run ID or human-readable scenario name stayed the same. Each source snapshot identifies its analysis rules. When more than one set of rules is stored for a revision, supply the exact `--rules` fingerprint. Attachment attribution uses the installed rules, so index the revision with the installed Atlas version before attaching to that rules snapshot.

The `observations` section has its own total, page of results and attachment receipts. Exact lookups include recorded test IDs and labels, function names, scenario names, trace topics and correlation IDs. A process filter matches recorded process instances. A test report that omitted a process remains unscoped. Dirty or unbound coverage stays visible as a reported hit with unresolved implementation. File/commit-attributable hits link to a source blob and span. For runtime markers the attached source site is the producer's observation point. Matched IPC endpoints retain the two process IDs and both sequence numbers. Profiles retain their method, units and denominators. For scenario state, the details preserve captured values and the producer's input digest when available.

Source files, metadata and captured values can be sensitive. Keep the evidence store and original artifacts within the same access boundary as the application. Each attachment transaction commits as a unit. The raw artifact remains independently verifiable against its receipt.

## Which foreign key did this process follow?

Attach each original native capture while its Git revision is available. Analysts can then query the remote field or the function in a transferred, read-only store.

```sh
./qatlas attach --project risk --repo ./application --ref "$REV" --store atlas.sqlite \
  --lookup-observation artifacts/synthetic-intraday.json
./qatlas evidence fkPeopleA.desk --project risk --revision "$REV" --store atlas.sqlite
./qatlas evidence .fk.desk --project risk --revision "$REV" --store atlas.sqlite --process "$INSTANCE"
```

A field query includes only observation windows whose sampled values agreed with the captured key lookup. Searching by source selector or function also returns windows that had no foreign key or insufficient evidence. Each answer retains the run, q instance, role, schema digests, sampled and matching row counts, original artifact receipt, and exact selector position in the committed blob. Different window numbers can establish different remote fields in one process. Conflicting claims about one window, overlapping windows and incompatible workload or process metadata for one stream fail the attachment as a unit. An exact replay of an artifact is idempotent. Equivalent windows delivered in differently encoded artifacts retain both receipts. [Collector and interpretation](../examples/foreign_keys/README.md) · [Concurrent attach and detached lookup check](../examples/foreign_keys/check_store.py)

A trace containing timed q callbacks also keeps its observation windows. Query `.z.ts` to include disabled windows, or query the recorded handler name to inspect a particular callback. Use `--process` with a captured instance identifier to compare like workloads. A window records the requested milliseconds, observed entries, adjacent entry gaps, measured handler durations and their separate denominators. Entries retain their registration and body-source checks. A missing scheduler tick count stays unobserved. [Native light and busy callback comparison](../examples/timer_delivery/README.md)

A native stack attachment also records each source-matched adjacent caller and callee observed in that process. Search either function name to find its pairs and the number of snapshots containing each pair. The details retain both endpoint source locations, the requested and observed denominators, workload role, failed and missing attempts and original capture receipt. In the routing fixture, a reviewer queried the transferred store with only Python available after deleting both the build checkout and original database. Each of five base runs showed `.route.left` calling `.route.a` in five of ten observed snapshots. Five head runs showed `.route.b` in the same position. [Detached query check](../examples/stack_routes/check_store.py) · [Recorded results](../examples/stack_routes/detached.json)

To compare both revisions directly on a workstation that has the SQLite copy and Atlas, supply the project, both full commit IDs and the digest of the shared workload. The role is the collector’s declared process role. An indexed database may contain multiple independent process instances for that role.

```sh
python3 qatlas stack-routes --store desk.sqlite --project desk \
  --base "$BASE_COMMIT" --head "$HEAD_COMMIT" \
  --workload-sha256 "$WORKLOAD_SHA256" --role "route worker"
```

Each pair shows its share of observed snapshots in every matched run. Five comparable, distinct runs per revision are required for a difference. Captures with uncertain workload or role and mixed analyzer rules can withhold a comparison. If a revision has indexes from multiple analyzer versions, supply the full fingerprints with `--base-rules` and `--head-rules`. The query reads both revisions in one read-only SQLite transaction. RC1 stores retained individual frame counts. RC2 added positive adjacent pairs. For an RC2 capture without any positive pair the reader cannot establish that adjacency was recorded. New captures explicitly record their role and whether the writer examined the stacks for adjacent pairs.

## How much of this q run survived?

Search by run ID when a recorder was interrupted or its buffer filled. The ordinary evidence query searches for individual observations, such as a business topic. An empty buffer may have no observation rows at all. The coverage command reads the stored process summaries directly.

```sh
./qatlas trace-coverage bounded-crash --project booking --revision "$REV" --store atlas.sqlite
./qatlas trace-coverage bounded-crash --project booking --revision "$REV" --store atlas.sqlite \
  --process book@1 --format json
```

In the native booking example, the original crash manifest contained one checkpoint with two events. A later manifest listed the same checkpoint and also contained the restarted worker’s three events. The reader counts the original two once and shows both manifest receipts. The first worker has an unknown suffix. The second worker finished. If a run attempted three markers and dropped all three, the same command shows three attempts and zero recorded events. A checkpoint that attempted nothing shows zero for both.

The lookup checks matching process identity, recording conditions and every overlapping interval and byte receipt. Conflicting segments retain their separate claims and withhold a combined count. Older stored attachments without segment receipts retain their individual process totals. More than one such summary cannot establish a combined prefix. Supply the full analyzer fingerprint with `--rules` if the store contains several analyzers for the same revision. The JSON includes a page of raw segment receipts per process. Select another page with `--offset` and `--limit`. The coverage describes the collector’s counters and markers. A business outcome requires its own observation. [Original detached lookup](../examples/trace_coverage/baseline.json) · [Native and mixed-version receipt checks](../examples/trace_coverage/qualified.json)
