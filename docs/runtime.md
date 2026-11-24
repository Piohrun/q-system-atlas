# Follow one publication through q

The included replay creates two disposable q processes. A tickerplant accepts one trade subscription and filters a quote. It sends a trade to the intraday RDB, which receives the message, inserts a row and calls the demo commit's actual `.desk.reprice`. Its callback checks the resulting stored price. The capture records metadata at those boundaries and a timed call to the repricing function. The two process handlers belong to the demo harness.

## Open a saved run offline

Run from the Atlas repository. Creating the system demo uses the [offline parser prerequisites](../README.md). Once its Git repository exists, checking and rendering a saved trace needs only Python and Git.

```sh
./qatlas system-demo --out /new/path/atlas-report --keep-repo /new/path/atlas-system
./qatlas trace examples/replay/trace.json --repo /new/path/atlas-system --ref HEAD --html trace.html
```

Open `trace.html`. In the tickerplant lane, follow the send for `message-2` to the RDB receive. The next recorded local events are the insertion and the pricing call. The quote has a filter observation. A reader can follow the same evidence programmatically with `--format json`. The revision must match the trace. The standalone command also checks the SHA-256 and line bounds for every referenced project source.

The process lanes show local sequence numbers. Atlas connects one send and one receive when both report the same propagated ID, topic, sender instance and intended recipient instance. In a schema 2 capture both endpoints must also report the same negotiated connection generation. Timestamps play no role. The capture remains useful when one stream ends early or a topic is filtered. Incomplete streams, reused IDs, unknown peers, unmatched sends or receives, conflicting topics and causal contradictions are disclosed. A fan-out publication can carry one ID across individually addressed recipients. Reconnecting processes need fresh instance identities if they reset their counters.

## Capture a new synthetic replay

Use Python, Git and an already licensed native q executable. The replay binds an OS-assigned loopback port and creates temporary files and child processes.

```sh
python3 examples/replay/capture.py --output run.json --run-id replay-2
python3 examples/replay/capture.py --ref 'HEAD~1' --run-id synthetic-replay-base --output base-run.json
python3 examples/replay/capture.py --repo /new/path/atlas-system --ref HEAD \
  --without-profile --output events.json
```

The runner reads `src/pricing.q` from the selected Git commit and accepts either of the two reviewed synthetic file digests. Both scripts send the same price, 11. The subscriber asserts a stored price of 11 at base and 22 at head after calling the revision’s actual pricing function. The assertion runs outside the timed interval. The two archived traces each cover one invocation. Their durations illustrate how to inspect a measurement. Performance conclusions require repeated runs. By default it creates the reproducible system demo repository in a temporary directory. Per-run elapsed durations depend on scheduling and clock resolution. Replay of a fixed capture produces deterministic text, HTML and JSON.

## Import process logs from a test run

The [sample manifest](../examples/replay/import/manifest.json) belongs to a separate untimed native q run against the synthetic head revision. The [tickerplant log](../examples/replay/import/tickerplant.jsonl) and [RDB log](../examples/replay/import/rdb.jsonl) contain the JSONL emitted by each probe. With the example Git repository created above, assemble and inspect the events offline.

```sh
./qatlas import-trace examples/replay/import/manifest.json \
  --repo /new/path/atlas-system --ref HEAD --output imported-run.json
./qatlas trace imported-run.json --repo /new/path/atlas-system --ref HEAD --html imported-run.html
```

The two streams contain three events each and both finish with zero drops. The tickerplant filters the quote at sequence 2. Its trade send at sequence 3 and the RDB receive at sequence 1 share `message-2`, the trade topic and matching process IDs. Atlas reports one correlated delivery. The RDB then records a completed one-row insert and a call to `.desk.reprice`. Timing was disabled for this run.

For your team's replay, point the importer at a copy of the manifest and supply the following evidence.

