# Cross-platform audit of historical q source citations

The question is whether Atlas points to the same q bytes on both supported reader environments, including after a parser cache has seen newer revisions. Run this protocol offline with immutable local Git objects. It covers every first-parent revision through the registered head of each public corpus.

| Corpus | Head | Expected revisions | Two-revision smoke slice ending at |
| --- | --- | ---: | --- |
| KX kdb examples | `1daebf73349199b1318649fc2c5656cab2b4a7f2` | 579 | `1daebf73349199b1318649fc2c5656cab2b4a7f2` |
| TorQ | `e901a32e044f14b7d3b3a6a117119ed8c6b36f99` | 531 | `a3badfbf3596032eb1d911121f223952327dbdd2` |

## Conditions

1. Export the exact Atlas commit to an empty directory with `git archive`. The unmodified frozen auditor's `inspect(snap, check_derived=True)` supplies its ordinary per-revision evidence digest, counts, withheld files and prefix coverage. The driver hashes both scripts, the parser library, parser manifest and tree-sitter CLI. Use the same CLI binary and parser library on Fedora x86-64 Python 3.15 and EL9 x86-64 system Python 3.9. Record platform and Git versions.
2. For each platform and corpus, start with an empty SQLite parser cache. Visit every commit oldest to newest and then newest to oldest with the same SQLite cache and independent in-memory state. Recheck the oldest, middle and newest with separate parser sessions and no SQLite cache. A two-revision smoke has two distinct fresh checks. Start each platform/corpus combination in a fresh scratch directory.
3. Compare all four classes of derived source spans against immutable Git blob bytes. Record each site's file path, Git blob, containing name when supplied, half-open UTF-8 byte coordinates and SHA-256 of the exact raw slice. Sort these records per class and hash a canonical JSON array. Retain duplicate occurrences. For each class the independent byte-slice count must equal the frozen auditor's count. Check that a span in a partially readable file ends within the verified prefix. The frozen auditor separately checks function excerpts, qSQL ranges and declaration ranges, and records analyzer limitations and omitted clone bodies.
4. Require each forward, reverse and selected fresh result to agree for each revision. Require both platforms to match for every full row, including withheld files, counts, normal audit digest and all four Git-slice digests. Withhold a corpus pass on a missing Git object, unequal denominator, unreadable claimed range, wrong version, or disagreement. Keep release and comparison evidence separate from human outcome or q runtime claims. Public programs are read as source only.

## Reproduction

First export the candidate into a fresh directory, then point the following environment variables at staged local inputs. `ATLAS_COMMIT` is its full Git ID, `ATLAS` its archive, `REPO` one public checkout or bare repository, `PARSER` a verified Atlas parser directory, and `CLI` the EL9-compatible tree-sitter binary. Set `SCRATCH` to a writable directory, `PODMAN` to the local Podman command or wrapper, and `IMAGE` to the locally available immutable EL9 image ID. Use the same driver in both sessions. The Fedora invocation uses an isolated network namespace. EL9 mounts all application, corpus and parser inputs read-only, with disposable writable scratch.

```sh
examples/history_audit/run_platform.sh fedora kx > kx-fedora.json
examples/history_audit/run_platform.sh el9 kx > kx-el9.json
python3 examples/history_audit/qualify_derived.py compare \
  --fedora kx-fedora.json --el9 kx-el9.json --rows kx-derived.json.gz > kx-derived-summary.json
```

Repeat with the TorQ repository and corpus name `torq`. To exercise just the registered smoke, append `--ref <slice-head> --last 2` to both platform runs. All generated raw reports and SQLite files can stay in scratch. The compact compressed rows and summary allow offline verification. Earlier historical receipts remain under their original names.

[Existing auditor](../history_audit.py) · [Original static acceptance](../../docs/static-acceptance.md) · [EL9 parser and CLI qualification](../enterprise_linux/README.md)

To check a saved pair without Git, Atlas or tree-sitter, run `python3 examples/history_audit/verify_derived.py --summary kx-derived-summary.json --rows kx-derived.json.gz`. The verifier rebuilds both inventory digests, all traversal digests, totals, endpoints, revision count and fresh selection from the retained rows. A matching receipt establishes reproducibility for these inputs. It cannot identify unreported source sites or validate human understanding.

The frozen auditor's `timer_declarations` count covers direct command and callback records in `snapshot.timer_sites`. The timer review also displays timer facts from top-level startup expressions, including guarded literal `system` calls. The ordinary historical digest includes the containing startup records. A separate pass checks the exact timer operand and enclosing guard spans from every eligible, distinct q blob in the first-parent histories. Each revision has its own path/blob digest even when it reuses an earlier object. It reports occurrences per file-revision, with separate totals for guarded sites and their enclosing guards. [Startup timer span check](startup_timer_spans.py)

Run the supplement in each isolated platform session as `python3 startup_timer_spans.py --atlas /staged/atlas --repo /staged/corpus --corpus torq`, with the same verified CLI on PATH, the same `QATLAS_PARSER_DIR`, and `qualify_derived.py` next to the supplemental script. Repeat with corpus `kx`. Compare the complete JSON before retaining one copy. [Results and measured scope](derived-rc2/README.md)
