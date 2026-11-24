# Do q source citations survive a change of revision and platform?

All 1,110 per-revision evidence rows agreed on Fedora 45 with Python 3.15.2 and the EL9 userland with system Python 3.9.25. On each platform, traversing the complete first-parent histories in reverse reproduced every row from the forward traversal. The inputs are the same Git blobs, Atlas rules, tree-sitter executable and grammar library. A matching row means both machines located the same measured source ranges and produced the same evidence on that revision. It gives a reviewer a way to verify a transferred report independently. [Protocol and reproduction](../derived-protocol.md)

| Measured file-revision occurrences | TorQ | KX kdb |
| --- | ---: | ---: |
| First-parent commits | 531 | 579 |
| Tracked q file-revisions | 59,580 | 22,115 |
| Named function-revisions | 375,730 | 58,148 |
| qSQL sites | 241,529 | 121,296 |
| Amend and indexed assignment sites | 298,916 | 12,335 |
| File operand sites | 1,843 | 2,880 |
| Direct timer command or callback records | 245 | 0 |
| Eligible outer statements for clone comparison | 590,113 | 71,675 |
| Wholly withheld file-revisions | 4 | 11 |
| File-revisions analyzed through a verified prefix | 0 | 571 |

Each occurrence contributes once per source revision in this table, even when a file stays unchanged for many commits. A clone statement count describes source locations eligible for comparison. A timer command can set or query an interval in source. Neither count measures runtime activity. The withheld paths and exact per-revision evidence remain available. [TorQ summary](torq-summary.json) · [KX summary](kx-summary.json) · [Earlier history assessment](../../../docs/history-audit.md)

## What the source check found

A source search in TorQ finds `\t 500` at line 100 of `code/common/timer.q`. The script ends at the standalone backslash on line 91, so Atlas correctly excludes line 100. Earlier, it locates guarded calls requesting 200 ms and 1,000 ms at lines 86 and 90. The 200 ms operand spans UTF-8 byte columns 26 through 32 inclusive. A separate performance test contains an ordinary 1,000 ms command at line 33. In KX's CRLF file `taq/tq.q`, the top-level four-argument amend spans bytes 1–22 of line 5 and excludes the line ending. [Checked source slices](source-examples.json) · [TorQ timer source](https://github.com/DataIntellectTech/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/common/timer.q#L79-L100) · [KX amend source](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/taq/tq.q#L5)

The frozen auditor's direct timer count does not cover every timer row visible in a change review. The review also includes timer facts inside startup expressions. For example, KX `tick/chainedtick.q` queries the interval twice and conditionally installs a callback. The ordinary audit includes these statements in its evidence digest. We added an independent check of the exact original bytes for timer operands, callback bodies and enclosing guards that the review can show. [Startup timer checker](../startup_timer_spans.py) · [KX timer source](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/tick/chainedtick.q#L10-L14)

| Startup timer check | TorQ | KX kdb |
| --- | ---: | ---: |
| Distinct eligible Git q blobs examined | 902 | 159 |
| Distinct blobs with startup timer facts | 19 | 1 |
| Startup timer site occurrences across file-revisions | 5,306 | 1,053 |
| Of those, occurrences with at least one guard | 3,978 | 351 |
| Enclosing guard occurrences checked | 5,728 | 351 |

## Verify the receipts

The full histories used Atlas commit `ebbbe62e7714f2fe2b003df62d5788cb745c0d03`. The corrected RC2 packaging commit `8b5627a199e74aa9acb4ff172221be7389799d51` changed a single Python 3.9 test assertion. The application, grammar, auditor and qualification driver are byte-identical at both commits. The oldest, middle and newest public revisions were analyzed again on both systems from the corrected archive. Each reproduced its full-history row. The startup-timer pass used the corrected archive as its Atlas input. [Platform and Git object receipts](qualifications.json) · [Startup timer receipts](startup-timers.json)

To audit the reported totals or inspect a single revision offline, use the standard-library verifier and the saved rows.

```sh
python3 examples/history_audit/verify_derived.py \
  --summary examples/history_audit/derived-rc2/torq-summary.json \
  --rows examples/history_audit/derived-rc2/torq-rows.json.gz \
  --startup-summary examples/history_audit/derived-rc2/startup-timers.json \
  --startup-rows examples/history_audit/derived-rc2/torq-startup-timer-rows.json.gz
```

The same command accepts the KX summary and rows. Both sets passed the detached verifier with standard-library Python on Fedora and in a disconnected EL9 container mounted with only the verifier and saved receipts. Each row retains the revision, counts, excluded paths, ordinary audit digest and one digest per family of exact Git slices. The primary audit checks every revision in both orders with a shared on-disk parser cache and with fresh in-memory state on each traversal. The supplemental timer pass parses each distinct Git blob once per platform and binds its result to each revision and path where it occurred. These checks establish consistency for the recorded evidence. Finding every relevant source operation and measuring developer performance require separate tests. [TorQ rows](torq-rows.json.gz) · [KX rows](kx-rows.json.gz) · [TorQ startup timer rows](torq-startup-timer-rows.json.gz) · [KX startup timer rows](kx-startup-timer-rows.json.gz)
