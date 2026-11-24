# What Atlas got right on previously unscored q source

On its first run against 48 frozen questions, Atlas 0.4.0 answered 42 correctly. For four it showed a limitation where the answer was knowable. It missed two. The audit found zero incorrect named in-memory write targets in the checked scope. The sample included few examples of each construct. These counts describe this sample only. [Per-question results](../examples/acceptance_static/baseline-0.4.json) · [Frozen questions](../examples/acceptance_static/expectations.json)

| Source | Correct | Wrong | Explicitly unresolved | Missed | Files indexed / eligible |
| --- | ---: | ---: | ---: | ---: | ---: |
| New synthetic Feed, Book and Gateway scripts | 28 | 0 | 3 | 1 | 3 / 4 |
| TorQ Finance Starter Pack | 14 | 0 | 1 | 1 | 24 / 24 |
| Both | 42 | 0 | 4 | 2 | 27 / 28 |

The synthetic parse exclusion was deliberate. The malformed second definition in `damaged.q` caused the file to be withheld, including a valid first definition. Atlas reported the recovery. Every public file parsed at this pinned revision. A successful parse counts toward the file denominator even when individual semantics remain unresolved. [Frozen sources](../examples/acceptance_static/project) · [Public revision](https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack/tree/50fcd5ad6d8e50fcd71965010ce38a1fccdad87b)

## Source of the answers

An agent read the public source, wrote fresh synthetic examples and chose the line, owner, question, semantic answer and evidence category for each case before running Atlas on either corpus. The upstream project was new to this evaluation. A separately installed native q runtime passed 18 assertions about the synthetic examples, including the state before and after passing an argument by name and by value. Only the synthetic scripts ran in q. No engineer supplied independent labels. The holdout measures extraction accuracy on source sites and cannot establish engineer comprehension or production accuracy. [Native oracle](../examples/acceptance_static/oracle.q) · [Source hashes](../examples/acceptance_static/freeze.json)

A correct answer can be an explicit, well-founded statement of uncertainty. Eleven questions expected that answer. Ten received it. “Explicitly unresolved” in the tables counts a site where source or the native oracle supplied a more specific answer than Atlas gave. “Missed” means the required answer and a relevant explanation were absent. Negative controls require an indexed enclosing function and a verified source anchor. A missing function cannot pass a negative control.

## First-run scores by construct

| Construct | Correct | Wrong | Explicitly unresolved | Missed |
| --- | ---: | ---: | ---: | ---: |
| Named calls and indexing | 5 | 0 | 1 | 0 |
| Directly named or binding-dependent mutations | 10 | 0 | 1 | 0 |
| Named-write negative controls | 5 | 0 | 0 | 0 |
| Dynamic lookup, evaluation and dispatch | 6 | 0 | 0 | 1 |
| File I/O | 0 | 0 | 2 | 0 |
| Projection of a named function | 0 | 0 | 0 | 1 |
| Value lineage | 4 | 0 | 0 | 0 |
| Group lineage | 2 | 0 | 0 | 0 |
| Drop lineage | 1 | 0 | 0 | 0 |
| Filter lineage | 1 | 0 | 0 | 0 |
| Join-key lineage | 1 | 0 | 0 | 0 |
| Functional qSQL | 1 | 0 | 0 | 0 |
| Local table input | 1 | 0 | 0 | 0 |
| Virtual row index | 1 | 0 | 0 | 0 |
| IPC method or peer | 2 | 0 | 0 | 0 |
| Process declaration | 1 | 0 | 0 | 0 |
| Parser exclusion | 1 | 0 | 0 | 0 |

The false-write check inspects named table writes, global binding assignments and mutation destinations on every emitted synthetic function body, plus the explicitly labelled public mutation and negative-control sites. It compares names with the expected q target, including the scope warning for a relative symbol. It cannot detect unmeasured errors elsewhere in the public project. Named column accuracy is measured only on individual field questions. An emitted source target describes a possible effect if the operation executes.

## Six first-run shortcomings

