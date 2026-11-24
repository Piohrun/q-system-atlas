# Can a reviewer trust a citation after switching revisions?

The historical audit indexed every first-parent commit through the two public revisions below. It then repeated the analysis in reverse order using the same disk cache. The source inventory, query sites, diagnostics and other measured evidence agreed for each of the 1,110 commits. Three additional revisions per repository also agreed when parsed independently with an empty cache. The public q programs were read as Git blobs. Only the Atlas analyzer ran.

| Corpus | Commits | q file-revisions | Function-revisions | Query occurrences | Table literal occurrences | Withheld file-revisions |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| [TorQ](https://github.com/DataIntellectTech/TorQ/tree/e901a32e044f14b7d3b3a6a117119ed8c6b36f99) | 531 | 59,580 | 375,730 | 241,529 | 40,531 | 4 |
| [KX public samples](https://github.com/KxSystems/kdb/tree/1daebf73349199b1318649fc2c5656cab2b4a7f2) | 579 | 22,115 | 50,755 | 100,490 | 17,367 | 582 |

A file present for 20 consecutive commits contributes 20 file-revisions. Every measured named-function excerpt matched the corresponding bytes at its declared Git span. Every checked query, table literal and column declaration had a nonempty, decodable source range. For each commit, Atlas hashed eight inventories separately before comparing results. They cover files, definitions, top-level statements, load contexts, literal schemas, query sites, unresolved sites and diagnostics. Stable output can still contain a consistently wrong interpretation of q. Separate frozen semantic questions measure that risk. [Static accuracy and native checks](static-acceptance.md)

### What was withheld

TorQ had four withheld files across four revisions. The parser reported recovery in one revision each of `code/common/timer.q` and `code/common/dataloader.q`, and in two revisions of `code/dqc/refdatacheck.q`. KX had 571 revisions containing the non-UTF-8 file `e/c.q`, nine occurrences of parser recovery in `d/help.q`, one in `e/csvutil.q`, and one non-UTF-8 `e/._csvguess.q`. These are input or parser limitations. The public programs were never loaded to decide whether the recovered syntax would execute.

### Reproduce using staged repositories

Use Atlas commit `72a641a`, the matching prepared q grammar and Tree-sitter 0.26.11. Run in an environment with no network access. The command reads local Git objects for the full first-parent chain, which must already be present. The extractor fingerprint was `ebd20330e72425a6fe7a94d6a0aa5aaa88704564b0dba352b9aec054f481a928`. Later rules can produce different findings.

```sh
python3 examples/history_audit.py --repo /staged/TorQ.git \
  --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 --progress > torq.json
python3 examples/history_audit.py --repo /staged/kdb \
  --ref 1daebf73349199b1318649fc2c5656cab2b4a7f2 --progress > kx.json
```

Each compressed JSON report includes the commit, counts, withheld paths and evidence digest for every revision, along with the three independently rebuilt commits. To inspect or compare it, use `gzip -dc FILE.json.gz`. The TorQ inventory digest begins `2120f59e6519` and the KX digest begins `a5b55b2f1bce`. [TorQ raw results](../examples/history_audit/torq-first-parent.json.gz) · [KX raw results](../examples/history_audit/kx-first-parent.json.gz) · [Audit program](../examples/history_audit.py)
