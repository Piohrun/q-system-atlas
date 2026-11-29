---
name: atlas-review
description: Use local Q System Atlas evidence to review kdb+/q changes, trace dependencies and data flow, assess test evidence, or prepare advisory release and guide updates.
---

Open the bundle's `index.html` for the shared navigation. Start with **Change review** and follow its claims to source. Use `data/review.json` for machine-readable evidence and `data/system.json` for process declarations, capabilities, and tours. The files work offline.

If starting with a checkout, use explicit committed Git refs. For a branch change, compare with the target branch's merge base. For a release, use the actual deployed and candidate commits and attach a deployment receipt when available. Describe any uncommitted changes separately from the review.

```sh
qatlas doctor --repo "$project"
qatlas bundle --repo "$project" --merge-base "$target" --head "$head" --out "$bundle"
```

`doctor` reports a missing tool, a shallow clone or an invalid `.qatlas.json` before the review. `--merge-base` starts at the merge base of the target branch and the head. Pass `--base` for an explicit base commit.

**Explain the change.** Cite the full revision, path, line and column, or link a source location in the bundle. A JSON citation can name the file and pointer, for example `data/review.json#/changes/0`, after confirming its symbol and path. Use emitted site IDs where available. In `map_delta`, check added and removed relationships by process and the gaps on each side. Matching topology identifies the same recognized relationships. A formula, launch input or wire contract can still change. Describe static callers and readers as candidates and include scope conditions. For a narrow question use `qatlas call-path` or `qatlas lineage --direction upstream|downstream` with the reviewed ref. Cite paired endpoints and a run ID when claiming recorded IPC delivery.

**Review tests and performance.** Attach matching resQ artifacts with `--head-results DIR`, or `--head-report` and `--head-coverage`, or their base equivalents. Run `qatlas doctor --repo "$project" --results DIR` first and read `evidence.head.limitations` in the review: a dirty or user-assigned run keeps its verdicts and loses its function hits. Read the assertions and distinguish statement or branch hits from the behavior asserted. Use captured scenario results only for the inputs measured. Attach `--head-mutation` to place surviving mutants beside verified source. A report from resQ 2.4.1 or earlier also needs `--head-mutation-receipt`. A survivor is a prompt to inspect assertions and possible equivalence. In the attached report's `benchmarkAnalysis`, cite the configured baseline, classification and comparability or gate warnings. Treat `test_suggestions` as early CI feedback and retain the full suite.

**Assess release impact.** Read `release_impact.processes[]` for the status, reasons, ordered inputs and separate deployment and source-analysis gaps. Use `incomplete_evidence` even when a concrete restart or compatibility review is present. Read `--deployment-receipt` results as producer-reported instance evidence. Check reload history and confirm the applicable runbook before any operational decision. For `release_inputs.external_contracts`, attach named `--upstream-review PROJECT FILE` artifacts and cite the pinned and candidate provider hashes. A difference calls for a compatibility review.

**Maintain the guide.** Follow `guide_changes` to stale walkthrough anchors. With `--guide-evidence`, check `guide_evidence` for the reviewed layer, candidate fingerprint and evidence gaps. Propose a small change to the guide or the relevant `.qatlas.json` pointer after reading both revisions. Business meaning and ownership need a team source.

See the [resQ project guide](../../docs/resq.md), the [review evidence guide](../../docs/review-followons.md) and the [release impact guide](../../docs/release-impact.md) for commands and artifact formats.
