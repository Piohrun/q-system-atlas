# Review a timer change and an order-book recovery change

These public changes were selected outside the original TorQ and KX assessments. The eight questions, revisions and Git blob IDs were recorded before running Atlas. Both comparisons fully indexed eight q files per revision. Development used Git source only. The timer repository has one repeated definition diagnostic in a separate file. The order-book review has no parse diagnostics.

| Reviewer question | First candidate | After repair |
| --- | --- | --- |
| Did the publisher run different code, or did its timer change? | The review classified the publisher body as a comment edit. Reading two startup lines revealed the interval. The callback assignment required opening the underlying file. | **Timer configuration changes** shows 250 ms on the base and 1 ms on the head, the assignment from `publishTick`, and a possible handler body at line 9. Both settings and the callback operand link to their precise source columns. |
| Which process received its updates? | The source records a possible asynchronous `upd` send via `tpHandle` at line 26 and a `hopen` operand of 5000 at line 4. | The peer stays unresolved. The startup message's printed throughput is an application string. Neither review has a measured rate or observed recipient. |
| Where did the book recovery calculation change? | The review identified the changed function and the replay call. Reading both functions located the edit among the new comments. | **Follow this change** opens the inserted `1_` at head line 58, byte column 10. The base link opens the next surviving token at line 54. The reviewer can inspect the separate replay implementation starting at line 72. |
| Who consumes the value, and did the recovery time actually change? | The caller link opens `.sim.runScenario` at line 68. Its body uses the returned book at line 70. | The dictionary return at line 59 lists `book` as a key. From that return, the review links to the assignment at 68 and the caller’s first-index lookup at 70, byte column 48. These public inputs contain no verdict, state capture or timing experiment. |

“Indexed” in the grader means the bundle exposes the requested source relationship or classification. “Source-assisted” means the engineer must interpret the cited q. “Source-assisted-exact” supplies an exact changed token and still requires knowledge of q to interpret it. “Unobserved” means an empirical answer was withheld. Keeping these categories separate makes the baseline reproducible. These were engineering checks conducted by the project authors. [Frozen questions](questions.json) · [First results](first-rc1.json) · [Token and timer regression](regression-1bb1e6f.json) · [Return-key regression](regression-460d7cd.json) · [Public tickerplant change](https://github.com/BonucciAndrea/kdb-hft-tickerplant/commit/57d50c983ac625d6e8fbc6251f63cbefb2ae539d) · [Public order-book refactor](https://github.com/submartingle/orderbook-sim-q/commit/fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41)

## Check timer source against native q

The native harness runs 26 synthetic command and expression controls and a callback that receives two actual timer deliveries. A plain script command `\t 250` sets the interval, `\t 0` disables it, and `\t 250i` and `\t 250 / note` leave the previous setting in place. q copies the function value into `.z.ts` at assignment. Rebinding the original name in the synthetic process left the previously installed callback active. Each delivery received a timestamp. The q executable is optional and is supplied by the operator. [Native observations](native-timer.json) · [KX system commands](https://code.kx.com/q/basics/syscmds/#t-timer) · [KX timer callback](https://code.kx.com/q/ref/dotz/#zts-timer)

In public TorQ, the proposed 200 ms setting in `code/common/timer.q` at line 86 requires both the outer enable flag and the inner test of the current timer. Atlas carries both guards. A setter inside a named function is a possible effect when the body runs. Computed commands, timer settings supplied by the launcher and cross-process scheduling remain outside this source comparison. [TorQ timer initialization](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/common/timer.q#L86)

```sh
python examples/public_changes_05/native_timer.py --q /path/to/licensed/q
./qatlas bundle --repo "$TIMER" --base d34eb648 --head 57d50c98 --out "$WORK/timer"
./qatlas bundle --repo "$ORDERBOOK" --base 11a99eb4 --head fb5b268c --out "$WORK/recovery"
python examples/public_changes_05/check.py --timer-repo "$TIMER" --timer-bundle "$WORK/timer" \
  --orderbook-repo "$ORDERBOOK" --orderbook-bundle "$WORK/recovery"
```

The grader reads the two local bundles and verifies the original committed source blobs in local Git checkouts. It prints counts and identities without copying either project's source into Atlas.
