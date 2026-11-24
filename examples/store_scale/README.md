# Measure a detached evidence lookup

One task builds a portable SQLite evidence store from both commits of the 1,024-file synthetic project. Another transfers the database to an analyst’s directory and retrieves an actual old predicate, its replacement, 5 members on a later page of a 384-member catalogue entry, and two walkthrough steps. A wrong process and a nonexistent symbol must give empty answers. Source rows must name the correct Git blob and excerpt on both revisions.

Three fresh trials each start with a new store, an empty parse cache and no network interface beyond loopback. Queries use the ordinary CLI with an empty executable PATH, no source directory argument, and the working directory set to a fresh directory containing only the copied, read-only store. Capture wall time, maximum per-process resident memory (Linux), database size and canonical JSON hashes. Confirm the copy's hash remains identical after querying and compare answers between trials. A build has a 60-second median budget and each query has a 2-second median budget, including opening the database and validating it. Per-process RSS and database size limits are 512 MiB. Filesystem pages can be warm. No human latency or comprehension claim follows from these timings. [Frozen checks and budgets](protocol.json) · [Synthetic corpus](../scale_corpus/README.md)

The registered trials on Atlas `1018f87` built both revisions in a median 5.66 s. Each copied database occupied 51,089,408 bytes. Sparse queries, both source revisions, the walkthrough and the negative controls took 0.19–0.21 s by median. The later page of 384 catalogue members took 0.27 s. All six answers had stable hashes across the three trials. The largest reported process RSS was 56,812 KiB. These runs used a Linux x86-64 shared workstation. [Measured samples](observed-1018f87.json)

```sh
python examples/scale_corpus/generator.py --repo /tmp/atlas-store-corpus
unshare --user --map-root-user --net -- env QATLAS_PARSER_DIR=/staged/parser \
  python examples/store_scale/measure.py --atlas /staged/clean-atlas \
  --repo /tmp/atlas-store-corpus --output /tmp/atlas-store-observations.json
```