| Case | Expected | First-run observation |
| --- | --- | --- |
| S11, S13 | `set` writes the literal file and `get` reads it | Both showed a generic unresolved operation. |
| S28 | The named two-argument function supplies a one-slot projection | The projected binding was absent from the function list. |
| S29 | Index the synthetic table declared just above the application | Atlas showed an ambiguous named application. |
| P06 | ``value each msgs`msg`` evaluates replay data supplied at runtime | Atlas reported a namespaced application to `.vwapsub.value` and uncertainty about the local container. It missed the dynamic evaluation. |
| P15 | ``@[`.;`sumstab;:;t]`` assigns a named global in the root dictionary | Atlas located the indirect amendment but left its target unresolved. |

## Reproduce

Stage the public Git objects once, then run entirely from the two local repositories. The checker verifies the individual SHA-256 digests of the labelled q files against the pinned commit. It creates a fresh, deterministic synthetic Git commit in a temporary directory. Atlas reads Git blobs and writes the report to the requested destination. For the historical result, select the `qatlas` executable from an unpacked v0.4.0 source archive using `--atlas /path/to/tag/qatlas`. The recorded CLI was Tree-sitter 0.26.11.

```sh
git clone https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack.git /tmp/atlas-finance
python3 examples/acceptance_static/check.py --finance /tmp/atlas-finance --native-q q --output /tmp/atlas-static.json
python3 examples/acceptance_static/check.py --synthetic-only --output /tmp/atlas-synthetic.json
```

The default exits nonzero on a false named write. `--strict` also exits nonzero for any wrong, explicitly unresolved or missed answer. Omit `--native-q` for a compiler/parser-only or network-denied run. The native fixture uses a temporary directory for its file-write exercise. Each report records the Git revision and analyzer rules digest. The historical expectations SHA-256 is `d39d1bba7694857ca4890fbbb78842704613a656494ecac420ab80db034a662e`. Validation rejects changes to the pinned manifest or inputs. [Checker](../examples/acceptance_static/check.py)

## After the six findings were used for development

The same 48 questions then scored 48 correct. The extractor added literal file operations, conditional table-index evidence, root-dictionary replacement, capture of named projections and dynamic primitives under iteration. This is regression evidence. The baseline still records the four limitations and two omissions from the first run. Two independent v0.4.0 CLI runs on the original corpus also produced byte-identical canonical score reports in separate network namespaces, with the native runtime omitted. Both SHA-256 digests were `d561f6406517a6064227f71bd14a217004e910432eaecc607861a364ab08e082`. [Post-fix regression results](../examples/acceptance_static/regression.json)

A second agent-labelled batch used source from KX's previously unscored public sample repository. The 20 answers and file hashes were frozen after the fixes and before Atlas indexed that corpus. The first run answered 18 correctly, with zero wrong answers, zero explicitly unresolved known answers and two misses. The same first-run scores were obtained by v0.4.0 in a subsequent comparison. The second corpus gives no measured accuracy improvement between these two versions. Six of seven questions expecting an uncertain answer received it. Neither version made a false named-write claim at the three labelled write-set/negative-control sites. [Independent labels](../examples/acceptance_static/followup-expectations.json) · [First-run results](../examples/acceptance_static/followup-first.json) · [Pinned KX source](https://github.com/KxSystems/kdb/tree/1daebf73349199b1318649fc2c5656cab2b4a7f2)

| Construct | Correct | Wrong | Explicitly unresolved | Missed |
| --- | ---: | ---: | ---: | ---: |
| Calls and indexing | 3 | 0 | 0 | 1 |
| Competing definitions | 2 | 0 | 0 | 0 |
| Dynamic dispatch | 2 | 0 | 0 | 1 |
| File I/O | 1 | 0 | 0 | 0 |
| IPC | 2 | 0 | 0 | 0 |
| Mutation target | 3 | 0 | 0 | 0 |
| Named-write negative controls | 2 | 0 | 0 | 0 |
| Value lineage | 3 | 0 | 0 | 0 |

K10 expected a timer installed under a top-level `if`. Atlas omitted its call to `value each` because the conditional definition was absent from its named-function inventory. K18 expected a call to `SMD` inside a nested qSQL filter. The application did not appear among the function's facts. Forty-three of 46 q files were indexed. Grammar recovery withheld `comb.q` at line 14, byte column 3, and `tq.q` at line 17, byte column 68. The source decoder rejected `e/c.q` under its UTF-8/no-NUL rule. None of the scored anchors were in those files. The scorer output from a second network-denied run matched the first byte for byte. [Timer source](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/tick/chainedtick.q#L11) · [Nested filter source](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/taq/adj.q#L32)

```sh
git clone https://github.com/KxSystems/kdb.git /tmp/atlas-kx-samples
python3 examples/acceptance_static/check.py --kx-samples /tmp/atlas-kx-samples --output /tmp/atlas-kx.json
```

The second label digest is `d4457df404705ac1223ab95a2ad85162d37b51528f21d96114a08ab979f575e5`. The recorded candidate was a development snapshot with the analyzer fingerprint recorded in both reports. Later revisions can have a different fingerprint. [Follow-up input manifest](../examples/acceptance_static/followup-freeze.json)

After using K10 and K18 for development, the same 20 questions scored 20 correct. The new findings keep the callback's guard and the qSQL operator's scope uncertainty visible. The original independent result is still 18/20. Firefox opened the conditional timer's guard, selected the source line and found the same record through search and the analysis gaps view. Eight native assertions distinguish true/false guard paths, local operators, column shadowing and a change in the invocation namespace. [Regression fixture](../tests/fixtures/qsql_scope.q) · [Regression tests](../tests/test_guarded.py)

## Source-declared schemas across public Git history

Six commit pairs from three public repositories supplied 14 questions about both sides of a change. An agent checked immutable Git blobs and froze their hashes, line numbers, field types, key/value roles and ordinals before inspecting the schema command. The implementation author knew about the KX type transition and the TorQ trap. The other four revision pairs were withheld until the labels were frozen. Each answer requires agreement between both inventories and the paired diff. Negative controls include fields that stayed unchanged inside a table definition that changed. The sample is selected and small. [Frozen labels](../examples/acceptance_static/history-expectations.json) · [First run](../examples/acceptance_static/history-first.json)

| Public revision | Questions | First result |
|---|---|---|
| [KX a1ce075](https://github.com/KxSystems/kdb/commit/a1ce075c2fce66e2fbef4365b7326150062b1a9c) | H01–03 | Both time fields changed from time to timespan. The trade price stayed float. |
| [Finance 2de4977](https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack/commit/2de4977da9c347445e77cdd216a4ff3666e177e5) | H04–05 | A symbol field named side was added. Size stayed int. |
| [TorQ 8761a60](https://github.com/DataIntellectTech/TorQ/commit/8761a60edc938111625dbbb888aa07d1ae271b6c) | H06–08 | The general-list field setup was removed and connections was added. Name remained a symbol key. |
| [TorQ ed6c9b8](https://github.com/DataIntellectTech/TorQ/commit/ed6c9b8c43d3d09997d0df7f6e22d935f9c4a743) | H09–10 | Two unresolved answers. The anonymous fallback literal showed endtime changing from timestamp to long. Atlas could not attribute that shape, or its unchanged runtime field, to the possible destination. |
| [TorQ 028fa96](https://github.com/DataIntellectTech/TorQ/commit/028fa9610c800627ee46c9b5e212b1c223c44745) | H11–12 | Within initdatastripe, table became a key and keycol remained a value. Atlas preserved their unknown computed types. |
| [Finance 0e221ba](https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack/commit/0e221ba73302ba850aabd11d48bce99d73ff087c) | H13–14 | The trade_iex and quote_iex literal declarations disappeared from the file. Their earlier timestamp fields were cited. |

**First result: 12 correct, 0 wrong, 2 explicitly unresolved, 0 missed.** The sources had 22–24 q files per Finance snapshot and 183–200 per TorQ snapshot. The KX pair contained 44 on each side. Two KX files per snapshot were withheld outside the scored paths. The exact analyzer rule digest, declaration counts and exclusions accompany the archived result. A field removed from a source declaration does not establish that a running service dropped it.

A complete local Git clone of each project is sufficient. A partial clone must already contain the q blobs at the six pinned commit pairs. The scorer verifies each scored blob OID and SHA-256, creates a temporary local parse cache and invokes Atlas without loading q.

```sh
python3 examples/acceptance_static/check_schema.py \
  --torq /path/to/TorQ --finance /path/to/TorQ-Finance-Starter-Pack \
  --kx-samples /path/to/kdb --output /tmp/schema-answers.json
