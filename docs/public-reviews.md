# Can Atlas explain a real upstream change?

On seven pinned changes from kdb-tick and TorQ, Atlas matched **34 of 34 checked source claims**, up from **25 of 34** with the archived 0.2.0 CLI at commit `4af7a9a`. Five changes informed the implementation. The last two were selected from other upstream commits after the fixes, before evaluating those commits with Atlas.

A reviewer can reproduce each claim by opening the referenced q file at the indicated commit. The executable checker uses Atlas's regular `review --format json` entry point, consumes no runtime or test evidence, and checks file, symbol and source line where relevant. It does not execute the upstream code.

## What the reviewer can find

| Actual change | What we checked | 0.2.0 | Current |
| --- | --- | ---: | ---: |
| kdb-tick subscription schema | A changed `.u.add` applies grouped to the returned value's `sym` field. The result contains no added named-table write. The caller `.u.sub` still points to the correct source line after an added comment. [Subscriber functions](https://github.com/KxSystems/kdb-tick/blob/afc67eda6dfbb2ca89322f702db23ee68c2c7be3/tick/u.q#L14) | 4/5 | 5/5 |
| TorQ filtered partition count | At line 51 the old query counts the whole tracking table; the new query counts local `t`. The upstream read and filter remain at line 47. The two query sites can be inspected separately. [Base count](https://github.com/DataIntellectTech/TorQ/blob/89bf00dd202e0400ddc65647519adb8a6aeaa4ad/code/common/merge.q#L51) · [Head query](https://github.com/DataIntellectTech/TorQ/blob/13d8819b40afb120736b1866841539af83b0f23d/code/common/merge.q#L47) | 5/5 | 5/5 |
| TorQ chained tickerplant | New subscription entry points lead to `.ctp.sub`. At line 168 that function still applies `.u.sub` using each-left. Atlas originally lost this edge when the direct call changed form. [New entry point](https://github.com/DataIntellectTech/TorQ/blob/96359e65f50a062d097801025e8d3bea83f035a3/code/processes/chainedtp.q#L10) · [Iterator call site](https://github.com/DataIntellectTech/TorQ/blob/96359e65f50a062d097801025e8d3bea83f035a3/code/processes/chainedtp.q#L168) | 4/5 | 5/5 |
| TorQ replay row threshold | Both the projected update function and startup's inline iterator reach the new checker. Startup reads the table-name column of the subscriptions table. The checker dynamically looks up its data. The q control word `if` produces no dependency on a fictitious `.wdb.if`. [Projection and checker](https://github.com/DataIntellectTech/TorQ/blob/7e9f4bcda2986709e6fc68c768d01931d462e602/code/processes/wdb.q#L551) · [Startup](https://github.com/DataIntellectTech/TorQ/blob/7e9f4bcda2986709e6fc68c768d01931d462e602/code/wdb/origstartup.q#L21) | 4/8 | 8/8 |
| TorQ default hook | The previous lambda was replaced with a runtime lookup and fallback. Atlas originally announced a removed function. The review now marks the callable value uncertain and gives the line of the head assignment. [Guarded assignment](https://github.com/DataIntellectTech/TorQ/blob/7e77714a62fb49dc42b11500a96bcfa535ce9a19/code/common/dbwriteutils.q#L82) | 0/2 | 2/2 |
| TorQ sort after replay, held out | The sort call moved from `.replay.finishreplay` to `.replay.initandrun`. The latter resets the shared path list and applies `.replay.replaylog` to each log; the sorter itself has no source edit. [Old invocation](https://github.com/DataIntellectTech/TorQ/blob/d844917fa9f13ba7963b0646cd7e16cdf15bbe1f/code/processes/tickerlogreplay.q#L173) · [New invocation](https://github.com/DataIntellectTech/TorQ/blob/1ee63fab0cdaf0cc983cc82dc43ed8f9d3d7fc65/code/processes/tickerlogreplay.q#L414) | 5/6 | 6/6 |
| TorQ discovery wait, held out | A new configuration condition guards the gateway's startup wait. The report points to the top-level statement, includes its source and avoids attributing that edit to a named function. [Gateway startup](https://github.com/DataIntellectTech/TorQ/blob/c52c9673d1a2e0777af9b6d1c8c01e9c3c9fbb9a/code/processes/gateway.q#L535) | 3/3 | 3/3 |

## Reproduce the score offline

Provide two full local Git repositories containing the specified commits and .q blobs. Bare repositories also work. A shallow clone at a current tip generally lacks the historical sources. The checker uses a temporary cache and leaves the input repositories' worktrees alone.

```sh
python3 examples/public_reviews/check.py --tick /staged/kdb-tick --torq /staged/TorQ
python3 examples/public_reviews/check.py --tick /staged/kdb-tick --torq /staged/TorQ --json > results.json
```

Each JSON answer carries the reviewer claim, outcome and a source permalink. The report also records the analyzer fingerprint. A mismatch exits with status 1. A missing input or a failed Atlas invocation exits with status 2. To reproduce the comparison against another Atlas checkout, add `--atlas /path/to/older/qatlas`. Both CLI versions were exercised with networking disabled. [Executable expectations](../examples/public_reviews/check.py)

To inspect a complete review of one case:

```sh
./qatlas review --repo /staged/TorQ \
  --base 18e4f073f7ec35bd0a1ac51aab06b5f516438baa \
  --head 7e9f4bcda2986709e6fc68c768d01931d462e602 \
  --html replay-threshold.html
```

A separate, original four-assertion native-q fixture checked that a grouped attribute could be applied to the returned empty schema while preserving input rows and their original attribute. Running the public-revision checker requires no q license. [Optional native oracle](../tests/fixtures/attributes.q)

## Limits of this result

The 34 questions were selected by inspecting actual commits. The sample has seven changes across two projects, and each question receives equal weight. Several questions concern the same feature or source line. Five cases were used during development. The nine questions for the other two changes improved from eight matches to nine.

The result measures specific source claims. For example, it establishes that the chained tickerplant has a candidate subscription call, while its actual recipient and message delivery need runtime evidence. The filtered count still requires inspecting the earlier assignment to understand why its input is smaller. The schema change says nothing about query speed on a particular workload. Other higher-order constructs, load-time namespace state and arbitrary evaluated code can still leave gaps. These checks measure neither general extraction precision nor the time an engineer saves on a review.
