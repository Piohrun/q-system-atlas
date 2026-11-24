# Find the q statements that took time

A qprof export gives an engineer completion counts and two elapsed times for each reported closed-line group. The Atlas viewer opens the exact old or new q expression when the runtime function and source file can be verified. Use **Native qprof statement groups** in a review bundle or follow the profile link on a changed or unchanged function. Within a function, groups with usable timing appear in descending own elapsed time.

```sh
./qatlas qprof rows.json
./qatlas qprof rows.json --metadata capture.json --repo /path/to/app --ref REV --format json
./qatlas bundle --repo /path/to/app --base OLD --head NEW --out review \
  --base-qprof base/rows.json base/capture.json \
  --head-qprof head/rows.json head/capture.json
```

The first command reads the profiler’s raw JSON export without a repository, q, compiler or model. Supplying metadata enables source matching with the ordinary offline parser. Repeat either bundle option to attach distinct process/run pairs. The bundle includes `qprof.html`, a JSON equivalent at `data/qprof.json`, and original byte receipts in the change review.

## Read a group

| Field | Interpretation |
| --- | --- |
| `Count` | Completions recorded for this closed group. Two expressions on one physical line can share one count. A completed `if` group alone says nothing about how often its inner branch ran. |
| `Total` | Elapsed timespan for the group including subcalls. |
| `Own` | Total with the recorded time in instrumented subcalls subtracted. |
| `Pct` | Upstream’s displayed percentage, carried through in JSON. |
| `Line`, `Stmt` | Native zero-based group index and clipped display text. The index can point to the start of a region containing comments or blank lines. The display can repeat across groups. |

The pinned qprof measures `.z.n` around instrumented work. Atlas parses the native q timespans to integer nanoseconds and keeps their original strings, including nine fractional digits. Elapsed time includes waiting and instrumentation overhead. A signalled event can affect upstream subcall accounting. A signed or internally inconsistent reading retains its original values and is labelled in the report. qprof exports only groups with positive completion counts. If a function appears in the metadata with no completion rows, the viewer displays that separately. [Pinned profiler source](https://github.com/LeslieGoldsmith/qprof/blob/4d48be20f093337f0d88f842a0b1565b8abbb95c/prof.q#L106-L139) · [Instrumentation clock and group boundaries](https://github.com/LeslieGoldsmith/qprof/blob/4d48be20f093337f0d88f842a0b1565b8abbb95c/prof.q#L191-L255)

In the included native example, qprof group 0 for `.risk.quote` starts at physical source line 4 after the header and a comment. Group 5 covers two q expressions on line 8. Its count fell from two to one in a workload of three quotes after the early-return threshold changed. The two subsequent statements with display text `repeated:spr` resolve to different source lines. The evidence includes business outputs from before instrumentation, during instrumentation and after restoration. [Synthetic workload](../examples/qprof/worker.q) · [Original base rows](../examples/qprof/recorded/first/base/rows.json) · [Original head rows](../examples/qprof/recorded/first/head/rows.json)

## Capture and source identity

Atlas reads the open-source Leslie Goldsmith qprof `.prof.data` format. Obtain the profiler separately if producing new recordings. The licensed q executable and upstream profiler are optional development or collection tools. Atlas can read archived results on a disconnected analyst machine. [Profiler revision and Apache 2.0 license](https://github.com/LeslieGoldsmith/qprof/tree/4d48be20f093337f0d88f842a0b1565b8abbb95c)

Save the original JSON produced by `.j.j .prof.data names`. The companion metadata records its byte SHA-256, the application revision, run, scenario, writer process, q runtime, profiler revision and `.prof.LL` display limit. Map native filenames to exact Git paths with full source SHA-256. Capture the name, native origin file and line, and SHA-256 of the original lambda text **before enabling instrumentation**. A signed build receipt or repository filename alone cannot identify a binding replaced after loading. A complete synthetic producer and two independent native capture pairs are included. [Example capture metadata](../examples/qprof/recorded/first/base/capture.json) · [Source identity and native driver](../examples/qprof/observe.q) · [Original native stdout](../examples/qprof/recorded/first/base/native.json)

Source mapping requires the matching application revision and original export receipt, a matching Git file, an unambiguous named lambda at the recorded origin and a matching original body digest. On the measured q 4.1 (2026.05.01) release, the loader normalizes CRLF and the first continuation-line tab. Atlas can verify the exact digest after that narrow transformation and discloses when it used it. Other tabs, repeated spaces and quoted content stay significant to the original function identity. The pinned profiler subsequently replaces physical tabs, including tabs inside quoted strings. Native controls returned a tab before profiling, a space during profiling and a tab after restoration. The report flags that case for verified functions. A profiler run can change program behaviour. [Independent native controls](../examples/qprof_verification/)

For a verified lambda, Atlas uses outer q expressions and closing delimiters to find the native group, then checks the clipped leading expression. Unsupported profiler revisions, stale source or lambda digests, ambiguous definitions, unsupported groups and display disagreements leave the measurements visible with the specific reason. Source links always refer to a one-based UTF-8 byte column in the committed file. The command accepts up to 100,000 raw groups, 4,096 declared functions and 32 MiB per input file. A bundle accepts up to 32 runs per revision.

## Replay the evidence

```sh
python3 examples/qprof/check.py --work /tmp/atlas-qprof-review
unshare -Urn sh -c 'ip link set lo up && python3 examples/qprof/check.py --firefox'
python3 examples/qprof/capture.py --profiler-repo /path/to/pinned-qprof --out /tmp/new-qprof-run
```

Use new work directories. The first two commands rebuild the original two revisions and import fixed inputs. The capture command runs a disposable synthetic workload in a fresh licensed q process for each revision. Native times vary between runs. The registered demonstration reproduced the same counts, source positions, body identities and business results in both measured pairs. The browser check follows review and function links, inspects counts and times, visits original Git source and restores the evidence page with Back. [Registered study](../examples/qprof/protocol.json)
