# Q System Atlas

Q System Atlas helps a q engineer review a change across two Git commits. It locates changed functions, shows which named tables and columns they might write, finds possible callers and links the results to source lines. You can attach resQ test evidence and measured values from a replay. The CLI emits text, JSON for automation and a standalone HTML report for people.

## Try the repricing review

From this repository, run:

```sh
./qatlas demo --html review.html
```

Open `review.html` in a browser. In the demo, one backtick lets `.desk.reprice` update a named table. The row-count test passed on both revisions. A separate state probe saw stored prices change from `[10, 20]` to `[20, 40]`. resQ also reported that the suite modified globals. Follow the changed line, the table's other reader and the test that executed the function. The sample state and resQ artifacts were captured in independent clean checkouts of the two exact demo commits. [Capture details](examples/evidence/README.md)

The demo uses Python and Git to reconstruct the two revisions and then calls the regular review engine. It replays the captured test evidence locally. Use `./qatlas demo --keep-repo /new/path/example --json review.json` to keep the example repository and inspect the machine-readable review.

## Prerequisites and offline use

On Linux, provide Python 3.10 or newer, Git (2.29 or newer for the demo), a C11 compiler named `cc`, and the Tree-sitter CLI. The tested parser CLI is **0.26.11**. It must support `parse --lib-path ... --lang-name q --xml`. The pinned C grammar and its license notices ship in this repository. Each invocation builds the grammar in a temporary directory and parses each distinct q blob once across the two revisions. Atlas uses only Python's standard library. It does not execute the source it indexes.

Copy the repository and pre-stage the above system tools using your organization's normal software distribution. No package downloads, API keys, model binaries, native q runtime or hosted services are required to build the parser, index sources or read a report. Native q and resQ are needed only when producing new runtime artifacts in your existing test jobs.

## Review a project

```sh
./qatlas review --repo /path/to/project --base main --head feature/reprice \
  --html review.html --json review.json

./qatlas table trade.px --repo /path/to/project --ref feature/reprice
```

The first command compares the exact trees the refs identify. Supply a merge-base commit yourself for a branch-only PR comparison. The second finds recognized reads, filter/group dependencies and writes at a table or column. It also reports parser gaps. Both accept `--format json` for machine consumers. Review and demo additionally accept `--format html` for HTML on stdout. Output directories must already exist.

### Attach test and state evidence

Supply a report, and optionally coverage and a scenario capture, independently for each side. For example:

```sh
./qatlas review --repo /path/to/project --base main --head HEAD \
  --head-report artifacts/test-results.json --head-coverage artifacts/coverage.json \
  --head-state artifacts/state.json --html review.html
```

Atlas reads public resQ report and coverage schema version 2. It checks revision metadata where available and matches report and coverage run IDs. A missing revision becomes an explicit user assignment. A dirty run is labelled. Test-to-function links come from attributed function hits, including the source path. The report preserves test IDs, suite diagnostics, truncated contexts and missing coverage. Jenkins can already archive the generated HTML and JSON beside the resQ artifacts.

The optional state artifact is Atlas JSON v1. Each observation names a scenario and function, gives the repository-relative file path and SHA-256 of its exact source bytes, and contains an object of named JSON measurements. Atlas refuses observations for a mismatched source blob or missing definition. The caller supplies the scenario and its measurements. A matching blob verifies the source file only. It does not verify the rest of the replay environment. [Example observation](examples/evidence/head/state.json)

### Use the team's names

Commit an optional `.qatlas.json` at the root of the indexed project. Atlas reads the manifest separately at each revision. Process patterns match repository-relative file paths. Capability patterns match qualified q function names. Patterns use case-sensitive Python `fnmatch` semantics, where `*` may match slashes. Membership can overlap.

```json
{
  "schema_version": 1,
  "processes": {"Intraday RDB": ["src/*.q", "risk/*.q"]},
  "capabilities": {"Intraday repricing": [".desk.reprice", ".desk.close"]}
}
```

An omitted manifest leaves the labels empty. A process label is a team declaration. Actual deployment, load order and message delivery require independent evidence.

## Reading the evidence

- **Source changes.** The parser inventories top-level named lambda definitions. Functions are compared by repository path and qualified name. An edit to the literal lambda text, including formatting, can mark a function modified. Added and removed effects compare recognized fact kinds and targets, with repeated sites counted. Source locations moving on their own do not add an effect. File moves appear as removal and addition.
- **Table access.** A literal symbol in a supported write such as ``update ... from `trade`` identifies a named target. A variable supplied to the update can contain a table or a symbol. The report leaves the target dependent on that binding. Simple qSQL fields, filters, groups and selected functional dictionaries are supported. Column inputs are candidates when a schema is unavailable.
- **Applications and lookup.** Atlas distinguishes selected same-file direct calls, projections and references. Cross-file source applications are possible callers. A parameter can also be a vector or dictionary. Candidate links are scoped by declared processes when both sides have labels. Computed targets, nested scopes and IPC peers can remain unresolved.
- **Gaps.** Each tracked regular UTF-8 `.q` file up to 4 MiB is eligible. Symbolic links, binary text and parse recovery produce diagnostics. A definition missing behind a parse error has uncertain status. Changes to top-level executable statements outside named lambda bodies are flagged for source review. Arbitrary dynamic evaluation, physical process topology, generic column lineage and semantic equivalence are outside this release.
- **Observations.** A test pass and an attributed hit apply to that run. Side-by-side scenario values describe only the supplied measurements. The demo’s row-count test and stored-price probe answer different questions.

## Development

```sh
python3 -m unittest discover -s tests -v
```

Git traversal, symbol extraction, revision comparison, evidence import and rendering are separate modules under `atlas/`. Golden demo captures live under `examples/`. Generated reports contain local styles and source excerpts, so handle them like the indexed code. The root license is MIT. Upstream grammar source and Tree-sitter headers retain their own notices under `vendor/q-grammar/`. [Upstream pin](vendor/q-grammar/UPSTREAM)
