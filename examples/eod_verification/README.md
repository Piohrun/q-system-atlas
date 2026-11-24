# What reached disk at end of day?

An on-call engineer can start at a changed save function, open its end-of-day report, compare the partition's files and fresh q readbacks, then follow the citation back to the exact helper in the selected Git revision. A source-only report can identify the helper and its operands. A before/after capture supplies evidence about the watched directory.

Ten caller-facing questions, six native controls and two public source labels were frozen in `a4586df` before running the experiments or inspecting the new analyzer's results. All ten questions passed on the isolated implementation commit `b4c9834845baac8860d9852902eea14c366ff409`. The thirteen negative lineage controls and a head capture presented as a base input were rejected. The JSON receipt includes each field, source byte position, file digest and control result used for scoring. [Frozen questions](protocol.json) · [Independent grade](qualification.json)

## What actually happened

| Incident question | Independent result on q 4.1, build 2026.05.01 |
| --- | --- |
| The save raised an error. Did it leave anything? | A directory occupying the target column pathname caused `.Q.dpft` to raise `type`. The root `sym` domain, partition `sym` and `qty` files had appeared. The partition had no `.d`. A fresh reader could not open the table. A heterogeneous nested column in a separate control saved successfully with physical type 77. |
| Is a surviving column still in the table? | After a second `.Q.dpt`, the old 32-byte `retired` file had its original digest. Decoding the new `.d` returned only `sym,qty`. A fresh read returned one row, CHF and 4. |
| Does a zero-row HDB result prove the partition contains the table? | Only the later partition contained `trades`, with unrelated fields `prototype,unrelated`. Reading the early path and querying a freshly loaded HDB both failed. Calling `.Q.bv[]` before the early-partition query produced zero rows and columns `date,prototype,unrelated`. The early partition still had no table files. Atlas rejected the deliberately borrowed readback. |
| Did identically named tables land in the same place? | One q writer switched working directories and used the same relative `:db` twice. The two cold-read quantities were 41 and 87. A new writer reopening the first directory obtained 56 on its replacement while the second directory still held 87. The importer kept all three scopes despite the same run, window, table and partition spellings. |
| Can evaluating a function that mentions a helper prove a save? | Constructing a projection, returning an uninvoked lambda, skipping a false branch, returning a quoted helper and calling another namespace's `dpt` left the directory untouched. A later complete call on dynamic arguments wrote the table. The sorted helper then produced a physical enumerated `sym` column of type 20, domain `sym`, attribute `p`. A loaded HDB added virtual `date`. |

The native harness loads the exact committed synthetic source bytes into local q processes. Python inventories file lengths and SHA-256 values directly. Separate cold q processes reopen `.d`, physical vectors, the splayed table and the HDB. Two complete native runs on this machine produced identical recorded bytes. The observation adapter uses these original values and the Git blob. The ordinary JSON, text, HTML and bundle commands consume the resulting seven input packets. Thirteen altered packets and one reversed-side bundle exercise rejection. Generated invalid inputs are distinguishable by their `control-` filenames. [Raw observations](native.json) · [Synthetic q source](sites.q) · [Capture construction](cases.py)

## Public source checks

- At `tick/r.q:12:51`, `.u.end` contains a four-operand `.Q.hdpf` with a relative directory, constructed notification operand and dynamic partition. The source leaves the saved table selection, destination process and reload outcome open. [Pinned KxSystems source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/r.q#L12)
- At `tickerlogreplay.q:216:4`, `.replay.replaylog` contains a four-operand `.Q.hdpf` in the true arm of the `basicmode` conditional at line 214. The directory and partition depend on runtime values. The report preserves that guard. [Pinned AquaQ source](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/tickerlogreplay.q#L214-L219)

The grader checked Git blob IDs, full-file SHA-256 values, line digests and byte columns against both checkouts. It did not execute either public application. There were no attached public runtime observations.

## Navigation and limits

Early checks found that a capture could attach to a helper in a literal-false branch, and an in-memory snapshot with source facts but no Git digests could raise an error. The qualified implementation retains the guard, rejects inactive capture anchors and leaves unverified semantic sites available to source-only consumers. A Firefox check also exposed an absent direct report link in the bundle header. The frozen implementation passed the same route. [Original navigation failure](navigation-before.json) · [Corrected Firefox receipt](navigation.json)

Firefox 160 ran with private loopback as its only network interface. From the change review it opened the q error and the three added files, exposed the surviving column's digest, followed the unchanged dynamic function's helper to UTF-8 byte column 35, and exercised Back and reload. The home-page report link and unchanged function's own report link also worked.

A capture identifies the producer-declared run, process, instance and root. A filesystem checkpoint cannot identify a competing writer or distinguish a rewrite with identical bytes. The validator checks consistency and Git source identity. A producer can still misdescribe its directory or measurements. These are technical checks on a specific build and workload. Human comprehension and time savings remain unmeasured.

## Reproduce

Use locally staged Git checkouts containing the two commits above. Prepare the Atlas parser as described in the [offline parser guide](../../docs/offline-parser.md). The independent acceptance grader needs Python, Git and the normal Atlas parser. q is optional when consuming the recorded native data. From the Atlas checkout, select a fresh output directory.

```sh
export QATLAS_PARSER_DIR=/absolute/path/to/prepared-parser
unshare -Urn python3 examples/eod_verification/check.py \
  --atlas ./qatlas --tick /path/to/kdb-tick --torq /path/to/TorQ \
  --dest /tmp/atlas-eod-qualification --require-correct > /tmp/atlas-eod-grade.json

unshare -Urn sh -c 'ip link set lo up && exec python3 examples/eod_verification/browser.py "$1"' \
  sh /tmp/atlas-eod-qualification/bundle
```

To reproduce the archived analyzer grade exactly, point `--atlas` to `qatlas` in an isolated checkout of `b4c9834` and run the grader from a checkout containing this directory. For the native observations, point `--q` to a licensed local q executable. The harness creates and deletes its own temporary directories. Native q used the host's existing license setup. Only the grader and browser were run in network-isolated namespaces.

```sh
python3 examples/eod_verification/native.py --q /path/to/q > /tmp/eod-native.json
cmp /tmp/eod-native.json examples/eod_verification/native.json
python3 -m unittest discover -s tests -p test_eod_verification.py
```
