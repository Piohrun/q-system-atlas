# Find a changed call route when the function profile looks the same

The base worker calls `.route.a` through `.route.left`. The head worker calls it through `.route.right`. In five native processes per revision, each of the four routing functions appeared in exactly five of ten snapshots. Their individual profiles stayed at 50%. The caller and callee pairs tell the reviewer which route changed.

| Adjacent named frames | Base, each of five runs | Head, each of five runs |
| --- | ---: | ---: |
| `.route.left` → `.route.a` | 5/10 | 0/10 |
| `.route.left` → `.route.b` | 0/10 | 5/10 |
| `.route.right` → `.route.a` | 0/10 | 5/10 |
| `.route.right` → `.route.b` | 5/10 | 0/10 |
| `.route.a` → `.sample.spin` | 5/10 | 5/10 |
| `.route.b` → `.sample.spin` | 5/10 | 5/10 |

The parent requested five snapshots in each of two phases. The proportions reflect that schedule. They measure observed frames in these 100 snapshots. They do not measure the cost, execution count or throughput of a function. The second acquisition added two fresh runs to each three-run series to meet the five-run comparison threshold. All ten captures came from distinct native process IDs. [Registered questions](protocol.json) · [Supplementary acquisition](repeats.json) · [Recorded native captures](recorded) · [Qualification results](qualified.json)

## Repeat the comparison

These commands use the archived q observations. The terminal report includes the share and sample denominator for each process. In a full offline bundle open **Sampled calls across revisions** or follow the link from the changed routing function. Each base or head definition opens at its own Git revision.

```sh
python3 examples/stack_routes/capture.py --repo /tmp/atlas-route-app
./qatlas stack-routes --repo /tmp/atlas-route-app --base HEAD~ --head HEAD \
  --workload examples/stack_routes/workload.json \
  --base-run examples/stack_routes/recorded/route-base-*.json \
  --head-run examples/stack_routes/recorded/route-head-*.json
```

For an ordinary bundle pass `--base-stack-samples FILE` or `--head-stack-samples FILE` for each capture and `--stack-workload FILE` for the shared descriptor. The existing `--stack-samples FILE` option attaches a head capture. The source browser links both the comparison and the individual stack pages. Review JSON records each supplied capture’s original SHA-256 and byte count. To exercise these links in a locally staged Firefox, enable loopback inside a private network namespace.

```sh
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/stack_routes/check.py --browser'
```

To collect fresh samples supply a separately licensed Linux q executable. The collector uses the same binary for its synthetic parent and child. It verifies the sampler hash against the workload descriptor. Each run creates a fresh checkout and child. Runtime version, raw frame order, source digests, process instance and run ID are retained in the capture. The experiment host required its configured q license service for fresh process starts.

```sh
python3 examples/stack_routes/capture.py --q /path/to/q --out /tmp/new-route-samples
```

The same comparison works from one transferred SQLite store, with both the Git checkout and raw captures absent. The three-writer check attached the ten captures independently through the released RC1 writer, the RC2 candidate and the later writer. In a fresh filesystem containing only Python, system libraries, Atlas and the read-only database, the RC2 and later observations reproduced the entire raw comparison, including all six pairs, every denominator, every source site and all ten capture receipts. Selecting RC1 kept all ten run identities and yielded no recorded adjacency. Mixing RC1 and current rows left the historical numerators unknown. [Detached CLI instructions](../../docs/stored-observations.md) · [Frozen controls](detached-comparison-protocol.json) · [Executable reproduction](compare_store.py) · [Results](detached-cohorts.json)
