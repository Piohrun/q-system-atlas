# Synthetic repricing evidence

These observations came from public resQ 2.3.0, commit `a3a84159bff04d218b53fcec11b932de42072728`, on a licensed q 4.1 installation dated 2026-05-01. Each side ran once in a clean, detached checkout of its demo commit. The report metadata recorded the full commit and a clean working tree. [Published resQ report contract](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/REPORTING.md) · [Coverage and attribution](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/COVERAGE.md)

| Capture | Source commit | Returned rows | Stored prices |
| --- | --- | ---: | --- |
| base | `7c1a611ab8ce1aafbe2e8cce42368963c87760f7` | 2 | 10, 20 |
| head | `efb3626ca60273713440e461d40e506d1ca05975` | 2 | 20, 40 |

Run this command inside each demo checkout using the pinned public resQ executable and a licensed q.

```sh
/path/to/resq/bin/resq cover tests --source src -cov-statements -cov-contexts -json -outDir artifacts
```

The original `artifacts/test-results.json` and `artifacts/coverage.json` share their run ID. Atlas reads reports directly from the runner. These example report files retain the fields used by the demo and omit environment details, timestamps and framework internals. The full-profile flag describes the upstream run. Each pair uses a short replacement run ID to preserve the join. The context IDs, metrics, diagnostic messages and Git commit match the original captures.

The row-count assertion passed on both sides. Each test context recorded a hit for `.desk.reprice` in `src/pricing.q`. The suite also reported partial statement instrumentation on both sides because another source module was unloaded. Only the head reported that the suite modified globals.

The synthetic test fixture separately captured the returned count and stored `trade.px` values immediately after the call. The packaged `state.json` files label those values and bind each observation to the SHA-256 of `src/pricing.q` in the corresponding checkout. resQ coverage supplies the execution link. The fixture supplies the post-call values.
