# Does a named q helper actually run?

On the public kdb-tick revision the source path from `.u.sub` to `.u.sel` traverses `.u.add`. The second hop includes `sel[v]y`, which immediately applies the result of supplying one argument. We checked whether a reviewer can follow the same basic pattern when the helper declares its two parameters explicitly. [Public q source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/u.q#L14-L16)

At baseline commit `a148332`, three of four genuine calls to the synthetic helper were located, and all three negative controls had no route. In particular, `combine[left] right` returned 7 and incremented the target’s entry counter exactly once. Both the CLI and an offline Firefox reader displayed **no supported source path**. The ordinary bracket and both Each Both forms were linked correctly. Firefox selected the exact `combine` token at `worker.q:7:28` for the infix iterator. A formal parameter shadowing the global name yielded no false source edge. [Registered expectations](protocol.json) · [Per-case baseline](baseline.json) · [Original CLI report](recorded/baseline-cli.json.gz) · [Browser evidence](recorded/baseline-browser.json)

A second group of predeclared cases determines when a projected result actually enters the original function. `combine[a;] b` and `combine[;][a;b]` each entered the declared dyad once. `combine[;] a` still returned a projection, and storing an unused `combine[a]` produced zero entries. Calling a unary `maker[a]` and applying its return to `b` entered the maker once and a different anonymous lambda once. A bound returned value can be a function or data. These counter readings cover only this isolated synthetic workload. Both fresh native runs produced identical records. [Follow-up conditions](followup.json) · [Native outcomes](recorded/boundary.json) · [Native source](boundaries.q)

Reconstruct the immutable synthetic repository and review the public source from a staged kdb-tick checkout. The ordinary fixture invokes only authored q programs in fresh processes. Namespace and fixture names are local to each process. Choose new scratch directories when rerunning the CLI or bundle workflow.

```sh
python3 examples/path_validation/native.py
python3 examples/path_validation/boundaries.py
unshare -Urn python3 examples/path_validation/check.py \
  --atlas /path/to/atlas/qatlas --work /tmp/atlas-dyads --tick /path/to/kdb-tick
unshare -Urn sh -c 'ip link set lo up && python3 examples/path_validation/browser.py \
  --atlas /path/to/atlas/qatlas --project /tmp/atlas-dyads/project --bundle /tmp/atlas-dyads/reader'
```


The combined scorer evaluates 13 caller/destination questions across both groups and independently rechecks the original public route. At the pinned baseline it scored 10/13. The three misses were the immediate completions `combine[left] right`, `combine[a;] b` and `combine[;][a;b]`. All six negative caller/destination controls had the expected outcome. [Combined as-run baseline](recorded/baseline-followup.json)

```sh
unshare -Urn python3 examples/path_validation/verify_candidate.py \
  --atlas /path/to/candidate/qatlas --work /tmp/atlas-dyads-candidate \
  --tick /path/to/kdb-tick --require-correct
```

At commit `c87540a`, the same scorer located all seven expected source paths and preserved all six negative controls. The three newly visible calls point to the named helper at `worker.q:5:22`, `boundaries.q:9:16` and `boundaries.q:11:16`. A third native run reproduced the original entry counts and values. In Firefox with external networking disabled, clicking the first new route selected the exact source position and Back restored the path. On the pinned public revision, Firefox still followed `.u.sub → .u.add → .u.sel` and opened `tick/u.q:14:105`. The public links describe possible source calls. Execution was measured only in the synthetic programs. [Scored CLI checks](recorded/fixed-cli.json) · [Synthetic Firefox checks](recorded/fixed-browser.json) · [Public Firefox checks and evidence digests](recorded/qualification.json)
