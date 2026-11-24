# Why a warm review took longer

A reviewer with a fully populated parse cache still pays for the comparison, source links, reports and output files. The extra time between the first two internal 0.5 release candidates reproduced on the same machine in all twelve paired bundle builds. The causes differed between the two workloads.

| Six fresh warm processes per release and workload | RC1 median | RC2 median | Median paired change |
| --- | ---: | ---: | ---: |
| Public TorQ, complete bundle | 0.571 s | 0.665 s | +109 ms |
| Public TorQ, review JSON and HTML | 0.396 s | 0.437 s | +39 ms |
| One large module, complete bundle | 0.378 s | 0.457 s | +82 ms |
| One large module, review JSON and HTML | 0.229 s | 0.300 s | +69 ms |

The measured intervals were UTC on 24 November 2026. The release series ran from 18:37:07 to 18:37:29. Both release arms used Python 3.15.2, one fixed CPU, a private network namespace, the exact same input commits, a separately verified prepared parser and a fresh duplicate of its own fully populated SQLite cache. The second and every other pair reversed application and task order. All original output hashes repeated within each arm. These are warm **parse-cache** observations on a shared Linux host with an already populated OS file cache. The raw samples record CPU times, resident memory, scheduler switches, affinity, load and artifact checksums. Separate uninstrumented and instrumented runs keep profiler overhead out of the table. [Frozen protocol](protocol.json) · [Paired observations](recorded/release-pairs.json.gz) · [Summaries and hashes](qualification.json)

## Where the release difference came from

**TorQ.** RC2 reports 841 q amendment sites in lineage. Its lineage JSON grew by 833 KiB and its lineage HTML by 174 KiB. The whole bundle grew from 17,675,346 to 19,360,717 bytes. Three separate instrumented runs measured median increases of 7.7 ms building lineage, 8.0 ms rendering it and 11.1 ms in JSON encoding across the bundle. Comparing revisions added 7.5 ms in that measurement. The 59 affected TorQ functions were additions. Their executable locations required no old/new token diff.

**One large module.** Both edits changed existing functions. RC2 identifies the first changed executable tokens and reports two groups of related clone changes. The complete bundle grew by just 128,237 bytes. Producing the new executable locations took a median 27.8 ms. Revision comparison took 13.4 ms more than RC1. The separate cProfile trace located work in token extraction and the clone comparison. JSON encoding increased by only 0.6 ms in the instrumented run.

The timing buckets follow specific routines. Parent buckets exclude separately timed children, including nested JSON encoding. The chart of phase medians describes where instrumented time went. Differences between separate medians and the uninstrumented end-to-end difference need not add up. RC2 also moved preparation of the review grammar outside snapshot construction, so that time moved between orchestration and indexing buckets. [Every phase and profile entry](recorded/release-profile.json.gz) · [Release output inventory](qualification.json)

## What changed in development

cProfile identified a cost that was present in both releases. Atlas converts nonprinting and bidirectional controls into visible escape text in terminal and HTML reports. RC2’s TorQ bundle called that shared rendering helper 56,170 times. Its per-character generator ran more than 2.27 million iterations, including completion of each input. For ordinary printable strings or strings containing only printable characters plus permitted tabs or line breaks, the helper can return the original text immediately. Inputs with other controls continue through the original character-by-character conversion.

The trial changed exactly two lines of application code on the pinned development revision. The timed series ran from 18:40:01 to 18:40:21 UTC. [Integrated change](../../atlas/render.py) · [Original trial receipts](recorded/trial-pairs.json.gz)

| Six paired development measurements | Original median | Fast path median | Median paired change |
| --- | ---: | ---: | ---: |
| Public TorQ, complete bundle | 0.647 s | 0.523 s | −92 ms |
| Public TorQ, standalone review | 0.409 s | 0.322 s | −78 ms |
| One large module, complete bundle | 0.442 s | 0.364 s | −78 ms |
| One large module, standalone review | 0.290 s | 0.267 s | −27 ms |

The fast path improved every complete-bundle pair. One of the six large-module standalone review pairs ran 27 ms slower. Peak warm complete-bundle RSS was 105.6 MiB on TorQ and 77.9 MiB on the large module after the change. Times for future development revisions can also reflect independently added functionality.

All 11 TorQ bundle files and all 9 large-module files matched byte for byte after substituting the sole expected change, the analyzer rules digest. Five occurrences of the digest changed in each bundle. The original standalone HTML reviews matched exactly and each standalone JSON file matched its own bundle’s verified review data. The safety check also compared 1,122,816 inputs against the previous reference semantics, including every one of Python’s 1,114,112 Unicode code points and mixed text. [Output and Unicode checks](recorded/byte-equality.json)

The existing resource gates were rerun on three separate cold/warm pairs, with their original limits. On TorQ the bundle medians were 4.267 s cold and 0.482 s warm, peak 112.6 MiB. All six TorQ task/cache combinations passed their original time and memory limits. On the large module, bundle medians were 2.656 s cold and 0.344 s warm, peak 119.5 MiB. These gate samples are separate from the paired timings above. [TorQ raw readings](recorded/torq-envelope-raw.json.gz) · [TorQ gate](recorded/torq-envelope.json) · [Large-module gate and citations](recorded/large-envelope.json)

## Repeat

Use Linux with Git, Python, the normal offline parser prerequisites and a previously staged TorQ history containing both commits in the protocol. The original run pinned CPU 2. Select one available CPU on your machine. Start with new directories. Generate the large module using the existing fixture tool if it has not been staged. [Large module fixture and exact commits](../large_module/README.md)

```sh
unshare -Urn taskset -c 2 python3 examples/performance_changes/paired.py \
  --atlas . --root /tmp/atlas-release-pairs --torq /path/to/torq.git --large /path/to/large-module \
  --arm rc1 29e5b244a88a3b8eb024c696fad53d5d9ab02afa \
  --arm rc2 8b5627a199e74aa9acb4ff172221be7389799d51

unshare -Urn taskset -c 2 python3 examples/performance_changes/diagnose.py \
  --root /tmp/atlas-release-pairs --torq /path/to/torq.git --large /path/to/large-module --names rc1 rc2

unshare -Urn taskset -c 2 python3 examples/performance_changes/paired.py \
  --atlas . --root /tmp/atlas-render-pairs --torq /path/to/torq.git --large /path/to/large-module \
  --arm before a87c7fb763622d21bcdea2d15745f33a9c6cd9f8 \
  --arm after 'a87c7fb763622d21bcdea2d15745f33a9c6cd9f8!0905ae2'

python3 examples/performance_changes/compare_output.py --series /tmp/atlas-render-pairs
python3 examples/performance_changes/summarize.py --release /tmp/atlas-release-pairs --trial /tmp/atlas-render-pairs
```

The `BASE!PATCH` notation applies only the application patch to the original development tree. This reconstructs the exact sources of the isolated trial without unrelated intervening development commits. Reproducibility concerns the fixed inputs, output bytes and test method. Wall-clock times and memory readings reflect the machine used for each run.
