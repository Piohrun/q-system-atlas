# What the buffered recorder costs on native q IPC

This workload uses one disposable q publisher and one q subscriber listening on an ephemeral IPv4 loopback port. Both run locally. There is one synchronous request in flight. The subscriber accepts a new integer business key, appends a known value, and acknowledges the key. Every seventeenth business key is retried immediately with the same value and a fresh attempt ID. The subscriber recognizes the duplicate and sends a distinct acknowledgement. The publisher deliberately issues the retries. No network outage is injected.

The control loads the business callbacks alone. The full and capped runs load two wrappers using the existing bounded buffer from `examples/instrumentation/probe.q`. Both send the same payloads, synchronously await each acknowledgement, and make the same independent read of subscriber state after the publisher finishes. A fresh pair of workers and a loopback handshake precede each measured window. The three modes rotate across three blocks and the two target rates alternate in order.

## Recorded outcome

Native q 4.1 dated 2026-05-01 ran 18 cases on a shared x86-64 Linux host. Each case acknowledged 271 attempts, including 15 retries, and the independent subscriber read contained the same 256 unique keys in the same order. All 256 values matched the expected formula and summed to 4,847. The full acknowledgement vector, including all 15 duplicate acknowledgements, matched the oracle. [Recorded subscriber state and client replies](observed/streams/application.json) · [All run timings and receipts](observed/measurements.json)

| Requested attempts/s | Mode | Achieved attempts/s | Paced window, ms | Median round trip, µs | Within-run p95, µs |
| ---: | --- | ---: | ---: | ---: | ---: |
| 400 | Control | 399.984 | 677.528 | 27.955 | 195.683 |
| 400 | Retain all | 399.957 | 677.572 | 71.061 | 237.302 |
| 400 | Cap at 32 | 399.965 | 677.559 | 66.761 | 187.815 |
| 2,000 | Control | 1,999.652 | 135.524 | 23.057 | 61.611 |
| 2,000 | Retain all | 1,999.035 | 135.565 | 55.586 | 192.829 |
| 2,000 | Cap at 32 | 1,999.232 | 135.552 | 51.598 | 79.145 |

Each cell is the median of three runs. The p95 within a run is the nearest-rank 95th percentile across 271 attempts. The sender uses q's wall clock and waits for cumulative target deadlines. The paced window includes waiting. Round-trip measurements start immediately before calling the selected sender function and end at acknowledgement, including local recording, transport and remote handling. Pacing can hide latency changes in achieved rate. This sample describes these short, serialized loopback exchanges on this host. It provides no production rate limit.

With full recording each worker retained all 271 ordered boundary events. In capped mode each worker retained 32, reported 239 drops in its finish record and matched exactly 32 send/receive pairs by peer and correlation ID. Neither mode had an unmatched retained event. The capped stream leaves 239 transfers without paired trace evidence. Their acknowledgements and resulting rows are independently visible. The plain control emitted no probe files. [Full sender](observed/streams/retained/sender.jsonl) · [Full receiver](observed/streams/retained/sink.jsonl) · [Capped sender](observed/streams/capped/sender.jsonl) · [Capped receiver](observed/streams/capped/sink.jsonl)

### Export cost

The workers serialize their buffers and write the JSONL files after the measured application window. At the 2,000-attempt target the full sender took median 0.410 ms to encode and 0.080 ms to write. The full receiver took 0.918 ms and 0.086 ms. For capped recording these times were 0.057 ms and 0.057 ms at the sender, and 0.054 ms and 0.035 ms at the receiver. The write timing covers q's file write and close, with ordinary filesystem buffering and no durability barrier. The archived samples include both rates and both workers.

## Reproduce

Verify the archived business state, evidence prefixes, exact loss counts, source hashes, achieved rates and summary statistics without q or a network connection.

```sh
python3 examples/ipc_rate/verify.py
```

With a licensed local q executable, collect a fresh sample. A local installation may require access to its license service. The test traffic itself stays on loopback. The temporary workers never read a team repository.

```sh
python3 examples/ipc_rate/measure.py --rates 400 2000 --keys 256 --cap 32 --blocks 3 \
  --streams ./rate-streams > ./rate-measurements.json
python3 examples/ipc_rate/verify.py --report ./rate-measurements.json --streams ./rate-streams
```

Retained event and application bytes agreed across every repetition with the same retention setting. The archive stores one copy of each distinct stream. The measured timings will vary on a fresh run.
