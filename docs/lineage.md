# Follow a q field through the system

A developer changes how a desk computes gross exposure. The query below produces three different dependencies. Price and quantity provide the amount, symbol determines the group, and size controls which rows reach the sum.

```q
.desk.exposure:select gross:sum px*qty by desk:sym from .feed.trade where size>10
```

```sh
./qatlas lineage .feed.trade.px --repo /path/to/project --ref HEAD
./qatlas lineage .desk.exposure.gross --direction upstream --repo /path/to/project
./qatlas lineage .feed.trade.px --direction downstream --format html --repo /path/to/project > lineage.html
```

The first command finds the query and shows its other inputs alongside price. The second traces from the named output field to `.feed.trade.px` and `.feed.trade.qty`. The third follows possible consumers of price. All three read committed Git blobs. Omit the target to browse all recognized operations. Use `--format json` for an agent or CI script.

## Reading an operation

Every operation identifies its Git path, one-based source line and UTF-8 byte column. The end position is exclusive. The JSON supplies a span and the original q expression for each field claim. A field has one of these roles.

| Role | How to interpret it |
| --- | --- |
| `value` | The expression produces an output. An alias names that output. Constants can produce an output with no source columns. |
| `group` | The input partitions rows. A named grouping expression also produces an output key. |
| `filter` | The input can change which rows reach the result. |
| `join-key` | The field participates in matching rows across named inputs. |
| `drop` | A delete mentions this field as a removal target. |

`destination.kind` distinguishes a named table write, a named binding receiving a result, a function return, a local binding, or an intermediate expression. For example, `{[] select px from trade}` produces a return, and `{[] .cache.marks:select px from trade}` assigns a named binding. An update using a literal table-name symbol writes that table if it executes successfully. Updating an inline table value produces a value. An argument or global binding can contain either a table value or a name symbol, so its mutation effect is binding-dependent. Writes to named q tables can be in memory.

A table-name symbol without a leading dot carries `resolution: "invocation-namespace"`. Calling the same function once from root and once from `.desk` can update two different tables when it uses the symbol named `trade`. Direct lookup keeps the spelling and source site. A directional walk stops at that symbol. A fully qualified symbol named `.desk.trade` identifies its namespace and can connect across operations.

For template qSQL, source-level names are column candidates. Schema, namespace lookup and runtime locals determine which names resolve. For functional qSQL, a symbol in a parse-tree operand denotes a column, while an enlisted literal symbol can be data. A supported arithmetic expression can have several inputs. Arbitrary q functions, computed dictionaries, dynamic sources, implicit columns and join output ownership carry an explicit limitation or no per-field mapping. A projection that contains a function Atlas cannot interpret retains its expression and location.

## Walking between operations

A directional lookup follows named assignments, named-table writes and named output fields, plus a function's final or explicit return as an endpoint. Edges include the operation that introduced them and the number of hops from the seed. Filter and join-key edges lead to the result as a whole. A table-level trace can follow a source and destination even when their field layout is unknown.

Queries in two files can connect when their declared process labels overlap. Without a label, the walk stays inside the file. A branch stops at multiple recognized producers of the same output and reports the alternatives. Runtime routing, source load order, conditional execution, updates through computed names and other writers can change the actual path. The walk does not infer a network hop across two processes with a same-named table. Cycles have finite output because each scoped endpoint is expanded once.

The directional report also includes source operations that directly mention the seed but have an unresolved continuation. The direct lookup includes function and destination names, input bindings, candidate source columns and known result fields. A top-level query is attributed to its source path. Nesting inside a named function retains that function as owner. Queries inside an immediately applied literal iterator carry the enclosing operators, outermost first. A query evaluated while constructing a named projection has a top-level execution context and names the projection it contributes to. Local temporaries, deferred lambdas and dynamic evaluation can bound the inter-operation trace.

### Follow a function-local result

```q
.demo.fees:{[]
  batch:select gross:px*qty from .demo.trades where live;
  scaled:select fee:gross*2 from batch;
  select total:sum fee from scaled}
```

