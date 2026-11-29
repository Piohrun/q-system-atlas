# Explore a system at a commit

`qatlas explore` reads a local Git tree and builds one HTML file. Open that file in a browser with JavaScript enabled. You can move from a declared process to a namespace, open a function, follow possible callers or callees, and inspect source lines. The page contains its data and browser assets. You can also consume the same model as JSON.

```sh
./qatlas explore --repo /path/to/project --ref main --html system.html --json system.json
./qatlas catalog "exposure" --repo /path/to/project --ref main --format json
./qatlas tour "Follow an intraday price" --repo /path/to/project --ref main --output price.tour
```

Use the search box for a function name, process, capability alias, path or table column. For example, search for a gateway process, select its namespace and function, and follow **Possible calls from here**. Source lines are available at each end. A function assigned to two processes appears in both hierarchies. **Unassigned files** holds functions without a matching declaration. Runtime-dependent applications, missing syntax and ambiguities have their own entries under **Analysis gaps**.

## Describe capabilities and walkthroughs

Add optional sections to the existing version-one `.qatlas.json` manifest. `capabilities` supplies symbol patterns. The `catalog` section holds manually authored descriptions, ownership, aliases and intended test IDs. A catalogue entry with no matching functions stays visible. Unknown test IDs remain authored links; a provided resQ report supplies observed status and per-test coverage where available.

```json
{
  "schema_version": 1,
  "processes": {"RDB": ["src/*.q"]},
  "capabilities": {"Intraday repricing": [".desk.reprice", ".desk.close"]},
  "catalog": {
    "Intraday repricing": {
      "description": "Update the stored intraday trade price.",
      "owner": "Market data engineering",
      "aliases": ["price update"],
      "tests": ["test_7aa662b8101a7975ce15eaca7e6a26cc"]
    }
  },
  "tours": {
    "Follow an intraday price": {
      "description": "Trace a price from its update to the end-of-day call.",
      "steps": [
        {"path": "src/pricing.q", "symbol": ".desk.reprice", "title": "Where prices change", "description": "Inspect the named table argument."},
        {"path": "src/close.q", "symbol": ".desk.close", "description": "Follow the possible call into repricing."}
      ]
    }
  }
}
```

Tour steps resolve a path and symbol against the selected commit. By default a step opens the definition line. Add a `site` selector to follow an expression inside the function. Copy its exact `kind` and `target` from the function’s `facts` in the explorer JSON. For example, a step explaining a named table update can include `"site": {"kind": "write-table-by-name", "target": ".feed.positions"}`. When the matching write moves, the step opens its new line. If the write disappears or a second matching write appears, the step reports that and lets the reader inspect the function and any candidate lines. CodeTour requires one matching line and column for each selected expression. A bundle offers a separate CodeTour download inside every fully resolved walkthrough. The explorer flags stale steps. CodeTour export refuses stale anchors so a walkthrough cannot silently point to another line. Put the exported document in the source repository's `.tours/` directory to use it with the CodeTour extension.

## Attach measurements

```sh
./qatlas explore --repo /path/to/project --ref HEAD \
  --report artifacts/test-results.json --coverage artifacts/coverage.json \
  --trace artifacts/trace.json --html system.html
```

The resQ importer checks run and revision metadata. Attributed function hits link to the corresponding file and symbol. The independent authored test association remains visible even with no capture. `--junit tests.xml` can supply declared test outcomes when those are all that are available. The source and coverage limitations are visible under **Analysis gaps**. With a trace attached, **Runtime** shows per-process sequence lanes, correlated sends and receives, observed counts and profiles. Static and recorded claims retain their own evidence scopes.

## Inspect a projection and its inputs

For `.book.proj:{[f;x] f[x]}[.cfg.init[]]`, q evaluates `.cfg.init[]` when the script creates the projection. Open `.book.proj` and expand **Inputs evaluated at projection construction** to find the source range of the bound input and any candidate implementation of `.cfg.init`. Opening that implementation reveals the reverse link to the projection. The later `f[x]` application has a separate finding in the projection body. Runtime values determine what `f` does.

Open **Column lineage** on a function containing `{select px from .book.tab} each xs` to inspect the query, its columns and the enclosing iterator. A nested literal can show several iterator steps. An uncalled lambda or an iterator expression awaiting more arguments supplies no evidence that its body ran. These findings describe potential operations. An empty input can prevent execution.

A function's **Possible calls from here** and its global writes include the bodies of the literal lambdas written inside it. q lambdas have no closures, so a name that is local to the enclosing function is a global inside the nested one, and Atlas resolves it that way. A lambda applied in place, iterated, or protected with `@[{..};x;handler]` or `.[{..};args;handler]` is read as part of the function. An error handler's sites carry **inside an error handler**. A lambda assigned to a local, passed as an argument or kept as a projection keeps its **nested function** gap, and each site in its body carries **inside a nested function**. A compound assignment such as `trade,:rows` or `count+:1` is a write to the global of that name unless the function assigns the name with a plain colon. Script startup findings stay narrower: a top-level statement lists only what it evaluates itself.

## Follow script dependencies

**Scripts** lists every committed `.q` path, its load sites and its potential loaders. Choose a file to see the exact command, line and byte column. Follow a candidate to inspect its own outgoing references, or follow an incoming site back to its source. Selecting the file path on a function opens the same view. The JSON export exposes this information in `scripts[].loads` and `scripts[].referenced_by`.

