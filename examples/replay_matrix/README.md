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