1. Record the full commit actually loaded by the test processes, a local run ID, the workload, collector identity and q version. Put each process's probe records, in emission order, in a dedicated JSONL file. Under `streams`, set its unique instance ID, display label and log path relative to the manifest. The peer IDs in the records must identify those instances to establish a delivery.
2. List the actual source files under `sources`. Use `scope: "revision"` for files in the application commit. Obtain the exact byte digest with a command such as `git -C "$APP" cat-file blob "${REV}:src/pricing.q" | sha256sum`. The importer checks these digests against Git and checks one-based source lines using the file’s LF boundaries. A CR within a line does not create another source line. If the hash matches a symlink target string or unreadable text, the capture keeps the event, the raw-byte identity and a limitation. It withholds the source location from verified-code matches. Use `scope: "harness"` for external test code and preserve that version with the capture. Its supplied digest identifies the collector's source. In the example, the application commit supplies `src/pricing.q`; the six emission sites are in the external publisher and subscriber.
3. Map each emitted `site` to its source ID and one-based line. The example site `inserted` points at line 11 of the subscriber, immediately after the successful insert. Include a final `finish` record from each process that shuts down cleanly. An interrupted stream without a final record remains visible as incomplete.
4. Run `import-trace` and `trace` against that exact commit. Open the HTML and follow a known message from publisher to consumer. The generated JSON also works as `--head-trace` on a review or bundle.

## Connect a test or replay harness

Load `examples/replay/probe.q` explicitly in the participating test processes. Call `.atrace.init[n]` once per fresh process instance, with an integer from zero to one million. Add `.atrace.emit[kind;topic;peer;correlation;site;rows]` at the specific boundary being measured. Use the same opaque character-vector ID already propagated by the protocol on both ends. When a peer or ID is unavailable, pass `(::)`. An optional integer row count uses `0Nj` when unknown. `site` is a static identifier that your collector maps to a file and one-based line. Call `.atrace.finish[]` before teardown.

The probe emits JSON lines to stdout, advances its local sequence even after its configured cap, and reports the count dropped at the producer. It uses synchronous output and can perturb a hot path. The producer owns protocol compatibility, handler composition, source-site mapping and process identity. The two example handlers show the required ordering around a send, successful receive and completed table insert. A collector can also produce the same capture schema directly from existing application telemetry.

## Capture contract

Inspect the [measured base trace](../examples/replay/base-trace.json) and [measured head trace](../examples/replay/trace.json). One JSON file describes one run and one checked Git revision. Atlas treats capture labels as supplied metadata.

| Field | Content |
| --- | --- |
| `schema_version`, `kind` | Integer `1` for legacy process-pair correlation, or `2` for connection-scoped correlation, and `atlas-trace` |
| `revision`, `run_id`, `scenario`, `runtime`, `producer` | Full Git commit, a run identifier within the producer's workflow, workload label, runtime version and collector identity |
| `sources[]` | Unique ID, POSIX relative path, scope `revision` or `harness`, and 64-character lowercase SHA-256 of the exact bytes. Revision-scoped sources are verified against the Git tree in the CLI. Harness paths and digests identify external probe code supplied by the producer. |
| `processes[]` | Unique instance `id`, display `label`, final or last-known attempted local sequence `last_seq`, known local `dropped` count, and boolean `complete` indicating receipt of finalization. Use `false` for interrupted streams. |
| `events[]` | `process`, unique positive `seq`, `kind` (subscribe, unsubscribe, filter, send, receive, reject, insert, update or call), `topic`, optional explicit `peer` and `correlation` strings, `connection` generation for v2 delivery matching, `source` ID, one-based `line` and optional nonnegative `rows`. Missing coverage and drops are counted separately. |
| `profiles[]` | Per-process, per-function summaries at a source and line. Each has a nonnegative integer `count`. For `timed-calls` include `duration_ns` (total across those calls) and the `clock`. For `call-count` supply observed calls. For `stack-samples` supply `samples_taken` and `interval_ns`; count each frame at most once per snapshot. An empty list represents a trace with no profile. |

