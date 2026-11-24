# What does durable rotation cost, and how much evidence survives?

At **512 bookings per second**, periodic checkpoints retained all 1,536 events in every run. A single final flush retained 64. At **2,048 bookings per second**, ordinary rotation kept all events in three runs and 976 in the fourth. The business still processed every booking. An application keeping pace can hide substantial trace loss.

The experiment used native q 4.1, build 2026.05.01, on an x86-64 Intel Core Ultra 7 155H with local Btrfs, Linux 7.3.4 and Python 3.15.2. It ran 32 fresh application processes in the registered counterbalanced order. Each appended 96 batches of 16 rows, recalculated count, net quantity and notional for eight desks over the growing ledger, and wrote the business state after every batch. A fresh native q reader reopened each final file. Across the 32 runs, all 49,152 booking rows and every desk aggregate matched the independent oracle. All 32 final files had identical bytes. [Registered protocol](protocol.json) · [Native business code](business.q) · [Independent results](qualification.json)

## Four repetitions per cell

Application rate measures the paced run through the last business reply. All-in rate includes the final verified file publication and acknowledgement. Active q time is the sum of wall time spent inside the 96 booking batches. Timing columns show medians. The event column gives the range across all four repetitions.

| Offered bookings/s | Recorder | Events retained / 1,536 | Active q time, ms | Last business reply, bookings/s | Through durable finish, bookings/s | Final drain, ms |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 512 | Probe-free | — | 54.4 | 511.8 | 511.8 | <0.1 |
| 512 | Single final flush | 64 | 62.0 | 511.8 | 509.0 | 16.9 |
| 512 | Rotate | 1,536 | 70.4 | 511.8 | 509.4 | 14.3 |
| 512 | Rotate, delayed publisher | 1,536 | 69.4 | 511.8 | 496.7 | 91.3 |
| 2,048 | Probe-free | — | 44.7 | 2,046.0 | 2,046.0 | <0.1 |
| 2,048 | Single final flush | 64 | 54.8 | 2,045.5 | 1,999.4 | 17.1 |
| 2,048 | Rotate | 976–1,536 | 53.3 | 2,045.7 | 2,012.6 | 12.3 |
| 2,048 | Rotate, delayed publisher | 576 | 49.6 | 2,045.8 | 1,769.6 | 117.2 |

Ordinary rotation recovered 1,472 additional events per run at the lower rate. It added a median 17.0 ms of active q time against the paired probe-free run. At the higher rate it recovered 912–1,472 additional events and added a median 9.2 ms of active q time against the paired control. All 32 runs met the preregistered 95% threshold on application rate. Regular pacing and overlapping background publication made business throughput less sensitive to recording cost here.

**The 976-event run matters for sizing the buffer.** Segment 8 took 35.6 ms to publish and segment 9 reported 16 drops. Segment 9 then took 288.0 ms to publish. Segment 10 covered 608 attempted markers, retained 64 and reported 544 drops. Those two segments account for every lost marker in that run. The recorded publisher interval includes locking, immutable writes, manifest update, directory and file sync, and rereading bytes. It does not identify which operation caused the delay. The original segment footers and stage timings are retained for inspection. [Original manifests and JSONL segments](recorded/raw-traces.zip) · [Per-run and per-segment timing samples](recorded/timings.json.gz)

The recorder can keep one sealed packet and one active buffer. At the offered rates, 64 new bookings arrive in roughly 125 ms or 31 ms. Adding a 75 ms delay on the publisher thread let the slower schedule retain every marker. At the faster schedule it retained **576 of 1,536**, or 37.5%, in each repetition. In these runs marking the stream complete meant the final segment was acknowledged. Each dropped count still matters.

## Where the time went

The probe-free run loaded only the business code and the common timing wrapper. Both recording modes used the original native recorder, the same metadata checks, an actual durable local publisher and q's byte-checked acknowledgement. Native q’s batch timer uses `.z.p` and includes the business write plus any marker work. Python separately measured batch round trips, preparation with JSON transfer, actual file publication, injected waiting and acknowledgement. Startup, manifest initialization, final cold oracle reads and subsequent Atlas import were outside the timed window.

At 512 offered bookings/s, ordinary rotation spent a median **125.4 ms** across prepare round trips, **191.0 ms** inside durable publication and **19.7 ms** across ack round trips over the entire run. At 2,048/s those figures were 121.1, 173.6 and 17.4 ms respectively. Publication overlapped application work. The intervals cannot be added to predict end-to-end latency. The rotated mode sometimes finished a few milliseconds earlier than the single-flush mode because its final drain was shorter. The data do not establish a general throughput gain or a production capacity.

The driver submitted batches at absolute deadlines, retained overdue work and checked the publisher between batches. One publisher thread performed actual syncs. Delayed runs added a 75 ms sleep on that thread before each publication, including the final segment. There was no artificial delay on the q application thread. This experiment describes a paced synthetic workload using the local command-pipe transport and this filesystem. It did not measure live IPC, storage power loss or production tail latencies.

## Reproduce

The archived proof requires Python, Git and the Atlas CLI. It re-creates the two exact q source inputs and the unchanged recorder and timing wrapper in a deterministic Git revision, validates the original manifest and segment bytes, and runs normal `import-trace` and `trace` commands for all 24 recording runs. The frozen reader was `e5b8ac95ec8da6dd51f345c1e6c5d6fc6ce49d8a`. The 324 imported segments accounted for all 36,864 attempted events as 20,688 retained and 16,176 dropped. Each retained sequence and booking ID agreed with the original ledger. [Archive digests](recorded/receipts.json) · [Independent verifier](qualify.py)

```sh
unshare -Urn python3 examples/recording_rate/qualify.py --atlas ./qatlas \
  --recorded examples/recording_rate/recorded > /tmp/atlas-booking-grade.json
python3 -m unittest discover -s examples/recording_rate -p test_recording_rate.py
```

To remeasure with a licensed local q, choose fresh directories on the filesystem being tested. The optional `--smoke` flag uses eight batches and one repetition per cell. The archived timings come from the full run. No other sustained Atlas benchmark was scheduled during its measured window.

```sh
python3 examples/recording_rate/harness.py --q /path/to/q --dest /scratch/booking-run
unshare -Urn python3 examples/recording_rate/qualify.py --atlas ./qatlas \
  --package /scratch/booking-run --recorded /scratch/booking-archive > /scratch/booking-grade.json
```
