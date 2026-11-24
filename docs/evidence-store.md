# Carry a revision's evidence into an offline review

An engineer can index two commits on the build agent, copy one SQLite file to another workstation and look up a function, table or business capability there. Every answer names the project, exact revision and analyzer rules that produced it. A possible call with two compatible definitions retains both targets. This workflow is optional. The existing review and bundle commands read their usual source and artifact inputs directly.

## Index and query

```sh
./qatlas index --project rates/desk --repo /repos/trading \
  --ref release-base --ref release-head --store /exports/atlas.sqlite
./qatlas evidence .risk.exposure --project rates/desk --revision "$HEAD_SHA" \
  --store /exports/atlas.sqlite --process rdb --format json
./qatlas evidence 'margin' --search --project rates/desk --revision "$HEAD_SHA" \
  --store /exports/atlas.sqlite
```

Use a project ID your team can keep across revisions. The first command prints each full Git revision, analyzer rule digest and snapshot ID. Use that revision for `HEAD_SHA` in subsequent lookups. An ambiguous branch/tag spelling requires a full ref such as `refs/heads/release-head`. Build the index with the normal offline indexing tools. Reading the completed database requires only Atlas and Python's standard SQLite support. Copy the database after writers finish, or use SQLite’s backup API to take a consistent copy during indexing. A read-only analyst can run the query in any directory with Git, q and Tree-sitter absent from PATH.

Each `index` invocation commits all requested source snapshots in one transaction. Concurrent writers targeting the same file serialize and reuse existing snapshots. Re-indexing the same project/revision/rules preserves its identities and independently attached observations. Different analyzer rule digests retain separate snapshots. If a revision has more than one, `evidence` lists the available digests and requires `--rules SHA256`. A failed first index can leave a valid empty store. A failed update contributes zero new revision rows.

Use `--cache FILE` on `index` to reuse the usual parse cache. The cache and store require separate paths. The writer recognizes the evidence-store schema and refuses unrelated files or an unrelated existing cache. The reader opens SQLite read-only, checks its core schema and integrity and runs the whole lookup against one read transaction.

## Read a result

| Result section | What it contains |
| --- | --- |
| Entities | Stable, project-scoped IDs for files, functions, table bindings/fields, guarded bindings, processes, capabilities, walkthroughs, tests, services, storage and IPC aliases. Separate definitions with the same q name retain their file and process identity. |
| Files | Repository path, Git blob ID, available source SHA-256 and parsing status. The manifest's blob ID identifies its committed contents. |
| Sites | A source-derived fact or authored declaration, its owning entity, rule, target, scope, blob and location. Source extracts use one-based UTF-8 byte columns. Absolute byte offsets use a zero-based half-open interval when both endpoints are available. A point-only fact keeps an absent endpoint. A manifest declaration uses a JSON Pointer. |
| Relationships | Directed source/target IDs and names, the role, evidence class and the supporting site ID. Candidate call targets, possible loads and query input/destination bindings remain individually inspectable. |
| Observations | Independently attached run/artifact evidence with its own provenance. An empty section means the lookup found no matching rows in the store. |

Query an exact entity name, file path, entity ID, site ID, relationship ID or exact case-folded authored capability alias. `--search` matches a literal case-folded substring in authored capability names, aliases and descriptions. The returned relationships link the matching authored entries to their precise entities. Observations use their exact target. `--process` restricts the selected context. Each section reports its total and includes up to `--limit` rows from `--offset`. The default limit is 100 and the maximum is 1,000.

The JSON renderer sorts keys and rows and includes no local repository path or wall-clock indexing timestamp. The SQLite file keeps the excerpts, q expressions, authored descriptions and attached artifact evidence needed for these lookups. Use `qatlas bundle` when a reviewer needs a browsable copy of the full source. [Source browser](source.md)

## Verified examples

Run the portable example in a fresh directory. It creates two synthetic revisions, indexes them, copies the SQLite file, removes the fixture checkout and runs two byte-identical capability lookups with an empty executable PATH. Open `capability.json` to follow the authored “price update” alias to `.desk.reprice`.

```sh
python examples/evidence_store/portable.py --out /tmp/atlas-portable
```

The automated synthetic fixture gives an RDB caller two compatible definitions and an HDB a third definition of the same name. A process-scoped lookup returns the two RDB candidate edges and the exact UTF-8 byte span of the caller expression. Querying an authored capability alias links both its function and intended test. Additional checks cover a failing multi-revision update, conflicting analyzer versions and concurrent writers creating a store at the same path. The read-only test moves a copy into a separate directory, empties PATH and confirms two lookups produce identical JSON without changing the database bytes.

On the public TorQ revision below, a lookup for `.clients.hit` returned the definition and ten further sites in `code/handlers/trackclients.q`, including its qSQL update. The result included three relationships and no observations. This source-only lookup succeeded with networking disabled and no Git, compiler, q or parser on PATH. [TorQ handler at the indexed revision](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/handlers/trackclients.q#L26)

The 1,024-file qualification built a two-revision portable store, removed a disposable source checkout, and verified a changed predicate on each side, a paginated capability, a walkthrough and two absent results. [Portable lookup timings and hashes](../examples/store_scale/README.md)
