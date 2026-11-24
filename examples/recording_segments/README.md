# Recover a bounded q recording after a writer exits

This optional example lets an engineer keep a verified prefix of a run when the q process dies before its final flush. Each checkpoint closes a bounded set of events. The reader can follow a call across two segments, see where the writer reported losses, and distinguish the previous process from a fresh instance using the same business role.

In the native experiment a two-event buffer retained **5 of 6 attempts** with checkpoints and **2 of 6** with a single final flush. Both q workloads produced four identical business rows and a quantity total of 48. In another run SIGKILL left a durable two-event prefix. A fresh q process found a second business row on disk that the prefix could not show. Atlas marked the missing trace suffix as unknown. [Native measurements](recorded/native.json) · [Ordinary CLI verification](qualification.json)

## Writing a segment

The q producer records selected application metadata. The example emits call entry and return markers from inside the same synchronous q wrapper, with a checkpoint prepared between them. Its independent business function persists a synthetic booking ledger. [q recorder](recorder.q) · [Instrumented wrapper](worker.q) · [Business function](business.q)

1. Call `.sg.start[run;process;session;capacity;rowBytes]` once in a fresh q process. Supply distinct strings for the run, process instance and writer session. Use a fresh process identifier and session after restarting a writer. The event budget is 1–4,096 rows per segment, with 64–65,536 encoded bytes allowed per event.
2. Submit an event dictionary to `.sg.put` with `kind`, `topic` and `site`. The recorder assigns the attempt number. A full buffer or an oversized event increments the local drop count and returns `0b`. Later small events can fit after an oversized event. The byte limit applies to retained JSON. Encoding a caller-supplied oversized value can allocate temporary memory, so submit bounded metadata at the call site.
3. Call ``.sg.prepare `checkpoint`` to seal the current lines, interval and dropped count. The return contains the packet lines, ordinal and session token. New attempts go to the next bounded buffer. Requesting the same pending checkpoint again returns identical data. A pending finish stops intake.
4. The Python publisher accepts the packet as JSON data. `initialize(root, manifest)` creates a new run directory. `publish(root, process, label, packet)` locks that directory, checks its durable writer-session identity and writes the immutable JSONL segment. It syncs the segment and directory before replacing and syncing the manifest. A retry verifies previously published bytes. The returned pair contains the token and the actual file bytes reread from disk.
5. Pass that pair to `.sg.ack[token;submitted]` in q. The recorder checks the token and compares all submitted bytes with the still-pending packet. A stale token or changed payload leaves the current preparation available for retry. When the final packet was prepared with ``.sg.prepare `finish``, a successful acknowledgement closes the recorder. [Publisher](publisher.py) · [Complete native driver](experiment.py)

At most one sealed packet and one active buffer are retained in q. A slow publisher can still cause the active buffer to overflow. The sample publisher uses Linux/POSIX directory locks, same-filesystem hard links, atomic rename, and file/directory fsync on a local filesystem. Each hidden `.writer-*.json` file binds the local publishing session. Importing the raw evidence requires only its manifest and listed segment files. Continuing a live producer requires its ownership record as well. The experiment covers process crashes. Storage-device power-loss behavior, network filesystems, throughput and production workloads remain unmeasured.

## What the independent reader verified

| State | Physical and application evidence | Ordinary Atlas result |
| --- | --- | --- |
| Normal completion with one drop | The four segments cover attempts 1–2, 3–5, an empty interval 6–5 and final attempt 6. The second segment reports one drop. A fresh q reader finds booking IDs 101–104 with quantities 7, 11, 13 and 17. | The same process's call starts at sequence 1 and returns at 3 in the next segment. Sequence 5 is absent. The final footer closes the stream. |
| Publication interrupted | A real filesystem error left the sealed packet intact. A separate publisher process exited after syncing the immutable segment and before replacing the manifest. On retry, the publisher adopted identical bytes, updated the manifest once and acknowledged the original packet. An existing file with different bytes was preserved. | Comparing bytes and lengths against the manifest detects a changed file. Missing, reordered, wrong-run, wrong-process, discontinuous and impossible-drop controls were rejected. |
| Writer terminated after checkpoint | The q process was killed after its first checkpoint and a later booking. Its reported sequence had reached 4 immediately before SIGKILL. The persisted manifest exposed only sequences 1–2. A fresh business read found quantities 19 and 23. | The original process has an unmatched entry. Later attempts and losses are unknown to the reader. A later process with its own identifier starts at sequence 1 and closes only its own call. |
| Reused writer identity | A fresh q using the old process identifier produced identical first-segment bytes under a different session. Its publication failed. A stale ack, and a matching token accompanied by different bytes, also failed. | The crashed stream remained exactly as recorded after a separate process with a fresh ID published its own segments. |

The protocol was frozen in `8937aaa`. Two complete native q 4.1 runs produced byte-identical evidence, including the independent ledger readbacks and both crash controls. The ordinary importer and reducer were separately exercised against isolated Atlas commit `e5b8ac95ec8da6dd51f345c1e6c5d6fc6ce49d8a`. An earlier reader called the first checkpoint “checkpoint #2” because its last attempted sequence was 2. The corrected warning gives both numbers and states that later attempts and losses are unknown. [Earlier reader result](numbering-before.json) The receipts bind the synthetic Git revision, original manifests and segment bytes. [Protocol](protocol.json) · [Manifest at the moment of the q crash](recorded/crashed/at-crash.json) · [Manifest after restart](recorded/crashed/manifest.json)

## Reproduce

The ordinary reader check uses the archived native output and builds a temporary deterministic Git fixture. From the Atlas repository root, choose a fresh directory.

```sh
unshare -Urn python3 examples/recording_segments/qualify.py --atlas ./qatlas \
  --dest /tmp/atlas-segment-qualification > /tmp/atlas-segment-result.json
python3 -m unittest discover -s examples/recording_segments -p test_publisher.py
```

To repeat the native run, use a locally licensed q executable and a fresh output path. The native harness uses private temporary working directories, signal-controlled disposable processes and the existing q license setup.

```sh
python3 examples/recording_segments/experiment.py --q /path/to/q --dest /tmp/atlas-native-segments
diff -qr examples/recording_segments/recorded /tmp/atlas-native-segments
```
