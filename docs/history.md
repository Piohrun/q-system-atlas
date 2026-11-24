# Follow a function or field across Git history

When did the RDB start mutating its stored price? A branch diff shows the endpoints. History examines the first-parent steps between them and lists the commits that changed the selected source evidence. Choose a function, a named table or a field.

```sh
./qatlas history .desk.reprice --repo ./example-project --base HEAD~1 --head HEAD
./qatlas history trade.px --kind field --repo ./example-project --base HEAD~1 --html price-history.html
./qatlas history trade --kind table --repo ./example-project --base HEAD~1 --format json
```

Use `--path src/pricing.q` for evidence in one exact repository-relative source file. Use `--cache ./atlas-cache.sqlite` to share parsed blobs with subsequent history and review commands. The resolver still considers the entire committed project when looking up functions in a selected file.

## Read an entry

Each entry identifies the parent and child commit. Select a source site in the HTML to inspect its path, line, byte column, blob ID and source excerpt. A paired site also shows both sides at the first differing source character, including edits below the leading excerpt. The start of an edit can be a comment or a formatting change preceding a change in executable code. Where the full bundle includes that exact revision, a link from the excerpt opens the complete source file. JSON carries full commit IDs, baseline and head observations, all commits examined and the source changes in chronological order.

**Function.** Atlas compares concrete syntax, layout, declared process and capability labels, and the source definitions eligible for named applications in the body or projection inputs. Adding an implementation in another file can change the resolution reported for an unchanged body. A unique same-name definition moving between paths with identical syntax appears as a possible move. A runtime guard or a repeated binding makes attribution uncertain. Dynamic runtime installation and renames to a different function name need human interpretation.

**Table.** Atlas follows direct top-level table literals and recognized query sources and named destinations. It records an operation such as an update with its effect and process context. A q variable can hold a table or a symbol at execution.

**Field.** Atlas tracks named literal column declarations, including key or value position and initializer syntax. It also tracks explicit field reads and outputs of recognized queries. Changing an adjacent formula leaves an unrelated field quiet. Changing row selection can affect a field even if its formula is identical. A computed schema, a wildcard query and a positional insert can leave field ownership unresolved. An unqualified table-name symbol records a dependence on the invocation namespace.

## Select the range

`--base` and `--head` must already resolve locally. The baseline is included as an observation. Events begin with its first-parent child. At a merge, the comparison is against the first parent and represents what was integrated at the merge. To see the work on another branch, select that branch's own head and baseline.

The default limit is 25 comparisons. Set `--max-commits` to a value from 1 to 100. A baseline outside the available first-parent window produces an error. Missing Git objects or a shallow boundary can require staging more repository history. Using a root commit as the baseline starts with its existing definitions. Identical endpoints yield a baseline and zero comparisons. Each target supports up to 1,000 source sites per revision. Use an exact path to narrow a larger result. Analysis reads immutable Git objects, shares a parser across the range, and retains parsed blobs from the preceding revision.

A missing site means Atlas found no matching supported source in that scope. Coverage lists withheld files and functions omitted because the same file defines them repeatedly. Check unresolved calls, runtime traces and the actual deployment before claiming that a table value or an installed function changed at runtime. [Source impact](impact.md) · [Profiling and runtime evidence](runtime.md)

## Checked public histories

The four-commit sequence ending at kdb+tick `afc67ed` contains two documentation changes followed by an edit to `.u.add`. The history command emitted one event, at `tick/u.q:14`, where the returned subscriber schema explicitly applies the grouped attribute. [Revised subscriber source](https://github.com/KxSystems/kdb-tick/blob/afc67eda6dfbb2ca89322f702db23ee68c2c7be3/tick/u.q#L14)

On TorQ, the ten-commit first-parent sequence from `a4aff2e` to `7e9f4bc` contains two changes to `.wdb.startup` in `code/wdb/origstartup.q`. The first passes `currentpartition` to `initmissingtables` on line 18. The second adds a replay-threshold branch. A separate history for the field `.sub.SUBSCRIPTIONS.table` in the same file emitted only this latter commit and located the new read at line 21. The other seven transitions retained the startup evidence. The nine-comparison function-history command with an empty SQLite cache took 4.01 seconds and peaked at 79.6 MiB resident memory in one network-isolated run on the release host. Timing depends on the host and inputs. [Partition argument](https://github.com/DataIntellectTech/TorQ/blob/b882e1040af67df5ca131e71775d175ba91e6bb5/code/wdb/origstartup.q#L18) · [Replay threshold and field read](https://github.com/DataIntellectTech/TorQ/blob/7e9f4bcda2986709e6fc68c768d01931d462e602/code/wdb/origstartup.q#L19-L23)

Reproduce seven checks against local clones containing the complete commit and blob ranges. The checker uses the ordinary CLI and a temporary local parse cache. No upstream q program runs.

```sh
python3 examples/history/check_public.py --tick /staged/kdb-tick --torq /staged/TorQ
./qatlas history .wdb.startup --path code/wdb/origstartup.q --repo /staged/TorQ \
  --base a4aff2e1a0ebb1b4e2aa0cc6f45e30087eeb06e7 --head 7e9f4bcda2986709e6fc68c768d01931d462e602
```

## Follow a business capability

An engineer who knows the name of a business process can follow the matching q definitions and the catalog entry across a range of commits.

```sh
./qatlas history 'Intraday repricing' --kind capability --repo ./project --base LAST_RELEASE --head HEAD
./qatlas bundle --repo ./project --base LAST_RELEASE --head HEAD \
  --history 'Intraday repricing' --history-kind capability --out ./closing-review
```

Use the exact catalog name. Each revision supplies its own patterns, owner, aliases and declared test IDs. Membership can change when a pattern expands to include an existing function. The history distinguishes that event from an edit to the function. A capability may have an owner and zero matching q definitions. The `--path` option limits implementation sites and preserves the capability’s declaration across the project.

Open **Capabilities**, select the capability, then choose **Follow this capability through Git history**. An intermediate commit retains its original q excerpt and blob. The change card highlights the first differing character even when both range endpoints lack the intervening edit. A labelled boundary marks a line break or the end of a source site. For either bundled revision the first differing source byte links to the local source browser. An unchanged capability and a reverted code edit can have different histories even if their two endpoints look identical. [Synthetic and public-source checks](../examples/capability_history/README.md)
