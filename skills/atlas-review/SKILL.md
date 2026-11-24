---
name: atlas-review
description: Review changes to a kdb+/q system with a local Q System Atlas bundle. Use when explaining a q diff, tracing possible callers or data consumers, or checking what a resQ test measured.
---

Open the existing bundle first. Read the takeaway in `review.html` and inspect its linked source. The same evidence is in `data/review.json`. `data/system.json` contains process declarations, catalogue ownership and resolved tour steps. The static bundle can be read offline without installing an agent or starting a service.

If the task begins with a checkout, substitute the actual repository, Git refs and output directory. Atlas analyzes committed blobs. For a branch review, select the merge base with the target branch. For work in progress, identify the commit the report describes when discussing uncommitted edits.

```sh
base=$(git -C "$project" merge-base "$target" "$head")
qatlas bundle --repo "$project" --base "$base" --head "$head" --out "$bundle"
```

Before changing a function, follow the possible callers, writes and downstream readers in the review. For a particular field use `qatlas lineage trade.px --direction downstream --ref "$head" --repo "$project"`. For two known function names use `qatlas call-path "$caller" "$callee" --ref "$head" --repo "$project"`. Use the process filter when the same names occur in different services. Report unknown handles, computed dispatch and withheld files where they affect the answer.

When reviewing the result, answer three questions in the PR narrative:

- **What changed?** Read the base and head source. Cite the full revision, path, line and column, or link the bundle's source location. For a machine-readable citation give the JSON file and pointer, e.g. `data/review.json#/changes/0` after checking that row's path and name. Use an emitted site ID when the record provides one.
- **Who might notice?** Link the actual call, column read or IPC declaration. Describe a static reader as a candidate. To say a message was delivered, cite the capture's run ID, both process instances and the paired events. A missing recording leaves execution unknown.
- **What did the tests establish?** Attach the matching resQ report and coverage to the bundle with `--head-report` and `--head-coverage` (and the equivalent base flags when available). Inspect the case source, verdict and assertion count. A statement hit records execution. Use captured scenario values to describe an observed output or change of state, giving its scenario and measurement name. Keep the claim within those inputs.

Check `guide_changes` in the same review for capabilities and walkthroughs touched by the diff. For a stale step, inspect its manifest pointer, previous anchor and current source before proposing a small edit to the project's `.qatlas.json`. Preserve a declaration that still describes what the code does. Ownership and business meaning require a source supplied by the team.
