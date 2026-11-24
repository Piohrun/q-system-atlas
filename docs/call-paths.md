# How can one q function reach another?

Choose **Call paths** in the offline explorer, or select **Find a path from this function** on a function card. Enter the caller, the callee and their source files. When both belong to several processes, choose the process you are reviewing. **Find path** shows the shortest supported route and a link to each caller's application token. Back returns to the same route. Saved route links include the full Git revision and refuse to show different functions if opened against a regenerated report. In a single-file explorer the link opens the function's own source. In a bundle it opens the full file.

In the public kdb+tick subscription code, `.u.sub` applies `.u.add` at `tick/u.q:16:58`. Under the `99=type v:value x` branch, `.u.add` applies `.u.sel` at `tick/u.q:14:105`. Reading the opposite direction gives no supported source route. The recursive subscription branch terminates naturally in the search. [Public source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/u.q#L10-L16) · [Reproduce the result](../examples/call_paths/README.md)

```sh
./qatlas call-path .u.sub .u.sel --repo /staged/kdb-tick \
  --ref 85c08ff192b0a103b323246c7300a37919be6159 \
  --from-file tick/u.q --to-file tick/u.q --format json
```

Each hop includes both source definitions, Git blob IDs, the application kind, one-based UTF-8 byte coordinates and any supported conditional guards. The end column is exclusive. **One indexed source candidate** means one compatible function body was located at that revision and scope. **Declared source target** means an authored, complete load context selects that exact declaration for the caller. Runtime reassignment, indexing a value, dynamic evaluation and IPC may change what actually happens. The process and file scope stay fixed across the route. In projects without process declarations, the finder follows functions in the same unassigned file. [Load-context rules](load-context.md) · [Observed dispatch](dispatch.md)

The finder stops at competing definitions, known data operands, unresolved computed applications, potentially shadowing qSQL columns, and incompatible process bindings. A detected literal-false branch is excluded. Nonconstant conditions are shown on source links. Incomplete load plans do not select an implementation; the ordinary source-candidate rules still apply. A unique source candidate can still be replaced before invocation. Query a source path to inspect the exact definitions you selected. Use a trace to establish an executed call.

The default search depth is six. The CLI accepts depths from 1 to 12 and up to 2,000 visited definitions (`--depth`, `--visits`). The finder examines at most 20,000 sites per search, records up to 12 sample gaps, and lists up to eight competing definitions per displayed gap. The index accepts up to 120,000 scope/application records per revision. A name with more than 128 indexed definitions stays unresolved. Limits and the total number of encountered gaps are explicit in JSON. A truncated search cannot rule out another or shorter route. Multiple shortest routes are reported when found, counting distinct function chains and treating repeated application sites on the same directed edge as one hop. Traversal uses source site order, with kind and target as stable tie breakers.

For a revision review that starts with a changed function and asks **who may call it**, open **Potential source impact**. For a particular replay that resolved a computed call, see **Dispatch** in the bundle. [Change impact](impact.md) · [Runtime evidence](runtime.md)