For `./qatlas lineage .demo.fees.total --direction upstream`, the first hop identifies the local `scaled.fee` that supplied the sum. The second identifies `batch.gross`. The third gives the named input fields `.demo.trades.px` and `.demo.trades.qty`. Live rows are selected by the separate `filter` dependency. Each local identity includes its function, path, assignment line and byte column. A later assignment to the same name has a distinct identity. The q fixture observes a total of 40, and independently checks two same-named temporaries, an overwrite and two alternative branch outcomes. [Executable fixture](../tests/fixtures/local_lineage.q)

The rule requires adjacent, direct template selects in a named function. A field hop also requires the producer to name the output explicitly. Branches, intervening statements, nested lambdas, unsupported operators and computed table sources can end the walk. A global value or argument with a similar field name cannot supply the missing proof. On the pinned TorQ revision it connects the two assignments to `xinvalidpairs` at lines 35 and 36. The first selects possible invalid combinations from the configuration table. The next filters that local result. Atlas shows the table-level path and retains uncertainty about the iterator inside the projection. Those rules found one such pair in TorQ and none in the pinned KX and Finance samples. [TorQ source](https://github.com/DataIntellectTech/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/common/checkinputs.q#L33)

### Check which output field actually exists

For `select px,avg px,px from t`, q names the three outputs `px`, `px1` and `px2`. A query spelling the second field `px1` explicitly can produce two columns with that same name. Atlas shows both positions and withholds the ambiguous field edge. The virtual row index `i` yields the implicit output name `x`; it adds no stored input field. Dotted temporal or foreign-key references can have a known result label even while their source interpretation needs a schema. [KX query naming and resolution](https://code.kx.com/q/basics/qsql/)

A single unaliased `exec px from t` returns the value of the projection. The field trace connects `t.px` to the result as a whole. In contrast, `exec p:px from t` returns a dictionary with key `p`. A grouped exec keeps its inner labels and avoids treating them as top-level fields of the returned dictionary. For a known projection/group name conflict, Atlas retains the query location and explains the rejection on the tested native q. Other recognized constructs in the file are reported separately. The source inventory alone cannot certify that q loaded the complete file. [Native return-shape and mutation checks](../tests/fixtures/qsql_labels.q) · [566-case experiment](../examples/qsql_outputs/README.md)

## Recognized syntax

- Template `select`, `exec`, `update` and `delete`, including expression aliases, grouping and predicates.
- Functional `?` with four through six complete arguments and `!` with four, including literal projection dictionaries, filter lists, selected arithmetic or aggregate parse trees, simple exec and literal delete fields. Row limits and sorting are indicated. Constructed query fragments and overloaded three-argument forms need runtime context. [KX functional qSQL](https://code.kx.com/q/basics/funsql/)
- Selected `aj`, `ej`, keyed and union joins, including literal common key lists when present. For `aj`, `lj` and `pj` families where supported, a literal left table-name can be updated in place on newer q versions. Atlas retains that version dependency. [KX as-of joins](https://code.kx.com/q/ref/aj/) · [KX left joins](https://code.kx.com/q/ref/lj/) · [KX plus join](https://code.kx.com/q/ref/pj/)
- `insert` and `upsert` record the target and supplied records. Source expressions do not establish record layout. [KX insert](https://code.kx.com/q/ref/insert/) · [KX upsert](https://code.kx.com/q/ref/upsert/)

The static analyzer separately reports computed operations such as `eval`, `value`, trap/amend and unknown IPC peers. Repeated definitions, malformed source and skipped files appear in snapshot diagnostics. A clean parse can still contain unsupported semantics.

## What was exercised

The optional native oracle defines a small trade table and executes equivalent template and functional queries, a value update, a named-table update, two global modifications, trapped value and a namespace-dependent table update. It exits nonzero if the observed results change.

```sh
python3 -m unittest discover -s tests -p test_lineage.py
q tests/fixtures/lineage.q -q < /dev/null
```

The grammar patch is reproducible from the upstream revision and local diff in `vendor/q-grammar/UPSTREAM`. With the patched parser, all 256 upstream grammar cases passed. On TorQ commit `e901a32e044f14b7d3b3a6a117119ed8c6b36f99`, 218 of 218 tracked q files parsed without recovery, compared with 206 using the original parser. The integrated Atlas index retained 1,166 named function records, found 659 lineage operations including 24 top-level operations, and emitted 42 source diagnostics. Of those 659 operations, 607 had at least one explicit limitation. On kdb+tick commit `85c08ff192b0a103b323246c7300a37919be6159`, all three files parsed, with 14 named function records and one query operation. These counts measure coverage on those revisions. No public corpus program was loaded in q. [TorQ revision](https://github.com/AquaQAnalytics/TorQ/tree/e901a32e044f14b7d3b3a6a117119ed8c6b36f99) · [kdb+tick revision](https://github.com/KxSystems/kdb-tick/tree/85c08ff192b0a103b323246c7300a37919be6159)

A q name can include underscores, including in namespaces, tables, columns and function parameters. In a template query, a parameter such as `floor_px` can also name a column added to the input schema. Atlas marks this operand unresolved and omits its field edge. The native fixture runs the same query before and after adding the conflicting column, and exercises a two-key equi join. [q naming rules](https://code.kx.com/q/basics/syntax/#names-and-namespaces) · [Executable fixture](../tests/fixtures/q_names.q)

The mutation confidence matrix compares possible source targets with actual table changes and q returns for named and by-value inputs. [Native write matrix](write-matrix.md)

Use a literal q file operand as the exact lineage target to find candidate readers and writers, for example ``'`:book'``. The result includes source citations for q object operations and raw text or byte I/O. A supplied table literal is visible, including directory-form `set` that can splay a compatible table. Filesystem identity, execution and resulting object type require independent observations. Atlas keeps these sites outside cross-process lineage walks. [Literal q storage operations and fresh-reader evidence](../examples/disk_storage/README.md)

### Following a column through a join

Consider `select cost:px*lots from (orders lj prices) where px>25`. If the source declares `px` on both tables and `lots` only on `orders`, both `cost` and the filter can depend on either `px` column. A matched price row supplies its `px`. An unmatched row keeps the order’s `px`. The `lots` input comes from the order. A synthetic q execution in the acceptance fixture returns a cost of 160 from a matched price of 80 and an order size of 2. [Fixture and native checks](../examples/acceptance_joins/queries.q) · [KX left join reference](https://code.kx.com/q/ref/lj/)

Atlas derives these candidates when it can identify two unique, complete named table literals in the same script with compatible declared join keys. The report cites both declarations. These candidates assume the join succeeds with the displayed shapes. A second declaration, computed keys, an unknown operand, incompatible declared key types or runtime rebinding can prevent confirmation. The output retains the raw join when field mapping is unavailable. A wide join lists up to 128 declared fields, prioritizes fields referenced by its enclosing query, and states the omitted count.

`aj` and `ajf` report the left boundary time. For `aj0` and `ajf0`, a matched row contributes the right time and an unmatched row keeps the left time. Atlas distinguishes equality keys from the final as-of key. The fill variants also preserve a left value when its matched right value is null. `ej` requires table values. Passing a literal table-name symbol yields a type error on the tested q 4.1 runtime, and Atlas withholds result and field edges for that expression. Literal left symbols in supported as-of and left joins remain version-dependent in-place candidates. [KX as-of join reference](https://code.kx.com/q/ref/aj/) · [KX equi join reference](https://code.kx.com/q/ref/ej/) · [Native edge cases](../examples/acceptance_joins/native_edges.q)

Explorer, the lineage CLI and the stored query evidence expose the candidates. A candidate field hop in a lineage walk includes the applicable row condition. A change to a contributing declaration can change a reviewed query’s field sources even if its expression is unchanged. The OpenLineage export omits these conditional field mappings.

### Join and predicate acceptance evidence

Eighteen agent-authored questions were frozen before checking Atlas answers. Fifteen use an original synthetic script validated by q. Three use immutable TorQ and KX source locations. The first run on `c1c835c` answered ten, explicitly left seven unresolved and incorrectly presented a symbol operand to `ej` as a successful field read. It claimed zero false named writes. The corrected analyzer answers all eighteen when the frozen cases are rerun as regressions. The same corpus measures the fix and does not provide an independent accuracy estimate. [Frozen questions and native outputs](../examples/acceptance_joins/expected.json) · [Preserved first run](../examples/acceptance_joins/first-run.json) · [Versioned regression and native controls](../examples/acceptance_joins/regression.json)

```sh
python3 examples/acceptance_joins/check.py --torq /staged/TorQ.git \
  --kx-samples /staged/kdb --require-correct
```

Pass `--atlas /path/to/other/qatlas` to grade a different build. Pass `--native-q /path/to/q` to rerun the synthetic oracle. Both public repositories are inspected only as Git objects.

### Dotted selectors and namespace operands

In `select minute:ts.minute from .dz.rows`, the value can come from the timestamp column `ts`. A table with both `ts` and a physical column named `ts.minute` still returns the minute of `ts` on the tested q. With only the physical dotted column, the same projection raises an error. Column removal uses different q semantics. In `delete ts.minute from t`, q removes the physical column with that exact name. [Native controls](../examples/acceptance_dotted/native_edges.q) · [KX qSQL templates](https://code.kx.com/q/basics/qsql/)

Atlas reports the lexical base and the ordered suffix. For `trader.hub.region`, the first input can be `trader`, followed by the lookup `hub.region`. The fixture reaches a region by traversing two keyed tables. A suffix alone cannot identify a remote table. A same-file table literal can show where the source declares the base. The live column type and foreign-key or linked-table metadata determine the traversal. If the base is absent, lookup can resolve outside the table or fail. A function-local `clock` by itself failed to resolve `clock.minute` in the native fixture. Adding a global timestamp vector resolved the same expression. [Synthetic source](../examples/acceptance_dotted/queries.q) · [KX linking columns](https://code.kx.com/q/kb/linking-columns/)

An absolute name such as `.dz.rate` identifies a namespace operand. Applying `.dz.scale qty` also records the argument field candidate and links a unique same-file function declaration when available. Runtime bindings can be functions or indexable values. Use `qatlas lineage .dz.rows.ts` to find uses of a candidate base field and `qatlas lineage .dz.rate` to find the namespace operand. JSON preserves the original selector and byte span. A directional field hop states its dependence on the live schema. The OpenLineage export omits this conditional field mapping.

A timed template select or exec, such as the pinned KX sample’s `6 xbar time.minute`, retains its timing command, source and candidate reads. A literal zero repetition count suppresses those reads. For other counts Atlas reports potential evaluation. The timing expression alone cannot establish an execution count or stored query result. [KX source](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/taq/adj.q#L20)

Thirteen new agent-authored questions were frozen before checking Atlas. Eleven target native-verified synthetic cases and two inspect pinned public source. The first run at `8d3ddc7` answered two, explicitly left ten unresolved and incorrectly reported `.dz.rows.ts.minute` as a physical value input to functional qSQL. The corrected analyzer answered all thirteen of the same questions when rerun as regressions. The retained report also records the nine additional native edge controls and the offline store checks. [Regression evidence](../examples/acceptance_dotted/regression.json) [Frozen questions and 16 native observations](../examples/acceptance_dotted/expected.json) · [First answers](../examples/acceptance_dotted/first-run.json)

```sh
python3 examples/acceptance_dotted/check.py --kx-samples /staged/kdb --require-correct
```

Pass `--atlas /path/to/build/qatlas` to score another build. Pass `--native-q /path/to/q` to rerun the synthetic data controls. The public code is inspected as Git blobs.


### Observe a foreign-key traversal during one call

Use `qatlas lineage .fk.desk --repo /path/to/commit --lookup-observation capture.json` to examine a measured traversal alongside its source. The report identifies the q instance, observation window, source selector, remote field, join keys and number of matching sampled rows. You can also look up the remote field directly. In the two-process fixture, the same selector and function body reach different desk tables after re-enumeration. A changed schema, an incomplete key lookup or disagreement between returned and independently looked-up values withholds the remote field for that window. [Recorded evidence and reproduction](../examples/foreign_keys/README.md)


### Amend and indexed assignment

For a changed `@`, `.` or indexed assignment, the lineage command and function review show the operand, selector, supplied value and surrounding guards. A literal column on a qualified table binding links to an earlier same-file declaration when the shape supports it. The same symbol can also select a dictionary key or namespace member. A variable can supply a table value or a name symbol with different effects. The experiment checks these cases, file appends and rejected operations against 50 fresh native cases and eight pinned public source locations. [Measured cases and reproduction](../examples/amend_sites/README.md)

## Follow an end-of-day save

Select a native partition-save expression to see its source operands, then attach before/after filesystem evidence to inspect changed files, independent physical schema and old column files that remained on disk. [End-of-day persistence](eod-persistence.md)
