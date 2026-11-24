# Can I trust this profiled q line?

A reviewer can open a changed function, select a native qprof run and see how often a group of expressions completed, its elapsed time including subcalls, and its elapsed time after instrumented subcalls were subtracted. The source link opens the measured group in the selected Git revision. Atlas can retain the original measurement when the runtime function differs from that revision.

The isolated analyzer commit was `b68593a209808a266d1ef62cccf41e9cc0193ded`. Eight questions were registered in `8a5d026` before inspecting the importer or running this workload. The independent experiment used the unchanged public `prof.q` from `LeslieGoldsmith/qprof` at `4d48be20f093337f0d88f842a0b1565b8abbb95c`, verified from its Git object. The profiler temporarily instruments function bodies, reads q's clock, accumulates counts and time, and emits only groups with a positive completion count. The original `.prof.data` export contains q timespans. The separate `.prof.report` display rounds them to milliseconds. [Frozen protocol](protocol.json) · [Pinned profiler source](https://github.com/LeslieGoldsmith/qprof/blob/4d48be20f093337f0d88f842a0b1565b8abbb95c/prof.q#L113-L145) · [Timing accumulator](https://github.com/LeslieGoldsmith/qprof/blob/4d48be20f093337f0d88f842a0b1565b8abbb95c/prof.q#L189-L210)

## What the runs showed

| Reviewer question | Observed result |
| --- | --- |
| How much time did this closed group accumulate? | On the committed CRLF capture, the group containing `preliminary:.pv.inner price` completed three times. Its raw total was 10,491 ns and its own time was 8,546 ns. Both values and the original percentage survived import. The same workload can produce different elapsed times. |
| Does a repeated label identify the expression? | Two qprof rows display exactly `repeated:p`. Their native indexes 4 and 5 locate source lines 6 and 7 in both revisions. The group at native index 6 spans the conditional at source lines 8–10. Its count belongs to the whole group. The two expressions on line 11 also share a single count of 2. |
| Is the original file enough to identify a hot-replaced function? | Two runs used identical Git/file hashes, filename, function origin and raw group index. Replacing `price+5` with `price+500` changed outputs from 6 and 7 to 501 and 502. In a second substitution even the clipped text and count stayed identical. Removing one quoted space changed the result from 8 to 7. In each case Atlas retained the measurements, withheld the mismatched function's source attribution and preserved the unchanged functions' citations. |
| Can profiling itself change a value? | With a physical tab between `a` and `b` inside a quoted string, q returned a tab untreated, a space while qprof was enabled, then a tab after restoration. This occurred under both LF and CRLF. A backslash-t escape continued to produce a tab and two ordinary spaces stayed intact. qprof replaces tab bytes while rewriting its input. The affected function's report carries the warning. |
| What if a row is absent or a timespan is invalid? | Native qprof emitted no row for the declared, unused function. Removing a measured row broke the original capture digest. With a new declared digest the shortened export exposed only the supplied groups. A negative one-nanosecond time was retained and flagged. A q null timespan exported as an empty string, a JSON null, malformed text and a duplicate native index were rejected. |

A seventh native process exercised three identical clipped conditional prefixes, at lines 3, 4 and 6 of a separate function. Two outer groups each recorded three completions. The nested conditional on line 4 had no independent count. An independent business oracle returned 0, 3 and 5. The importer linked the two rows to spans 3–5 and 6–7. [Nested source](nested.q) · [Original native export](nested-recorded/rows.json)

The native fixtures used q 4.1 build 2026.05.01. The main workload’s 44 groups came from six independent processes. A repeat reproduced source identities, counts, display strings and before/during/after business results across all six. All 44 elapsed pairs changed. The original byte receipts and full unrounded export values remain available. [Captured native outputs](recorded/receipt.json) · [Repeat comparison](repeat.json) · [Profiler's tab rewrite](https://github.com/LeslieGoldsmith/qprof/blob/4d48be20f093337f0d88f842a0b1565b8abbb95c/prof.q#L230-L237)

The public controls read immutable Git source from TorQ and kdb-tick, and searched it through the ordinary Atlas CLI. Both known helper calls resolved to the expected byte columns. An unrelated synthetic packet failed revision binding on each checkout. Viewing its raw export without metadata produced zero source-linked measurements. Neither public application ran. [TorQ source](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/tickerlogreplay.q#L214-L216) · [kdb-tick source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/r.q#L12)

## Verification and reproduction

The qualifier checks the ordinary JSON, text and HTML commands and a two-revision review bundle. Firefox 160 used private loopback only. A browser check followed the change review to the measured function and its exact Git byte, inspected the count and original checksum, exercised Back and reload, and checked the in-page explanations for unavailable attribution, shared counts and altered string behavior. This is technical workflow evidence. Human review speed, comprehension and application-level overhead remain unmeasured. [CLI grade](qualification.json) · [Firefox receipt](navigation.json)

Use Python, Git and the [prepared Atlas parser](../../docs/offline-parser.md). The archived captures can be checked without a licensed q installation. Select locally staged Git repositories containing the three pinned public revisions. From the Atlas repository root, choose a fresh destination.

```sh
export QATLAS_PARSER_DIR=/absolute/path/to/prepared-parser
unshare -Urn python3 examples/qprof_verification/check.py \
  --atlas ./qatlas --dest /tmp/atlas-qprof-verification \
  --tick /path/to/kdb-tick --torq /path/to/TorQ --profiler-repo /path/to/qprof \
  --require-correct > /tmp/atlas-qprof-grade.json

unshare -Urn sh -c 'ip link set lo up && exec python3 examples/qprof_verification/browser.py "$1"' \
  sh /tmp/atlas-qprof-verification/bundle
```

With a locally licensed q runtime, the producer makes a temporary synthetic Git project and runs the original pinned profiler there. It restores the committed source bytes before profiling a replaced function. The native runs used the installed license setup. Only the CLI import and browser checks were run inside isolated network namespaces.

```sh
python3 examples/qprof_verification/capture.py --profiler-repo /path/to/qprof \
  --q /path/to/q --dest /tmp/qprof-native-repeat
python3 examples/qprof_verification/nested.py --profiler-repo /path/to/qprof \
  --q /path/to/q --dest /tmp/qprof-nested-repeat
python3 examples/qprof_verification/repeat.py \
  examples/qprof_verification/recorded /tmp/qprof-native-repeat
python3 -m unittest discover -s tests -p test_qprof_verification.py
```
