# Investigate an unresolved dependency

```sh
./qatlas gaps --repo ./application --ref HEAD --kind unresolved-peer
./qatlas gaps --repo ./application --base HEAD~ --ref HEAD --process RDB --format json
```

Each result includes the q expression or target, the source line around its anchor, Git blob, UTF-8 byte position, function, and any declared process or capability. The JSON records the full revision, manifest blob and analysis rules fingerprint. For a computed peer, the report identifies the evidence needed to establish delivery. For an application through a parameter, it asks for the bound value's type; q can apply a function or index a table with the same syntax. The ordinary change review and explorer include this guidance alongside their source links.

A nested-function gap marks a literal lambda whose application the source does not show. The calls and writes in its body are listed on the enclosing function with that qualifier, so a reader can follow them while the gap states what remains open. A namespace selected with `system "d .name"` at the top level of a script is read like `\d .name`. q binds later definitions in that namespace, and a lambda written in the same statement as the switch still resolves its own unqualified names in the namespace the statement started in. A computed namespace, such as `system "d ",string ns`, withholds the file's definitions.

A comparison groups sites by path, owner, phase, rule and target. It shows changes in how often that group appeared. Moving a statement to a different line within the same file has no effect on that count. Each side retains its own occurrence IDs and source locations. A disappearing site may reflect a rewrite, a deletion, a new source binding or parser recovery. The report lists withheld files, so they cannot silently become evidence that an unknown was resolved. These counts cover the constructs the analyzer recognized.

## Startup and deferred views

Run `qatlas gaps --phase startup` or `qatlas gaps --phase view-evaluation` to filter the inventory. Open a script in the explorer to inspect the calls, assignments and unresolved expressions in its initializers. Each entry has a source anchor. The evidence store retains the `startup` phase. A named binding receiving the result of `table upsert rows` is distinct from an operation that supplies a literal table-name symbol. A supplied value can be a table or a symbol. The analyzer leaves the possibly mutated table unresolved in that case.

For `if`, `while`, `do` and complete q conditionals, the output includes the predicate and branch. It records an inactive source arm when a literal boolean contradicts its required branch or a literal loop count is zero. An error trap identifies the handler boundary. It requires runtime evidence to establish that the handler ran. A function stored in a list or passed into a trap contributes no eager writes from its body. For `getenv`, a literal symbol gives the key name. For `hopen`, the resource may be a file, pipe or IPC endpoint. Both operations are inspected without consulting the local environment or opening the resource.

A bare name followed immediately by `::` at the start of its q script line defines a view in the root namespace. Its semicolon-separated expressions share the view and run on demand. A trailing semicolon makes the result generic null. The explorer and store distinguish those source sites from eager startup. The lineage report identifies a selected field returned by a view and a query whose result the view discards. The schema command labels a directly returned table literal as a deferred view result. Lambda bodies and expressions outside the supported forms can require additional execution evidence. [KX view semantics](https://code.kx.com/q/learn/views/) · [Native startup fixture](../tests/fixtures/startup_sites.q) · [Tests](../tests/test_startup_facts.py)

To find which function or dictionary a q application used in a recorded run, compare a dispatch span with its source gap. [Dynamic application replay](dispatch.md)
