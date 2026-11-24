# Review table and IPC declarations

Two q processes can use the same name for different things. In the synthetic example, `.feed.trade` names an in-memory intraday table in the RDB and a historical dataset in the HDB. The manifest assigns each one a service and storage identity. An engineer reviewing a change can filter by the storage name to find the affected process and the matching lines of q.

Add `deployment` to the application's version-one `.qatlas.json`. The outer keys under `tables` and `ipc_aliases` are processes defined in the manifest's top-level `processes` section. Each table needs a `service`, a `storage`, or both. Use a local operational name for each identity. Atlas treats the strings as opaque labels. Each alias maps a q binding to a declared peer process. [Complete synthetic manifest](../examples/deployment/.qatlas.json)

```json
{
  "schema_version": 1,
  "processes": {"tp": ["tp.q"], "rdb": ["rdb.q"], "hdb": ["hdb.q"]},
  "deployment": {
    "tables": {
      "rdb": {".feed.trade": {"service": "intraday-risk", "storage": "memory/rdb"}},
      "hdb": {".feed.trade": {"service": "historical-risk", "storage": "store/history"}}
    },
    "ipc_aliases": {
      "tp": {".wire.dest": "rdb"},
      "hdb": {".wire.dest": "tp"}
    }
  }
}
```

## Follow a binding or review a change

```sh
./qatlas deployment --repo /repos/trading --ref HEAD --binding .feed.trade
./qatlas deployment --repo /repos/trading --ref HEAD --storage store/history --format json
./qatlas deployment --repo /repos/trading --ref HEAD --process tp --peer rdb
./qatlas deployment --repo /repos/trading --base HEAD~1 --ref HEAD --format html > deployment.html
```

In the example, a literal table definition and named insert match the RDB declaration, while a historical query matches the HDB declaration. The tickerplant function applies `neg[.wire.dest]` to a literal message tuple. Its source link points to a possible async send to the authored peer. The historical function applies its binding to an argument. q also uses this syntax for function application and indexing, so this link is labeled **application or lookup**.

Standard change review displays deployment declaration changes in its JSON, HTML, text and brief views, including commits that change only the manifest.

Each row identifies the revision and the JSON Pointer to its declaration in `.qatlas.json`. The standalone HTML report opens matching source excerpts. Add `--base` to see added, removed and changed declarations. The old and new identities both participate in filtering, so the former storage name can locate a migration. Combine `--process`, `--binding`, `--service`, `--storage` and `--peer` as exact-match filters. JSON includes the same before/after records, source coordinates and peer gaps. A nonexistent match returns an empty selection.

## What the evidence establishes

* **Table matches** cover directly assigned table literals, recognized named query inputs and targets, and named assignments of query results. An assignment may produce a non-tabular value. Each site retains its source role. Dynamic table expressions, function-local handles and unqualified symbol targets that depend on the invocation namespace cannot establish a declared binding.
* **Peer matches** require the declaring process to include the source file. For a possible negative-handle send, Atlas qualifies a static global operand in its lexical q namespace. A local or computed operand remains unresolved. The same file included in two processes can have two separate declarations. An unassigned file has no resolved peer. Inspect the unresolved-peer list for recognized async sends lacking a usable mapping. The scanner recognizes a bounded subset of sends inside indexed functions and projection-construction expressions. Top-level sends, computed protocols, reconnection and handle reuse require other evidence.
* **Deployment changes** compare authored identities. A source match and a declared target do not establish an active connection, delivery, physical storage location or a current table schema. Use a source-verified runtime replay to follow an individual message. [Runtime evidence](runtime.md)

To reproduce the sample from a source distribution, copy the synthetic directory to a temporary location and commit it there. The command reads the root-level manifest of the selected Git tree.

```sh
sample=$(mktemp -d)
cp -R examples/deployment/. "$sample/"
git -C "$sample" init -q
git -C "$sample" add .
git -C "$sample" -c user.name=Atlas -c user.email=atlas@example.invalid -c commit.gpgsign=false commit -qm 'Synthetic deployment'
./qatlas deployment --repo "$sample" --format html > deployment.html
```

The deployment view also lists literal q file operands and explicitly computed `hsym` handles for the selected process. Each site carries its source Git blob, byte coordinates, operation and phase. File paths have no implicit mapping to authored table-storage labels. The native example shows two processes opening the same relative spelling in different working directories and reading different objects. [Disk storage experiment](../examples/disk_storage/README.md)