The example's timed interval brackets one real invocation in the RDB using the q wall clock. For a profiling comparison use repeated comparable workloads, fresh runs, matching collector methods and a separately measured uninstrumented baseline. Missing probes, samples and events limit what this run can establish about the rest of the system.

## Subscription lifecycle and write markers

The runtime view groups publisher markers by publisher instance, peer instance and topic. Open a marker number in the HTML view to jump to its exact position in the publisher lane. The same friendly label on a replacement process can have a different instance ID. Atlas keeps the two instances separate. An open interval, repeated subscribes, an unsubscribe without a start, and a gap in the publisher stream each have a distinct status. Unknown peer instances cannot establish a paired interval. Send/filter markers outside an observed subscription interval remain visible. A missing marker can reflect the instrumentation boundary.

An `insert` or `update` event always identifies the marker's source and line. A producer can additionally declare `write.phase` as `after-success` or `before-operation`, and optionally cite its corresponding q statement. The statement uses a revision-scoped source descriptor, a one-based line and the one-based UTF-8 byte column at the start of the query or write expression. This example is from the [native replay matrix](../examples/replay_matrix/README.md).

```json
{
  "process": "book-a", "seq": 2, "kind": "insert", "topic": "trade",
  "peer": "tp", "correlation": "fanout", "rows": 1,
  "source": "sink-probe.q", "line": 8,
  "write": {"phase": "after-success", "statement": {"source": "sink.q", "line": 7, "column": 2}}
}
```

```sh
./qatlas trace trace.json --repo /repos/replay --ref HEAD --compare-writes --format html > runtime.html
```

The optional source comparison uses the normal offline parser. It checks the producer's declared file digest, exact line, column and compatible operation against the Git tree. A retained marker without a declared statement is displayed as **marker only**. A mismatched anchor remains visible. Source candidates with zero matching markers indicate the scope of this capture. Atlas does not derive a table name from an event topic or an automatic executed-statement count from either marker type. Standalone explorer and bundle replay pages use their already indexed revision for this comparison.

In two fresh native runs of the synthetic matrix, each publisher recorded three trade subscription intervals across three subscriber instances. One quote filter fell outside a captured quote subscription. Four insert postmarks at `sink-probe.q:8` cite the same named mutation of `.epoch.book` at `sink.q:7:2`. The subscription table's insert and delete have zero directly mapped write markers. The rejected request has a receive marker and no insert postmark. The successful quiet callback has an insert postmark and no receive marker. The independently read business state agreed with the control in both runs.

To find which function or dictionary a q application used in a recorded run, compare a dispatch span with its source gap. [Dynamic application replay](dispatch.md)

