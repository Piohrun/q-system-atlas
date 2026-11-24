# Fan-out, filtering and subscriber replacement

One synthetic tickerplant keeps a subscription table and sends updates over loopback q IPC. Two subscribers receive the same publication. A quote has no matching subscription. One subscriber rejects a negative price. The publisher removes that subscription, opens a connection to a fresh instance, then reuses a publication ID. Its last callback accepts a price while deliberately omitting its receive marker. A separate read of the subscriber tables establishes what the application actually stored.

Run from the Atlas root with a licensed q on PATH.

```sh
python3 examples/replay_matrix/check.py --out /tmp/atlas-fanout
./qatlas trace /tmp/atlas-fanout/trace.json --repo /tmp/atlas-fanout/repo --html /tmp/atlas-fanout.html
```

The runner launches four disposable processes per run. The control loads the business callbacks alone. In the second run the same files load separate wrappers that emit events. Both runs return the same six application replies and end with empty subscription tables. Subscriber A stored 11, B's first instance stored 11 and counted one rejection, and B's replacement stored 17 and 23. Both B processes exist before the publisher starts. The reconnect being exercised is a change of live connection and subscriber instance.

The recorded run contains 20 events. Four send/receive pairs have complete evidence, including the receive whose callback rejected the negative price. The fifth send has no receive marker. Reading the final table and observing the insert supply separate evidence for the accepted value. Two complete runs on the same native q version produced identical capture and application JSON. The fixture repository pins the five q scripts and every cited probe line to the same Git revision. The capture reports local stream sequence and producer drop counts. A finalized stream cannot detect a marker a developer omitted. This small synchronous workload exercises correctness. The [separate collector benchmark](../../docs/instrumentation.md) measures recording and export cost.

The four successful callback markers carry a second, producer-declared source anchor for `sink.q:7:2`. The capture retains `sink-probe.q:8` as the observer location. Inspect the paired publisher markers and compare the declared write with the q source from the fixture Git repository.

```sh
./qatlas trace /tmp/replay-run/trace.json --repo /tmp/replay-run/repo --compare-writes
```

The named business insert has four matching postmarks. The publisher's subscription-table insert and delete have zero matching write postmarks. The separate subscription events preserve the publisher's recorded transitions. [Capture semantics](../../docs/runtime.md)

## Follow a changed insert through a fan-out

Open the change review for `.epoch.apply` and select the `book-b@2 #2` insert under **Recorded execution**. The event links to the actual send at `tp #9` and the matching receive at `book-b@2 #1`. The process ID distinguishes this instance from its predecessor, which received the same publication ID from `tp #5`. **Other publisher and subscriber outcomes in this replay** opens the full set of six identities.

Rebuild the fixture Git revisions and produce the review from the archived capture, offline, without q.

```sh
python3 examples/replay_matrix/check.py --fixture-only --rejections --out /tmp/atlas-fanout-source
./qatlas bundle --repo /tmp/atlas-fanout-source/repo --base HEAD~1 \
  --head-trace examples/replay_matrix/recorded/rejections/trace.json --out /tmp/atlas-fanout-review
```

Open `/tmp/atlas-fanout-review/review.html`. For a machine-readable view, read `data/trace.json` in the bundle or run `qatlas trace ... --repo ... --compare-writes --format json`. In `write_comparison.message_paths.paths`, `delivery` identifies the paired send and receive when available, and each marker has its own `delivery_match` and `status`. Every raw marker includes its process and local sequence. The write's `site` indexes `write_comparison.sites`.

| Propagated ID | Reported recipient | Publisher record | Subscriber records | What the capture shows |
| --- | --- | --- | --- | --- |
| `quote-1` | `book-a` | filter #3 | — | Publisher filtered the quote. |
| `fanout` | `book-a` | send #4 | receive #1, insert #2 | Linked source-matched write marker. |
| `fanout` | `book-b@1` | send #5 | receive #1, insert #2 | Linked source-matched write marker at the first B instance. |
| `bad` | `book-b@1` | send #6 | receive #3, reject #4 | This synchronous callback incremented its rejection counter. |
| `fanout` | `book-b@2` | send #9 | receive #1, insert #2 | Linked source-matched write marker at the replacement. |
| `ack-only` | `book-b@2` | send #10 | insert #3 | The source matches. The missing receive prevents a delivery link. |

The producer must propagate the ID to the subscriber marker and identify the same publisher and subscriber instances. Reuse on distinct peer pairs is supported. Reuse across multiple sends or receives on one pair leaves the endpoints ambiguous. A matching write additionally requires its own declared statement, an `after-success` phase and a later sequence on the same subscriber. A marker can identify its own q statement even when its transport is unresolved. A finalized stream cannot reveal omitted instrumentation or establish the cause of arbitrary surrounding code. Each result describes one capture.

The extra rejection wrapper reads the application's rejection counter around this synthetic synchronous callback. It emits a metadata-only marker when the counter advances. The original capture has no such marker and leaves the received request's outcome open. The independent business-state oracle records `badPrice` in both versions. Two fresh native q 4.1 2026.05.01 runs of the extended variant produced byte-identical 21-event traces and application state, with six equal replies from each instrumented run and its probe-free control. A fresh default run reproduced the original 20-event trace byte-for-byte. [Extended trace](recorded/rejections/trace.json) · [Control and instrumented outcomes](recorded/rejections/application.json) · [Original trace](recorded/trace.json).

To repeat the native workload with a licensed q, run `python3 examples/replay_matrix/check.py --rejections --out /tmp/atlas-fanout-native`.

The browser check follows the changed insert in the generated review, verifies both transport endpoints, opens the explicitly rejected event in the explorer and returns to the exact source byte column after a reload. It ran in a fresh Firefox profile with loopback-only networking.

```sh
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/replay_matrix/check_navigation.py /tmp/atlas-fanout-review'
```
