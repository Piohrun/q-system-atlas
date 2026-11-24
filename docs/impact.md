# Triage the impact of a q change

Open **Potential source impact** in a revision review. A change to `.desk.mark` can reach a function that never mentions it. Expand the changed binding to follow a possible chain such as `.desk.close` calling `.desk.refresh`, which calls `.desk.mark`. Each hop gives the caller, the target and the source location.

The same section lists new and removed named write sites. If the new code writes `trade.px`, Atlas identifies a reader that projects price, a query that filters rows by price, or a grouping that uses price as a key. A wildcard query can appear with **fields-unresolved** when the source leaves its field layout open. The base side describes removed writes and their former consumers. The head side describes introduced writes and their possible consumers. A global binding assignment can appear when a query uses that binding as a dataset. Its stored type still depends on execution.

Unqualified table-name symbols resolve in the invocation namespace. A write through the symbol named `trade` could target the root table or a table in the active namespace. Direct leads include matching qualified readers in the same process and identify the condition under which they share a dataset. The native oracle exercises the same function under root and `.desk` namespaces. Fully qualified name symbols identify their namespace in source.

## What is covered

- The walker follows named application and call candidates in reverse from the changed function. It keeps one shortest source path per caller and declared process. Recursion, duplicate sites and diamonds terminate naturally. A source application can index a value at runtime. Dynamic dispatch, function projections and IPC need other evidence.
- Each path keeps a single process label for all hops. In an unlabeled project, only callers and consumers in the same file can connect. A shared handler with two process labels cannot connect two otherwise separate processes.
- A field write matches value inputs, filters, groups and join keys. A table replacement or row mutation can affect readers of any field in that table. Recognized named writes in top-level qSQL enter the comparison. Repeated or unavailable definitions carry an explicit limitation.
- Write comparisons count source sites by dataset, field, operation, role and process context. Editing a formula while retaining the same write site can change behavior. The formula diff, scenario evidence and tests remain relevant for that case.
- Defaults cover four call hops and up to 40 items in each result list per group. The traversal visits at most 2,000 callers and scopes per changed group. A review analyzes up to 400 changed bindings or top-level files and emits up to 120 groups. A reached bound is recorded. Source observations, profiler timings and test outcomes appear separately in the review.

`review.json` exposes the same material in `impact.groups`. Each indirect caller carries its full `chain`. A consumer includes the original `write`, its own path and expression location, the source role, process scope, reader dataset spelling, and an `invocation_namespace` flag for conditional matches. These are sites to inspect when choosing tests for a change.