When a subscriber write marker carries a peer instance and propagated message ID, the source comparison also checks the independently validated send and receive. A direct link requires an exact topic, a later local postmark, a producer-declared successful write phase, and a unique matching q statement at the recorded revision. An explicit subscriber `reject` event carries the same peer and message ID when available. A publisher `filter` event describes the decision before dispatch. Incomplete capture, reused IDs on a peer pair, and missing markers appear with their original local event references. The JSON is under `write_comparison.message_paths`. The review page links to the changed binding’s own write marker and to the run-wide outcomes. [Fan-out replay with rejection and missing receipt](../examples/replay_matrix/README.md#follow-a-changed-insert-through-a-fan-out).

## Measure q timer delivery

A trace can report the requested timer setting, callback delivery and handler elapsed time for a particular q process instance. Use `qatlas trace CAPTURE --repo APP --compare-timers` to check named source citations. A bundle with a head trace or additional replays links a changed timer declaration directly to matching observed windows. [Native experiment and offline report](../examples/timer_delivery/README.md)

| Boundary | Required capture fields |
| --- | --- |
| Applied setting read back from q | Event `kind: "timer"` with `timer.boundary: "setting"`, finite integer `requested_ms`, process-local `offset_ns` and clock name. An optional `declaration` contains revision source ID, line and UTF-8 byte column of the literal setting. Zero denotes disabled. |
| Observed delivery | A `call` span entry with `timer.boundary: "delivery"` and the observed finite `requested_ms` on entry. Supply the entry and return clock readings using the ordinary span contract. Optional `timer.registration` identifies the revision source, line and byte column of the assigned callback expression. Optional event `implementation` names the callback definition the recorder invoked. |
| End of observation | Event `kind: "timer"` with `timer.boundary: "window-end"`, clock and `offset_ns`. An open final window retains observed entries with unknown elapsed length. |

The usual event `source` and `line` identify the actual measurement site. Recording a setting and registration in application source requires an explicit collector citation as well. Source checks compare the immutable blob, exact byte position and requested value or callback name. A guarded literal retains its guard. A competing function assignment or mismatched line keeps the reported body unconfirmed. A source match relates the named site to the collector’s report for this run.

The report groups by process and setting boundary. Gap denominators count comparable adjacent observed entries in that window. Duration denominators count paired spans with compatible clock readings. The median, minimum and maximum retain nanosecond units in JSON. Each process uses its own clock origin. Incomplete streams and backwards readings suppress affected time differences. A callback can be slower than the requested period. The report gives that count alongside the number measured. The scheduler’s due, skipped or coalesced ticks stay unknown even for a complete recorder stream. The optional lane accepts up to 50,000 timer boundaries per capture.


### Reconnect the same two processes

A native q socket handle can be reused immediately. Propagate a fresh stable connection-generation identifier at handshake, retain it with the original request, and pass the same nonempty printable string as `connection` on its send, receive and outcome markers. Atlas stores it alongside the original peer and message ID. In a v2 capture, a send or receive missing its generation leaves that peer-pair/message identity unresolved, including when another scoped candidate exists or the entire pair has missing labels. Multiple sends or receives sharing one generation and ID remain ambiguous. An untagged postmark cannot establish a write for a tagged delivery. Legacy captures without any reported generation require message IDs to be unique across the entire directed process pair for the capture.

A frozen three-connection native control demonstrates reused q handles, two requests sharing an ID on different sessions and an old receipt emitted after a newer connection opened. Use `qatlas evidence GENERATION` to retrieve matching observed markers and deliveries from the immutable SQLite attachment. [Native controls and ordinary CLI verification](../examples/reconnect/README.md)


### Exchange reconnect evidence across Atlas versions

Use normalized `atlas-trace` schema 2 for negotiated connection generations. A version 2 raw probe manifest requires `record: "event-v2"` on every event, including events with missing generation labels. Profile records and the finish trailer retain their own record kinds. The raw importer derives the normalized schema from the manifest. Current readers reject a v1 event carrying the reserved `connection` key and reject inconsistent manifest and raw-record versions.

1. Upgrade every reader that imports, previews, bundles or attaches the capture. The tagged 0.5 RC1 ignores generation metadata in unprotected v1 files and can persist a false delivery. It rejects protected v2 normalized captures, manifests and raw event records.
2. Upgrade the publisher and subscriber instrumentation together. Negotiate the identifier at connection creation, keep it with delayed markers, set the manifest to 2, and emit `event-v2`. A v2 reader withholds unlabelled deliveries throughout that capture.
3. Preserve the original artifact and its checksum. If pre-release v1 input already contains the labels, the offline migration tool writes a fresh protected copy and a receipt. If an old importer already removed the labels, return to the original producer records. A migration cannot recreate them from a socket number or a timestamp.
4. Re-index and attach the protected capture under the new analyzer rules. Select the new digest with `qatlas evidence --rules` when historic and current snapshots coexist. Previously attached observations remain reproducible under their own rules.

Genuine v1 captures without connection labels continue to use the earlier process-pair/message-ID contract. [Migration and mixed-reader verification](../examples/reconnect/README.md#mixed-version-readers)