```

The scorer exits nonzero for a wrong answer. Add `--strict` to require every answer to be correct. The frozen expectations have SHA-256 `87b732e242af946b915be18bcafa4d77b4bc6080abe45e72b33fa989683f6d5b`. [Scoring code](../examples/acceptance_static/check_schema.py)

After the two unresolved labels were used for development, the six-pair schema regression scored 14/14. The fallback now has a guard indicating that the protected call raised an error. The later scorer reads the structured error guard. Replaying it against the original raw output gave the exact archived first-run answers. [Regression result](../examples/acceptance_static/history-regression.json)

## Timed q source and whole-file withholding

Two of the original three KX exclusions used valid timing commands. The updated grammar accepts a simple repetition variable and semicolon-separated expressions on the same timed line. Running all 256 upstream grammar fixtures produced 256 passing results. Rebuilding the generated C file from the pinned upstream checkout and two patches gave identical bytes. [Grammar revision and regeneration instructions](../vendor/q-grammar/UPSTREAM) · [Patch](../vendor/q-grammar/timing.patch)

| Public snapshot | q files | Indexed before | Indexed after |
|---|---:|---:|---:|
| [TorQ e901a32](https://github.com/DataIntellectTech/TorQ/tree/e901a32e044f14b7d3b3a6a117119ed8c6b36f99) | 218 | 218 | 218 |
| [Finance 50fcd5a](https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack/tree/50fcd5ad6d8e50fcd71965010ce38a1fccdad87b) | 24 | 24 | 24 |
| [KX 1daebf7](https://github.com/KxSystems/kdb/tree/1daebf73349199b1318649fc2c5656cab2b4a7f2) | 46 | 43 | 45 |

Every q file in the table was tested against both parsers. The new KX inventory includes three definitions from `comb.q` and two from `tq.q`. In a previously indexable file, `tick/test.q`, the second call after the semicolon is now inside its timed command. The other previously indexable files produced the same extraction when the Python rules were held fixed and only the parser changed. The UTF-8 text rule still excludes `e/c.q`. No public program was executed.

For a change affecting a timing command, Atlas shows the full statement and its source location in the startup gaps. The repeat count and effects need execution evidence. A simple numeric timer interval is distinct from a timed q expression. The native fixture checks that both calls run three times under `\t:n` and `\ts:n`, and that a zero count performs neither assignment. A malformed subexpression still withholds its file. [Native oracle](../tests/fixtures/q_timing.q) · [Parser and gaps tests](../tests/test_q_timing.py)

```sh
q tests/fixtures/q_timing.q -q </dev/null
python3 -m unittest discover -s tests -p test_q_timing.py
./qatlas gaps --repo /path/to/kdb --ref 1daebf73349199b1318649fc2c5656cab2b4a7f2 \
  --kind unresolved-timed-expression
