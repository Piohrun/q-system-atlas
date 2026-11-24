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
