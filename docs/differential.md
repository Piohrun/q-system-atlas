# Compare captured behavior across inputs

The synthetic mark function takes 10 on both revisions and returns 10 on both. With −10, the original stores and returns −10. The revision stores and returns 10. A separate size function returns the numeric value 42 in both runs, but its q type changes from long (−7) to int (−6). The report shows all three cases. One matched on every captured measure, and two differed.

```sh
python3 examples/differential/check.py --out /tmp/atlas-differential
```

Open `review.html` in the new directory. The runner creates two immutable source revisions, calls native q on each and records typed return and state measurements. It verifies the input-matched counts and the three individual changed measurements. The archived observations under `examples/differential/recorded` can be read without q. The fixture covers these inputs only.

In a v1 state file the optional top-level `revision` is a full Git ID. Atlas checks it against the selected revision. Every observation must still match the source file SHA-256 at its function's path. The optional per-observation `input_sha256` lets a producer identify the input, initial conditions and scenario driver. This example hashes a versioned prefix, the exact common driver bytes, the function and the typed q IPC encoding of the input. Every part is separated by a NUL byte. The scenario name, function and path identify the comparable records. A matching digest on each side establishes that the producer claimed the same input conditions. State receipts identify the original evidence artifacts. Atlas does not rerun a producer-supplied workload to authenticate its claims.

Both revisions may omit input digests when using older state files. The review explicitly counts cases paired by name alone. If only one side supplies a digest, or both supply different digests, Atlas displays the separate readings and excludes them from comparisons. Missing cases and cases with unequal sets of measurements are counted. Equal JSON numbers can hide q type changes, so capture `type value` alongside any value whose type matters to the review.
