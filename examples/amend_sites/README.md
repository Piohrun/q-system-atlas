# Which value does this q edit change?

An on-call reviewer comparing `@[.am.tbl;`qty;+;1]` with `@[`.am.tbl;`qty;+;1]` needs to know whether stored rows change. In the synthetic q process, the first expression returned a modified table and left the binding unchanged. The second returned the table-name symbol and changed the stored rows. The same parameterised function produced both outcomes as its argument changed from a table to a symbol. The example uses synthetic objects, native q 4.1 dated 2026.05.01, and public source read from Git.

## Follow an edit

Run the normal lineage command with the relevant function, qualified table, or qualified field. The HTML review of a changed function shows its base and head sites, the operator and supplied expression, branch guards and a link to the earlier column declaration when available.

```sh
./qatlas lineage .am.tbl.qty --repo /path/to/project --ref HEAD --format text
./qatlas review --base HEAD~ --head HEAD --repo /path/to/project --html review.html
```

An earlier, uniquely assigned simple table literal in the same file can support a candidate field. Supported selections are a shallow symbol, or a literal nonnegative integer row followed by a symbol. Entries distinguish a returned table value from a possible change to a qualified binding. A literal table supplied inline has its own field declarations. Every returned source row includes the Git blob, raw source SHA-256 and one-based UTF-8 byte positions. Revisions, declared processes and files keep separate identities. Field candidates stay outside the qSQL producer/consumer graph.

The scanner covers named literal function bodies and ordinary eager top-level expressions. It recognizes direct three- and four-argument bracketed `@` and `.`, and the indexed assignment operators `:`, `+:` and `,:`. A hole marks a projection. A literal function in the first slot of a complete ternary marks protected application. A variable there can supply a callable, data, or a name at runtime. An unqualified name symbol depends on the active namespace. A qualified symbol can identify a table, dictionary or namespace. A variable on the left of indexed assignment can identify a function-local binding. For file operands, q's process working directory and the filesystem determine identity.

The field rule omits keyed and computed tables, cross-file declarations, missing fields, known reassignments, literal-inactive branches, reassigned aliases, column-first deep paths and computed selectors. Chained assignment is recorded as unsupported. Literal callbacks and lazy views, timed statements, projection construction/body provenance and general qSQL expressions have separate evaluation rules and fall outside this scanner. A callback may have independent side effects. The current rule supplies evidence about the operand and selector only.

## Reproduce the native experiment

`labels.json` freezes 42 predictions and eight public line labels. Two additional protocols freeze five controls for file append and three controls for shallow indexed assignment and a callable-name symbol. The native driver copies a common fixture into a fresh directory, starts a new q process for each case, traps definition and execution errors separately, records actual before/after values and then opens every file in a separate fresh reader. The receipt interns identical fixture states by SHA-256. A q installation is required only for this experiment. The ordinary analyzer reads Git blobs and parses q without running it.

```sh
python3 examples/amend_sites/native.py --q /path/to/q > /tmp/amend-native.json
cmp examples/amend_sites/native.json /tmp/amend-native.json
```

The comparison is byte-for-byte on the measured q version and platform. Native file encodings, error text and version metadata can vary on other installations. Relevant observations include:

| Cases | Observed behavior |
| --- | --- |
| A01–A09, A39–A40, A47 | Table values returned modified copies. A variable holding a name symbol instead changed the named binding. The symbol one sees in a selector can also address a dictionary. |
| A10–A13 | `amflag` in the root and `.am.flag` are different namespace members. The same unqualified symbol `rel` selected the root or namespaced vector according to the active namespace at invocation. |
| A04–A05, A21, A23–A25, A33, A41–A42, A48–A50 | Row then column succeeded on the table. Column then row raised `type`. The scalar replacement `bad` populated both rows of the selected column. Chained assignment failed to compile with `nyi`. A user function raised `reject`; a missing field raised `mismatch`. A shallow indexed augmentation changed the table column or the dictionary key according to the actual binding. Passing a symbol naming a function in the ternary raised `type`. |
| A16–A20, A26–A28 | A protected call returned its handler's value on error. Creation of a projection returned a function of q type 104. The two guards and the uncalled definition preserved distinct execution outcomes. |
| A14–A15, A35, A43–A46 | The tested nonempty paths raised `type` with unchanged file bytes. Empty-path comma append added a row to both a serialized table and a splayed table, appended elements to a serialized vector, and created a missing vector file. Each change was checked by physical hashes and independent reopened values. |

The native comparison uses the amend and indexing semantics in the pinned upstream q documentation. [KX amend reference](https://github.com/KxSystems/docs/blob/2bb6037febe577d517ffef680c42b74374a8a2ef/docs/ref/amend.md)

## Check the eight public source labels

With the pinned public Git objects staged locally, the verifier invokes the ordinary `qatlas lineage` command once per repository and checks every source line against its immutable Git blob. It executes the Atlas CLI only. `public.json` records the source coordinates, line hashes, expected distinctions and analyzer rules digest. The control after the standalone backslash in the public KX script appears only in the file contents.

```sh
python3 examples/amend_sites/public.py \
  --torq /path/to/TorQ --tick /path/to/kdb-tick --kdb /path/to/kdb \
  --orderbook /path/to/orderbook-sim-q > /tmp/amend-public.json
```

In TorQ, the selector named `.dqe.results` belongs to an indexed append on `.dqe.tosavedown`. Looking up the results table will not return a fabricated write there. In the orderbook, the indexed augmentation is on a local parameter under an `if`. In kdb-tick the same physical line contains a guarded amend on `.u.w`, a separate indexed append, and an operation on a freshly produced value. These are source findings; no public application was executed. [TorQ](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/dqc.q#L105) · [orderbook](https://github.com/submartingle/orderbook-sim-q/blob/fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41/refactor-claude-2026-05/ob_replay.q#L41) · [kdb-tick](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/u.q#L14)

The archived report used the isolated Atlas source commit `d39c79bb9fbe58e8379306104b820ee2404cbd70` and its recorded analyzer rules digest. All eight public labels passed in a network-denied process. Thirty-nine related lineage, review and export regression tests passed there. The 50 native outcomes reproduced byte-for-byte using an installed q with access to its configured license daemon. The same q installation declined to start inside the network-denied namespace.


If a table declaration alone changes, review compares the amend sites in byte-identical function bodies at the same path and name. A gained or lost matching column lists each revision's source location and the supporting declaration wherever present. This compares the two snapshots. Intermediate rebindings and the object present during execution require separate evidence.
