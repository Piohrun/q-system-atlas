# Export q source lineage to OpenLineage

An engineer can trace a named output field to its q inputs and open the exact source statement. For example, the export identifies the two fields that contribute to `.risk.exposures.gross`. Atlas reads a committed Git tree and emits one design-time OpenLineage JobEvent for each eligible statement in each declared process. The job's documentation facet records the revision, source range, q function, operation, analyzer fingerprint and unresolved details. A collector or q runtime is optional. The CLI writes files or stdout and never submits events.

From a Git checkout of Atlas, try the bundled [synthetic example](../examples/openlineage/flows.q).

```sh
./qatlas openlineage --repo . --ref HEAD --path examples/openlineage/flows.q \
  --namespace urn:example:q-atlas:risk --event-time 2000-01-01T00:00:00Z \
  --output events.jsonl --report coverage.json
```

For an application checkout, change `--repo`, `--ref` and the project namespace. Omit `--path` to examine the whole revision. Supply a design-time timestamp explicitly. The same committed input, analyzer build, namespace, timestamp and selection produce identical bytes. Coverage includes the event stream's SHA-256, examined and omitted site counts, per-site reasons and source diagnostics. Check the digest when exchanging report and events as a pair. The default bound is 10,000 examined process/file sites. Exceeding `--max-events` fails before emitting any events.

## Reading the synthetic example

| Site | Exported relationship |
| --- | --- |
| Grouped select | The named output `.risk.exposures.gross` uses `.feed.trade.px` and `.feed.trade.size`. The output key `desk` gets its value from the source `desk` field. The filter on `active` and grouping on `desk` affect the output dataset. |
| Equi-join | The result `.risk.joined` depends on the two source datasets. The two `sym` keys influence membership. Output field ownership requires the input schemas. |
| Functional update | The qualified symbol target makes `.feed.trade` both input and output. Its new `gross` field reads `px` and `size`. |
| Dynamic query | The supplied table and projection have no stable dataset names. The coverage report records the omitted site. |

The resulting stream has three jobs, three column-lineage facets and three named output-field mappings. Running the synthetic file in q confirmed gross values of 20 and 120 for the two retained desks, three equi-join rows, and gross values of 20, 60 and 120 after invoking the update function. These runtime checks verify this fixture only. No runtime observation is encoded in a JobEvent.

## Read field relationships from Marquez

With Marquez 0.51.1, use the dataset **versions list** at `GET /api/v1/namespaces/{namespace}/datasets/{dataset}/versions`. URL-encode the namespace and dataset path parameters. Inspect `facets.columnLineage.fields` on the returned versions for named dependencies and `facets.columnLineage.dataset` for membership effects. In two fresh installations the ordinary three-job stream returned the complete field facets for all three outputs, including the `px` and `size` inputs to `gross`. The job detail retained the source citation. The dataset graph showed the three jobs and four datasets. The stock field graph had zero edges, including in a separate trial that registered seven schema fields measured in q. [Reproduction and API responses](../examples/openlineage/marquez/README.md)

Use a project URI such as `https://atlas.example.invalid/market` and add `--scope-encoding base64url` for this backend. It keeps file paths such as `src/flows.q` and `src_2Fflows.q` distinct after ingestion. The default percent encoding retains existing Atlas IDs. Selecting base64url assigns new job and dataset namespaces to **every** scope in that collection. Raw scope text, Git revision and coordinates remain in job documentation. The complete encoded namespace must fit 1,024 characters. The caller-supplied URI may contain ASCII letters, digits, colon, slash, at sign, plus, dot, underscore and hyphen. The multi-colon URN in the CLI example also worked for the versions list with base64url. Marquez’s dataset graph lookup returned HTTP 404 for that URN. [Measured scope identities and routes](../examples/openlineage/marquez/observed.json)

## Scope and omissions

* Each dataset identity is a q binding within a project, immutable Git revision and declared process. An undeclared process uses a file-specific scope. Shared files produce independent scopes per process. A cross-revision name change, physical database path, PID, service endpoint or cross-process publication requires separate evidence.
* `DIRECT` links carry named value expressions. Dataset-wide `INDIRECT` links distinguish filtering, grouping and joining. An omitted field may be a constant, an implicit projection, a local-variable ambiguity, a computed expression or an unavailable schema. The exporter retains source limitations in the job documentation and coverage report. Record payloads and dropped columns supply no new output field mapping.
* Anonymous returns, invocation-dependent unqualified symbol targets and version-dependent in-place writes produce no named output. Assigned `exec` and functional `?` results can be non-tabular. The exporter preserves their named inputs and withholds their result datasets. Fully unnamed sites appear only in coverage. Unrecognized syntax has the same coverage as the underlying [q lineage analysis](lineage.md).
* Statement jobs describe potential effects. A source operation can appear in a branch that never ran. The supplied `eventTime` identifies the metadata event. Job evidence can contain q expression text, qualified names, source paths and process names. Keep the files within the intended source audience.

## Reproduce schema validation offline

The exporter uses the Python standard library. For a separate development check, stage the pinned upstream OpenLineage checkout and a Python environment with `jsonschema` 4.x and `referencing`. The checker verifies the base schema and both facet files by SHA-256, resolves references exclusively from those files, validates each JobEvent and validates each concrete emitted facet independently. The optional `--require-fields` flag catches an unexpectedly empty example. [Upstream pinned schemas](https://github.com/OpenLineage/OpenLineage/tree/eeb493c36e7e65cf33843a80df1029c5f2fd5c1e/spec)

```sh
python examples/openlineage/validate.py /staged/OpenLineage events.jsonl --require-fields
```

At TorQ revision `e901a32`, 659 recognized sites yielded 321 JobEvents, 33 column-lineage facets and eight named output-field mappings. The other 338 sites lacked a stable input and output identity. All 659 sites carried at least one limitation, and the snapshot had 42 source diagnostics. The entire stream passed the pinned schema checks with networking disabled. For example, the update to `.clients.clients` exposes the dependency of `hits` on its prior value and the indirect role of the `w` predicate. This experiment measured source coverage and format compatibility. [TorQ handler at this revision](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/handlers/trackclients.q#L26)
