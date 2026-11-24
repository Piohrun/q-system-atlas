# Follow a measured call across a message boundary

The buffered q recorder lets a team mark selected function and IPC boundaries during a test run. In the supplied replay, one q worker publishes a price to another over a local OS pipe. The receiving worker records its handler, marks the call to the committed `.desk.reprice`, and verifies a stored price of 22. The report connects one send to its receive and shows three completed call spans. You can follow links to both endpoints, the declared enclosing call and its message event. [Example harness](../examples/instrumentation/replay.py)

## Open the recorded example offline

Run these commands from the Atlas distribution. The bundled records came from two native q 4.1 processes. Replaying them requires no q installation.

```sh
./qatlas system-demo --out ./system-review --keep-repo ./pricing-system
./qatlas import-trace examples/instrumentation/recorded/manifest.json \
  --repo ./pricing-system --ref HEAD --output buffered-trace.json
./qatlas trace buffered-trace.json --repo ./pricing-system --html calls.html
```

Open `calls.html` and go to **Recorded call spans**. Select **Parent #1** under `.desk.reprice` to find `.fixture.consume`. **Message #2** opens the boundary inside that handler, and **Sent by** takes you to the publisher. The source reference on each endpoint locates the instrumentation. Here the measured price interval starts and ends in the consumer harness. **Harness-declared implementation** identifies the separate source location the harness says it invoked, `src/pricing.q:1`. Atlas checks the file digest against the selected commit and verifies the line is present. In a bundle the reference opens the committed source.

With native q, `python3 examples/instrumentation/replay.py --out ./fresh-capture` creates a fresh report and its raw inputs. Both workers share an anonymous pipe. The recorder opens no connections and installs no process callbacks. An existing replay demonstrates the separate TCP publish/subscribe case. [TCP replay and capture contract](runtime.md)

## Add selected boundaries to a test harness

Load [probe.q](../examples/instrumentation/probe.q) once in each participating q worker and initialize it with a capacity from 0 to 100,000 retained events. Each run and process instance needs a distinct identity in the trace manifest.

```q
\l probe.q
.atlasbuf.init[2000];

/ Called by the receive handler. The caller supplies the actual peer and opaque message ID.
.deskcheck.handle:{[peer;messageID;parent]
 frame:.atlasbuf.enter[`.deskcheck.handle;`handlerEntry;parent];
 .atlasbuf.message[`receive;`trade;`tradeReceived;peer;messageID;frame];
 result:.desk.reprice[];
 .atlasbuf.leave[frame;`.deskcheck.handle;`handlerDone;`return];
 result};
```

Pass `0Nj` for an unparented entry. A nested instrumented function receives the returned integer token and passes it as its own parent. The entry and exit take the same static function label. Record an exit on each path your harness already handles. An existing error handler can call `.atlasbuf.leave[token;name;site;`error]` before propagating the error according to the application’s usual policy. The recorder receives only the outcome label. Missing exits stay visible. Recording an entry or exit does not invoke or wrap the application function.

Use `.atlasbuf.message[kind;topic;site;peer;correlation;withinSpan]` at a send or receive. Provide an opaque ID that the application actually transmits unchanged. A peer ID identifies the process instance in the manifest. Use `(::)` for unavailable IDs and `0Nj` for an enclosing span outside the measured scope. Keep payloads, business identifiers and error text out of these labels. The API accepts static symbols for site, topic and function names, plus bounded printable characters for the peer and correlation ID. The two endpoints must agree on topic and process identities for Atlas to establish a delivery.

## Save and verify the evidence

At a test checkpoint, `.atlasbuf.checkpoint[]` returns the entire retained prefix as JSONL lines. At teardown, `.atlasbuf.finish[]` freezes recording, returns the prefix plus a final counter record, and can be called again to retry a failed save. The harness chooses its destination. For example, the harness can write the JSONL lines to a file with the q expression below.

```q
`:book-1.jsonl 0: .atlasbuf.finish[]
```

Use a fresh per-run filename or atomically replace an earlier checkpoint. Appending these full snapshots would duplicate sequence numbers. An uncheckpointed worker crash loses its in-memory buffer.

Fill in a manifest with the loaded Git revision, source hashes, process instance IDs and site-to-line mappings. The sample includes both the checked application file and the harness sources. A span-entry site may add `"implementation": {"source": "pricing", "line": 1}` to declare the expected callee in the application revision. The map identifies the harness author’s claim. Exact file bytes and a valid line establish the source identity. A matching name alone cannot establish dynamic dispatch. Import through `qatlas import-trace` and validate with `qatlas trace`. An optional `workload_sha256` passes the workload descriptor digest through to the capture. The buffered recorder emits spans. Aggregated `profiles[]` measurements for the separate repeated-profile comparison require their own collector records. [Recorded manifest](../examples/instrumentation/recorded/manifest.json) · [Repeated profile comparison](profiles.md)

