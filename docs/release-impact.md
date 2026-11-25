# Review dependency changes and release impact

Build the ordinary Atlas review for the deployed Git revision and the candidate. Open **Map changes** to inspect structural changes and **Release impact** to review each process. Both sections are in `review.html`. Their machine-readable counterparts are `map_delta` and `release_impact` in `data/review.json`. The standalone `qatlas review --format json` exposes the same models.

```sh
./qatlas bundle --repo /path/to/project --base DEPLOYED_COMMIT --head CANDIDATE_COMMIT --out review
```

**What changed in the map?** Atlas compares source relationships within each declared process, including scripts reached by its declared startup. Source outside those scopes appears by file. The map covers recognized calls, qSQL reads and writes, field dependencies, literal loads, capability membership, and declared peer and wire-contract relationships. Each difference retains evidence for the revision where it was found. Relationship identity is independent of line numbers. Moving an expression within a file can update its source link while leaving the map intact. A formula change can also leave the map intact. A named write or a change of peer can change it. The map fingerprint identifies the recognized relationships in that scope under the reported algorithm. Gaps on either side and truncated inventories stay visible, including when the two recognized maps match.

**What does that mean for a release?** For each process, Atlas compares its selected q files, ordered startup loads, q syntax, declared deployment inputs and candidate interfaces. The same file can affect multiple processes. An unchanged consumer can require a compatibility review if its producer changes a declared contract. A contract difference is a prompt to verify compatibility with the affected peer. The evidence includes the process's reasons, changed files, four fingerprints and gaps on both sides. Missing hashed inputs or unresolved startup leave the deployment comparison incomplete. Atlas lists unresolved calls and lineage as separate analysis gaps. A concrete restart or compatibility finding stays visible with an incomplete-evidence warning. Determining the current values of q bindings, callbacks or projections requires evidence from the running instance.

## Describe inputs that matter to a process

`processes` declares ownership and `load_contexts` describes the launch sequence. The optional `release_inputs` section supplements those declarations. Here Feed publishes a trade message consumed by Risk.

```json
{
  "schema_version": 1,
  "processes": {"Feed": ["feed/*.q"], "Risk": ["risk/*.q"]},
  "load_contexts": {
    "Feed": {"entrypoint": "feed/start.q", "preloads": [], "cwd": ".", "namespace": "."},
    "Risk": {"entrypoint": "risk/start.q"}
  },
  "release_inputs": {
    "Feed": {
      "complete": true,
      "runtime_id": "approved-q-build-42",
      "launch_flags": ["-s", "4"],
      "files": ["config/feed.json", "native/*.so", "scripts/start-feed.sh"],
      "contracts": {
        "trade.upd": {"path": "schemas/trade.json", "consumers": ["Risk"]}
      }
    },
    "Risk": {"complete": true, "runtime_id": "approved-q-build-42"}
  }
}
```

- Populate `runtime_id` with the deployment pipeline's pinned runtime or image identity. Keep `launch_flags` in argument order. Use public configuration identifiers where a launcher consumes secrets. Undeclared environment and externally mounted files remain outside Atlas's view.
- `files` contains case-sensitive Git-tree-relative patterns. Matching follows the same shell-style rules as process ownership. `*` can match across directories. Atlas hashes regular file bytes and tracks Git mode. It ignores uncommitted checkout edits. A missing match, absent blob, symlink, submodule or Git LFS pointer leaves an explicit gap.
- A contract path names one exact committed file. Atlas hashes its bytes without interpreting a protocol. Changing its consumers changes the structural map. Changing the file contents alerts the producer and its declared consumers. Table declarations and IPC aliases contribute separate source evidence.
- `complete: true` is the author's statement that the release declaration covers the inputs needed for this process. It requires a runtime identifier. Atlas independently checks the declared startup and reports dependency gaps. With partial declarations you still get known changes and unresolved questions.
- For a **targeted reload review**, check whether live projections, callback dictionaries or other services hold an earlier function value. Loading a whole script can run initialization again. For a **restart review**, consult the process's state, recovery and subscription runbook. Atlas reads Git and local evidence. Neither view connects to an application process.

## Compare with reported deployed instances

An operator or deployment pipeline can retain the release fingerprint from a reviewed build and the full build revision with its instance record. Supply a local receipt to `bundle` or `review` using `--deployment-receipt FILE`. The following template uses placeholders for the full lowercase Git revision and SHA-256.

```json
{
  "schema_version": 1,
  "kind": "atlas-deployment-receipt",
  "captured_at": "2026-01-15T09:00:00Z",
  "instances": [{
    "process": "Feed",
    "instance": "feed-01",
    "build_revision": "FULL_GIT_REVISION",
    "release_sha256": "REPORTED_BUILD_FINGERPRINT",
    "reload_history_complete": true,
    "reloads": []
  }]
}
```

Use the relevant process's `head.release_sha256` from the build being deployed. Record subsequent reloads in chronological order as objects with `path` and `sha256` (the file byte digest). An empty list with `reload_history_complete: false` leaves current state unknown. Recorded reloads also require instance review because reloading the same bytes can leave a captured q value in memory. A receipt is a producer claim at a timestamp. Atlas checks its structure, preserves its byte digest and compares its launch fingerprint against complete modeled inventories. A match applies only to those inputs and that reported instance. An incomplete history, conflicting build or unmatched instance digest raises an advisory review finding.

## Open a worked comparison

```sh
python3 examples/release_impact/demo.py --out ./release-review
```

Open `release-review/review.html`. **Book** introduces a named write. **Pricing** changes a multiplier while its dependency map stays the same. **Feed** changes a launch argument, a config file and its published trade contract. **Risk** has identical local inputs but is a declared consumer of that contract. **Mirror** depends on a computed load in both revisions. **Audit** keeps the same known inputs. The instance receipts in this example are synthetic. Two Pricing replicas illustrate why one process role can have different instance histories. [Reproducible example](../examples/release_impact/demo.py) · [Startup modeling](load-context.md)