```

## Public startup sites and deferred effects

Eight agent-labelled questions were frozen from three TorQ scripts before inspecting this startup implementation's output. They cover the RDB's fallback updater, the segmented tickerplant's deployment-dependent load and conditional setting, and client tracking. The first run answered all eight correctly. Both negative named-write controls required the analyzer to recognize the containing assignment and trap. Another control required a binding read to appear inside the named function while remaining absent from eager startup. All 218 q files indexed at the pinned revision. Eight selected sites cannot establish a project-wide accuracy rate. [Frozen cases](../examples/acceptance_static/startup-expectations.json) · [First run](../examples/acceptance_static/startup-first.json) · [RDB source](https://github.com/DataIntellectTech/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/rdb/rdbstandard.q#L15)

Firefox opened the segmented tickerplant script and displayed its possible startup call and the condition on its log-period assignment. The same public run exposed ordinary `getenv`, `hsym` and `md5` calls among the unresolved candidates. A native q check confirmed that all three spellings are reserved. The analyzer now recognizes them. A literal `getenv` key remains visible without reading its value. [Tickerplant source](https://github.com/DataIntellectTech/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/segmentedtickerplant.q#L14)

The native synthetic oracle makes 15 assertions about named and by-value writes, skipped and executed handlers, projections, inactive conditions, lazy view invalidation, and return values from views. The Python tests also check eager-versus-deferred phases through the CLI's underlying gaps, query comparison, explorer and persistent evidence store. [Native fixture](../tests/fixtures/startup_sites.q) · [Tests](../tests/test_startup_facts.py)

```sh
q tests/fixtures/startup_sites.q -q </dev/null
./qatlas explore --repo /path/to/TorQ --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 \
  --json /tmp/torq-startup.json
python3 examples/acceptance_static/check_startup.py --torq /path/to/TorQ \
  --explorer /tmp/torq-startup.json
```
