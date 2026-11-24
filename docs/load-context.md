# Which function does this process load?

A q script can inherit the current namespace when another script loads it. A later declaration can replace an earlier one before the process handles its first query. In the synthetic example, two processes load the same `common.q` under different namespaces. A change to Night's loader switches its quote for 10 from 110 to 11. The function implementing the quote and both candidate price formulas are byte-identical across revisions. The Day process returns 11 in both runs.

```sh
python3 examples/load_context/check.py --keep-repo /tmp/atlas-launch
./qatlas load-context --repo /tmp/atlas-launch --ref HEAD~ --process Night
./qatlas review --repo /tmp/atlas-launch --base HEAD~ --head HEAD --html /tmp/load-review.html
```

The first command creates the reproducible Git history, checks Atlas's selected source against the expected path, and runs the two cases in native q at each revision. The other commands read committed source offline. The explorer shows **Declared process startup** inside the relevant process, with links to the selected source when opened in a bundle.

Add an optional `load_contexts` entry to the revision's `.qatlas.json`. Each key must match a declared process. Paths and preloads are Git-tree-relative. Literal nested `\l` commands resolve against the declared working directory.

```json
{
  "schema_version": 1,
  "processes": {"Night": ["night.q", "rules/*.q"]},
  "load_contexts": {"Night": {"preloads": [], "entrypoint": "night.q", "cwd": "rules", "namespace": "."}}
}
```

Supply preloads in execution order, followed by the entrypoint. Each outer file starts in the declared namespace. An inner literal load inherits its caller's current namespace. Changing namespace inside a child file leaves the parent's subsequent statements in the parent's namespace. The model follows the order of top-level statements, including declarations before and after a nested load. It handles direct lambda and passive literal assignments, including empty tables with recognized flat typed column initializers and records every recognized redefinition. Each candidate has a Git blob, path, line and UTF-8 byte column. Evidence applies after successful completion under that declared launch configuration. The ordinary file inventory continues to show each file's standalone syntax. The context view adds the qualified bindings that arise along the launch path.

The first unmodeled top-level expression stops the traversal. Computed loads, control flow, missing files, cycles, unmodeled assignments and unsupported commands leave all final targets unresolved. Earlier declaration sites remain available to inspect. At most 256 script loads and 20,000 statements are processed per context. Applications inside selected bodies are source candidates. A bare qSQL operator can resolve to a table column. For example, with a column `calc:11 22`, input `v:0 1` and a namespace function `.desk.calc:{x+100}`, native q 4.1 returned `11 22` for `exec calc[v] from t` and `100 101` for `exec .desk.calc[v] from t`. The first site retains the namespace function as one possible binding. Its actual operator depends on the input table. Later runtime reassignment, startup failures, deployment search paths and asynchronous callbacks require runtime evidence.
