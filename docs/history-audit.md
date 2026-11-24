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

### Why the parser withheld those historical texts

Follow-up inspection grouped the 14 grammar recoveries into six distinct Git blobs across five paths. Each first subsequently indexable version parsed with the same grammar. Thirteen original synthetic scripts tested the corresponding syntax with both Atlas and the native q 4.1 script loader (build 2026.05.01). Each synthetic script only defines small local functions or data. Seven were accepted by both and six were rejected by both. No public q program was passed to the native loader. [Immutable blob results and native outcomes](../examples/history_audit/recoveries-first.json) · [Reproducible controls](../examples/history_audit/check_recoveries.py)

| Source | Git evidence and native controls |
|---|---|
| [TorQ timer](https://github.com/DataIntellectTech/TorQ/commit/d1a45998b6a363efbff19cb5e7a5e11c40b1f8fd) | A later line restored the function's closing brace before the next definition. The synthetic truncated form failed. Completing the function before the flush-left comment passed. |
| [TorQ dataloader](https://github.com/DataIntellectTech/TorQ/commit/260c254762f49adceb6385cc95df2f8209901cbe) | The repair indented a live `if`, indented comments and added separators. The native loader accepted a flush-left comment followed by an indented command. A flush-left live command in the same lambda failed. A separate indented form without explicit separators was syntactically accepted; that alone says nothing about its runtime result. |
| [TorQ reference check](https://github.com/DataIntellectTech/TorQ/commit/bd3e7c6d2473c5fd9a6a650c541282b774455b0a) | Two consecutive revisions ended inside a lambda. A later commit added its closing brace. The analog with the same incomplete ending failed. |
| [KX CSV utility](https://github.com/KxSystems/kdb/commit/439b90c3228e6b16e281cb1a108c26d1124013f9) | A partial expression with unmatched closing delimiters appeared after the completed function. A later version removed the repeated tail. The synthetic malformed and complete forms gave different loader results. |
| [KX help](https://github.com/KxSystems/kdb/commit/9ca703d07eff491ac4c089ff10deed658141be2b) | Two blobs across nine revisions had fragments of earlier strings and list syntax appended below the assignment to the help function. Native q rejected a standalone synthetic partial-string tail. |

The other 572 file-revisions were excluded by the original whole-file text check. Four distinct `e/c.q` blobs account for 571. Each contains seven non-UTF-8 bytes and zero NUL bytes. A single `e/._csvguess.q` blob contains both invalid UTF-8 and NUL bytes. These input exclusions are separate from the syntax results above.

```sh
python3 examples/history_audit/check_recoveries.py --torq /staged/TorQ.git \
  --kx-samples /staged/kdb --native-q "$(command -v q)"
```