The counter advances on every accepted boundary, including ones after capacity is exhausted. The final record discloses dropped events. A checkpoint without a finish record describes an interrupted stream with unknown final loss. Atlas withholds span durations and nesting on incomplete streams. It also detects missing or duplicate exits, inconsistent function labels, invalid nesting, unknown parent tokens and backwards clock readings. Inclusive elapsed duration includes nested work and probe overhead. Local sequence and explicit tokens establish ordering. Wall clocks from separate processes do not establish a delivery. [KX wall-clock timestamp](https://code.kx.com/q/ref/dotz/#zp-utc-timestamp)

## Measured collection cost

Each call in the native benchmark sums 128 longs. Each measured call records two boundaries. The table shows median milliseconds for the whole batch on a shared Linux x86-64 host running q 4.1 dated 2026.05.01. Six independent fresh workers ran per mode and size, with 100 warmup calls and rotating mode order. Capturing in this host's q installation required its license service. Replaying the archived data passed with external networking disabled.

| Calls per batch | Work without probes | Work with all spans | Encode all retained events | Work with a 64-event cap | Events dropped at cap |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 0.007 | 1.006 | 0.318 | 0.910 | 136 |
| 1,000 | 0.073 | 10.950 | 3.399 | 8.861 | 1,936 |
| 5,000 | 0.369 | 54.909 | 17.602 | 45.225 | 9,936 |

At 5,000 calls the median difference was about 10.9 microseconds per instrumented invocation before encoding. The 64-event run retained exactly 64 out of 10,000 attempted boundaries. Input checks and sequence counting continue after the buffer fills. Encoding happens when the harness exports the buffer and temporarily requires extra memory. File I/O, q startup, actual network work and operating-system transport latency are outside the measurements. These costs make coarse test boundaries a better fit than instrumenting every row of a hot path. Measure again at your intended event rate and data sizes.

```sh
python3 examples/instrumentation/benchmark.py > fresh-overhead.json
(cd examples/instrumentation && q verify.q -q < /dev/null)
```

The raw results include all 54 timing records, loss counts and hashes of both q sources. The benchmark uses the same workload and checks the final sum in every mode. [Raw measurements](../examples/instrumentation/benchmark-observed.json) · [Benchmark runner](../examples/instrumentation/benchmark.py)

## When the process runs longer than one buffer

A version 2 probe manifest can list an ordered series of closed JSONL files for each q process. This lets a recorder release a bounded buffer after publishing it, and lets a reviewer recover the last checkpoint after a worker dies. Each stream supplies either its original single-file `log` or a nonempty `segments` array. The following example shows the structure. The digest in an actual manifest must be the full lowercase SHA-256 of the original file bytes.

```json
{
  "id": "book@1",
  "label": "booking worker",
  "segments": [
    {"log": "book.000001.jsonl", "bytes": 321, "sha256": "<64 lowercase hex digits>"}
  ]
}
```

Each file ends with one trailer. A checkpoint preserves a prefix. A finish trailer may appear only in the final supplied file. The run and process must match the manifest, and the first interval starts at sequence 1. A subsequent interval starts at the previous last attempted sequence plus one. A checkpoint with zero attempts uses `last_seq = first_seq - 1`. Profiles summarize an explicitly reported measurement and occupy no event sequence. A repeated summary for the same site and method requires a separate run or aggregation by the producer.

```json
{"record":"checkpoint-v2","run_id":"bounded-crash","process":"book@1","segment":1,"first_seq":1,"last_seq":2,"dropped":0}
```

Use the existing `qatlas import-trace` and `qatlas trace` commands. The replay shows recorded events, missing sequence positions and producer-reported drops for each segment. When the last file closes with a checkpoint, later attempts and losses are unknown. A missing file that the manifest explicitly lists fails validation. To review a deliberately shortened prefix, retain a separately identified manifest containing the available consecutive closed files. Its byte receipt distinguishes it from the longer manifest. The digest binds the file content to that manifest. Producer identity and source mapping remain declarations by the collector.

`qatlas bundle --replay` and `qatlas attach --trace` retain the original manifest receipt and every segment's byte count and digest. The SQLite observation records can be read after the application checkout and raw recordings have been removed. For a production collector, persist the segment bytes and manifest update before acknowledging the buffer. The [native recorder experiment](../examples/recording_segments/protocol.json) includes a killed worker and a restarted worker using separate identities. The [offline reader qualification](../examples/trace_segments/check.py) compares segmented and single-file imports of the same native q traffic.
