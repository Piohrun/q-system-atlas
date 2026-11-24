# Which disk files changed at end of day?

Open **End-of-day persistence** in a review bundle, or follow a save helper from its function in the Explorer. A changed function has independent links for its old and new revisions. Each source entry shows the q expression for the directory, partition, sort column, table and enumeration domain, as applicable. A captured window adds before/after file receipts, the enclosing q expression’s outcome, and independent table readback.

```sh
./qatlas lineage .Q.hdpf --repo /path/to/app --ref HEAD
./qatlas lineage trade --repo /path/to/app --ref REV --eod-observation close.json --format json
./qatlas bundle --repo /path/to/app --base OLD --head NEW --out review \
  --base-eod-observation old-close.json --head-eod-observation new-close.json
```

Search by helper, enclosing function, exact operand or Git path. With observations attached, a logical root ID or a watched `partition/table` also selects matching windows. Repeat a capture option for distinct runs, roots or writer instances. Open `eod.html` for both revisions and `data/eod.json` for the same evidence in JSON. The head lineage report includes its source occurrences and attached captures.

## What the source establishes

Atlas recognizes direct bracket expressions for `.Q.dpft`, `.Q.dpt`, `.Q.dpfts`, `.Q.dpts` and `.Q.hdpf`. For example, `.Q.dpft[`:db;2025.02.03;`sym;`trade]` names a relative directory operand, a date, a sort field and a table symbol. The writer’s working directory determines what `db` refers to. An expression such as `.Q.dpt[d;p;t]` leaves all three operands dependent on the q process. The caller might never enter the function. Source guards record simple `if`, `while`, `do` and `$[]` conditions. A visibly open projection, constant-inactive branch or explicitly redeclared helper cannot anchor a native save observation.

The `s` suffix permits a separate enumeration domain. `.Q.hdpf` can select several root tables at runtime, clear them and request an HDB reload. Its sort field and peer operand do not enumerate the tables selected. The source under review calls its own version of q. The verified public kdb-tick end-of-day function has a direct `.Q.hdpf` call at byte column 51. TorQ’s replay function has a call at byte column 4 guarded by `basicmode`. The two projects were read as immutable Git blobs. [KX persistence helpers](https://code.kx.com/q/ref/dotq/#dpft-save-table) · [kdb-tick source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/r.q#L12) · [TorQ source](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/tickerlogreplay.q#L214-L216) · [KX database maintenance example](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/utils/dbmaint.md#L31)

## Reading a window

| Evidence | Question it answers |
| --- | --- |
| Original capture size and SHA-256 | Which producer document was attached to this revision? |
| Writer role, instance, run and logical root | Which producer, filesystem selection and restart does it describe? The producer explains how it resolved the directory operand. |
| New, changed, removed and identical file receipts | Which watched paths differed between the two checkpoints? Each receipt carries bytes and SHA-256. |
| Enclosing expression returned or errored | What happened to the instrumented expression? A reported error may coexist with published files. |
| Physical schema and cold rows | What could an independent reader open in that particular partition? `.d` order, q vector type, attribute, enum identity, virtual partition fields and optional row samples are separate. |
| Old column files outside the new schema | Which prior physical columns have files that survived a schema replacement? Their presence alone does not place them in the new table. |

A returned expression and identical file bytes admit multiple explanations, including a skipped call or an identical rewrite. A watched file could have been changed by another writer. Isolate a writer or use a quiescent copy when attribution matters. File checkpoints describe only the explicit watch. A capture with correct source hashes records a producer’s claim about the writer and the selected window. Atlas does not attach to the live q process during indexing. Readable metadata requires separate physical receipts for `.d` and every declared physical column. Reading an HDB-wide table can yield a different partition’s empty prototype.

## Producing evidence

Create the version 1 packet using the complete, small [head capture](../examples/eod/recorded/head/close.json) as a template. Obtain the exact immutable site fields with `qatlas lineage --format json`. Select a fresh writer instance identifier for each process lifetime. Give each run/window and each independently selected logical root an identifying name. Record the resolved directory operand and the basis for mapping it to the checkpoint root.

On a stable local copy, the read-only checkpoint command prints a ready-to-attach `before` or `after` object. Run it on both sides of the measured operation and save stdout outside the watched tree. Select each root enumeration file explicitly.

```sh
./qatlas eod-checkpoint --root /archive/desk-hdb --table 2025.02.03/trade \
  --domain sym --domain deskdomain > /capture/before.json
```

The command hashes regular files in just the selected trees and domains. It rejects symbolic links and special files under the watch, detects changes during reading and rechecks metadata for the watched entries. The default total read budget is 256 MiB, configurable with `--max-bytes`. Writers can change live files between reads, so a filesystem snapshot provides a stronger point-in-time boundary. With no independent q metadata, it labels existing table directories unavailable for cold readback. An optional `--readback metadata.json` supplies a JSON list of independently observed table rows with the fields below.

List watched `partition` and `table` pairs and any root enumeration files, including alternate domains. Capture each selected file’s byte count and full SHA-256 before and after the operation. For every watched table at each boundary, supply `absent` with the observed absence, `unavailable` with a reason, or `readable` with physical columns in `.d` order, virtual field names and row count. Read the physical partition in a fresh q process for a logical schema claim. For an enum vector, record the domain from the actual vector. Samples are optional and can expose row values. An operational capture can omit samples entirely. The sample reader in this repository runs only on its own synthetic fixture.

Each packet covers a single revision, writer role, writer instance, run and declared root. Each source anchor requires a matching Git blob, full source SHA-256, helper name, one-based line and byte column. Captures are limited to 16 MiB each, 128 windows, 128 watched tables and 8,192 file receipts per checkpoint. A bundle accepts up to 64 captures per side. HTML lists the first 80 paths in each file-change class, with all paths available in JSON.

## Repeat the experiment

```sh
python3 examples/eod/check.py --work /tmp/atlas-eod-review
unshare -Urn sh -c 'ip link set lo up && python3 examples/eod/check.py --firefox'
python3 examples/eod/capture.py --work /tmp/atlas-eod-native
diff -r examples/eod/recorded /tmp/atlas-eod-native/recorded
```

Use new work directories. The first command builds a two-revision Git repository and review bundle from recorded observations. The second follows five paths through an actual offline Firefox browser. Only the capture command needs licensed q. It starts disposable synthetic writers and fresh readers and creates each database inside the selected work directory.

Two independent runs on q 4.1 (2026.05.01) produced identical bytes for all five example packets. The sorted close wrote `sym` first and set its parted attribute. The other close kept source order and used `deskdomain` in a new date partition. A forced `type` error left three newly created files and an unreadable table. Replacing a four-column table with a two-column table left two old column files byte-identical outside the new `.d`. A save-all example produced two cold-readable tables. The complete 29-case native experiment also covers integer partitions, numeric-only tables, nested vectors, qualified names, projected calls, missing symbols and a file/directory collision. A missing symbol yielded a zero-row prototype when an unrelated table was the first root binding in the measured process. Other root contents produced errors. [Registered conditions](../examples/eod/research/protocol.json) · [Follow-up controls](../examples/eod/research/extended-protocol.json) · [Recorded native evidence](../examples/eod/research/observations.json)
