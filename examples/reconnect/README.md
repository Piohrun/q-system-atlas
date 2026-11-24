# Follow the same q peers through a disconnect

The publisher and subscriber stay alive while three ordinary loopback TCP connections open and close. Both the probe-free control and the instrumented workload stored the same nine synthetic prices with the same request and generation identities. The publisher received replies 1 through 9. Its q socket handle was 4 on all three opens. The subscriber's accept callback, business callback and close callback reported handle 5 each time. The driver waits for the real close callback before opening the next connection. The stored rows and replies come directly from q business state.

Each successful handshake assigns an explicit `epoch-1`, `epoch-2` or `epoch-3` identifier in the live application. The subscriber wrapper saves the generation alongside a deliberately deferred receive marker. It releases that old marker only after a new request with the same ID has been handled on the next connection. On that old request the send marker was deliberately omitted; on the new request the immediate receive marker was omitted. The application processed both requests.

| Question | Frozen expectation and corrected replay |
| --- | --- |
| Which three deliveries carried `repeat`? | Publisher/send and subscriber/receive local sequences are 1→1, 2→4 and 6→12 across generations 1, 2 and 3. The subscriber's matching postmarks are 2, 5 and 13. |
| Did the new `orphan` reach the old endpoint? | The raw publisher marker is #3 on generation 2. The delayed subscriber marker is #7 on generation 1. Both remain visible individually. A lookup for `orphan` returns a send, a receive and two independent insert markers. |
| What remains ambiguous? | Two `dup` sends and two receipts on generation 2 share an ID. The `gap` receipt omits its generation. Neither supplies a delivery edge. |
| Can outcomes still be checked? | All nine inserts independently match their declared q statement. Four follow a verified delivery with matching session and ID. The fourth delivery is `single` on generation 3 (8→16, insert #17). |

The baseline at Atlas commit `d39c79bb9fbe58e8379306104b820ee2404cbd70` discarded the producer's generation during import. Its ordinary trace linked the generation-2 send to the generation-1 receipt and stored the false `orphan` delivery in SQLite. It also accepted the partially labelled `gap`, lost all three `repeat` deliveries, and discarded the declared write anchors. The correction carries the negotiated generation and declared write phase/statement through import, trace and immutable store attachment. Raw file descriptors, role labels, timestamps and event proximity supply no epoch identity. Producers must use a generation unique to that live connection and preserve it with a deferred marker.

## Reproduce offline

The four archived inputs are the native manifest, both process logs, and independent application results. Each event includes an explicit peer. Every source reference maps to a file in the reproducible synthetic Git revision. The ordinary verifier rebuilds that revision, runs `qatlas import-trace` and `qatlas trace --compare-writes`, indexes it, attaches the same capture twice, then queries `trade`, `orphan` and each generation. It checks four linked subscriber writes in SQLite, each bound to its committed q statement, and compares both the trace and the actual stored delivery rows to the two endpoints in the raw per-process logs, checks the exact receipt checksum, and retains the rules fingerprint. This part uses Git, Atlas and its parser.

```sh
python3 examples/reconnect/qualify.py --require-correct
```

To run the application again, supply a licensed q and a new output directory.

```sh
python3 examples/reconnect/native.py --out /tmp/atlas-reconnect-one
python3 examples/reconnect/qualify.py --inputs /tmp/atlas-reconnect-one --require-correct
```

The control and instrumented run each use one publisher and one subscriber. The listener is bound to an ephemeral port on IPv4 loopback. The synthetic capture retains neither addresses nor ports. Two fresh native q 4.1 2026.05.01 runs produced byte-identical archives on this host. File descriptor values are OS-dependent. The harness requires actual numeric reuse at both endpoints for a new run to qualify. A producer that supplies incorrect generations, or a legacy producer that reuses an ID across connections without reporting generations, can still produce indistinguishable records.

The recorded correction used detached Atlas commit `1d5a4730e99814284326326fe19255648b550e43`. Both ordinary CLI workflows in this comparison (baseline and correction) used processes with networking disabled. The corrected attachment checksum is the SHA-256 of the actual imported trace bytes. Forty-two related tests, including all-legacy replay, same-generation duplicates, mismatched topics, peer separation, missing generation and cross-generation postmarks, passed on the detached source. [Baseline results](baseline.json) · [Qualified results](qualified.json)


## Mixed-version readers

The current native fixture emits schema 2. `recorded-v2/` contains the new producer logs, manifest and probe-free/instrumented application state. `recorded/` and `legacy/unprotected-v1-trace.json.gz` preserve the original experiment. The latter is a deliberately unprotected historical input for the downgrade regression. The default qualifier uses the new records.

Atlas 0.5.0-rc.1 accepted the historical normalized v1 capture containing 24 explicit generations and joined publisher #3 to the wrong subscriber #7. Its generic raw importer also removed all 24 labels. Current readers reject that v1 shape. RC1 rejects the protected v2 marker, manifest and normalized capture. The new readers still import the genuine older replay without changing its result.

The following command re-envelopes the historical synthetic manifest and its original producer logs. For normalized input, pass the original JSON capture instead of the manifest. The offline tool verifies the revision and source receipts, requires actual recorded transport generations, and writes a new directory containing `trace.json` and `upgrade-receipt.json`. For a manifest it also preserves each input log's digest and writes protected JSONL copies. The source files remain unchanged.

```sh
python3 examples/reconnect/native.py --historical-fixture-only --out /tmp/reconnect-historic
python3 examples/reconnect/upgrade.py examples/reconnect/recorded/manifest.json \
  --repo /tmp/reconnect-historic/repo --out /tmp/reconnect-protected
./qatlas trace /tmp/reconnect-protected/trace.json --repo /tmp/reconnect-historic/repo --compare-writes
```

Re-run the executable comparison against a clean local checkout of `v0.5.0-rc.1` with `python3 examples/reconnect/mixed_readers.py --rc1 /staged/rc1/qatlas`. It verifies refusal through generic import, trace, both bundle inputs and SQLite attach, including an old manifest interposed over protected raw logs. It also compares the normalized migrated bytes from both historical inputs and checks the unmodified v1 import on both readers. None of these commands needs native q.

Detached analyzer commit `f8972e9b6bab45fe1c2e630e74503a485b38d68b` passed 45 related tests with networking disabled. The historical enriched v1 capture had SHA-256 `ffd85cf4c1a16bcb976072100a2e6a0fe98be128e24b5208f497811bb814b5e8`. Re-enveloping either its original raw logs or its normalized payload produced identical protected bytes with SHA-256 `aa52faebc13f17c0fa4312fe6d19d0861f26d2c37b9eb49bff557a9c1319e8b5`. A store first populated by RC1 retained the original mistaken relationship under the historical rules. Indexing and attaching the protected capture under the new rules produced zero orphan delivery rows in that same store. Unqualified lookup required selection of a rules digest. Two fresh native v2 runs independently reproduced the same manifest, both logs and both application states. [Mixed-reader and store receipts](version-qualification.json) · [Native v2 qualification](qualified-v2.json)