Atlas recognizes literal `\l` commands and applications of `system` with a literal load command. For a relative path, it lists every committed path with the same whole-component suffix. A file in the calling script’s directory gets no special priority. The process working directory, installation search directories, deployed files and changes made by earlier commands determine the actual result. A unique repository match is still a candidate. [KX on script loading and working directories](https://code.kx.com/q4m3/14_Introduction_to_kdb%2B/#1482-q-in-da-hood)

The explorer identifies computed load paths, environment expressions, absolute paths, parent traversal and possible directory/database loads separately. A fully computed `system` command is listed with an unknown operation. No deployment path mapping, script execution order or execution count is inferred. Paths in ordinary strings and comments produce no edges. Files withheld by the parser remain listed with their analysis status.


When a supplied report names a committed, readable test file, selecting the test opens that file’s source at the chosen revision. This also works for test DSL files whose function analysis was withheld. A complete standalone load before the first parser recovery location can still be followed from that file. No later recovered commands contribute dependencies.

**Analysis gaps** includes applications whose names have no eligible source definition in the chosen revision. An unmatched name can refer to externally deployed code, runtime-created bindings or indexed data. A separate finding identifies names whose indexed functions belong exclusively to other declared processes, and lists those declarations in the JSON export. An unlabelled source file leaves process compatibility open. Names under the documented q system namespaces carry a runtime-binding label when their implementation is absent from the project. [KX system namespaces](https://code.kx.com/q/basics/namespaces/)

### Named functions captured in projections

For `pair:{[a;b] a+b};fixed:pair[10;]`, q stores the current value of `pair` when creating `fixed`. The explorer shows that earlier declaration and the remaining argument `b`. If a later statement rebinds `pair`, invoking `fixed` still uses the captured lambda. A change to the captured declaration can affect the revision comparison for `fixed` even when its own source stayed the same. The extractor requires an earlier same-file lambda with explicit formal parameters, passive literal bound arguments, and an uninterrupted sequence of source evidence. Computed initializers, arbitrary intervening execution, other files and chained projections can leave the callable value unproved. [Native q example](../tests/fixtures/named_projection.q)

For `value each records`, the source finding names the runtime expression and the iterator. Runtime types determine whether `value` returns data, reads a name or evaluates code. The explorer also labels literal file or directory reads through `get` or `value` and writes through `set`. The reported path preserves the q source spelling. A relative path needs the executing process's working directory. Compressed target specifications and computed file symbols can remain unresolved. The direct root amendment ``@[`.;`name;:;newValue]`` identifies a possible replacement of the root binding `name`. An amendment to a dictionary passed as an argument depends on its runtime type. [KX get and set](https://code.kx.com/q/ref/get/) · [KX Amend At](https://code.kx.com/q/ref/amend/)

When a file directly assigns a table literal to a unique binding, Atlas labels an application of that binding as a possible table index and records the declaration's source coordinates. The general application finding remains available because another script or a runtime callback could replace the table before the call.

### Conditional callbacks and qSQL operators

Searching for a callback assigned by a top-level `if` opens its conditional assignment. The view shows the guard text, line, script and findings inside the candidate body. Nested `if` guards must all permit the assignment. Two alternative definitions of the same callback keep separate source anchors. Opening its script or the analysis gaps view also exposes these assignments. A file-and-name test hit cannot distinguish a default body from a guarded replacement in the same script. Other runtime installers and computed names can remain outside this inventory.

Within a template qSQL filter, projection or grouping expression, an unqualified operator such as `calc[price;2]` can refer to a column, a local or a binding in the invocation namespace. Atlas links a matching same-file declaration as a candidate, records the unresolved lookup, and distinguishes explicitly open projection slots. The source table expression itself is evaluated before column lookup. The native fixture exercises all three lookup outcomes and an explicitly qualified target. [Native scope checks](../tests/fixtures/qsql_scope.q)

## Maintain the guide during a code review

The ordinary two-revision review includes **Capabilities and walkthroughs to review**. In the system demo, step 1 of “Follow an intraday price” still points to `.desk.reprice`, but the q expression it explains changed. Open the step to read its authored instruction and follow the base and head links to the source. The engineer decides whether the explanation still holds.

A step that moves to another line after a comment edit keeps its anchor. A changed q syntax tree, different implementation captured by a named projection, missing file, parse exclusion, repeated definition or newly introduced runtime reassignment can require a second look. Two steps pointing to the same source retain both ordinals. The check does not interpret the wording or follow arbitrary transitive calls.

A capability can gain or lose indexed functions even when the guide is untouched, for example when a new function matches an existing wildcard. The review shows the members on their respective sides. Edits to the stated owner, configured tests, aliases, patterns, tour sequence and prose have their own before/after declarations. The JSON retains the manifest Git blob IDs, JSON Pointers, and the source blobs and lines for changed memberships. An omitted function may reflect an indexing limitation. A declared test name can be checked against a separate test report. [Guide maintenance exercise](../examples/pilot/upkeep.md)

An indexed walkthrough remains available through `qatlas evidence` by its exact title. Each step retains its instruction, zero-based manifest pointer and resolution status at the indexed revision. A resolved expression also carries its q source line, UTF-8 byte column, Git blob and source excerpt.

A named function can return a dictionary whose keys are consumed elsewhere. Open **Returned dictionary keys and possible caller uses** to follow a key to its positional value expression, the possible caller’s assignment and its literal first-index lookup. Alternative returns and ambiguous bindings carry their own evidence. [Worked public and native q cases](../examples/return_keys/README.md)

## Browse a large change by ownership

In a two-revision bundle, open **Changes** to filter by q path, symbol, kind, status, process or capability. Both revisions contribute their own ownership labels. A removed function can be found by its old name or former team, and an unreadable or malformed counterpart remains explicitly uncertain. Timer edits, startup changes and comment-only files also appear. The source links open the corresponding old or new location, and Back restores the page and filters. The identical inventory is available in `data/system.json` under `change_inventory`. [Worked example and reproducible qualification](../examples/change_navigator/README.md)
