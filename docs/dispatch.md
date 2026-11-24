# What did this q application do in this replay?

A q expression such as `operand[x]` can call a function or index a dictionary. In the example below the same source line did both. Open **Dynamic applications by source site** in a replay bundle and follow an event to see the caller, q operand type, declared implementation, source positions and original probe.

| Replay | Process event | Recorded evidence |
|---|---|---|
| Mixed inputs | worker-1 #1 | Lambda at `.dyn.add` returned 12 |
| Mixed inputs | worker-1 #3 | Lambda at `.dyn.scale` returned 20 |
| Mixed inputs | worker-1 #5 | A dictionary lookup returned 40 |
| Mixed inputs | worker-1 #7 | The harness reported an error exit. Atlas withheld the function association. |
| Mixed inputs | worker-1 #9 | A two-argument lambda supplied with one argument returned a projection. Its body-entry counter stayed at zero. |
| Dictionary input only | worker-1 #1 | A dictionary lookup returned 40 |

All six entries have the topic `apply`. The implementation association comes from a separate harness declaration. Both runs cite UTF-8 byte column 36 at `src/app.q` line 1. Each has its own capture digest, workload, run ID and event sequence. [Application](../examples/dispatch/app.q) · [Mixed input capture](../examples/dispatch/recorded/trace.json) · [Dictionary-only capture](../examples/dispatch/recorded/index-only/trace.json)

## Try the recorded runs offline

These commands create a new synthetic Git repository and bundle in the paths shown. They use the retained captures and Atlas's usual Git and parser prerequisites.

```sh
python examples/dispatch/replay.py --repo /tmp/atlas-dispatch-app
./qatlas gaps --repo /tmp/atlas-dispatch-app --ref HEAD \
  --replay examples/dispatch/recorded/trace.json \
  --replay examples/dispatch/recorded/index-only/trace.json
./qatlas bundle --repo /tmp/atlas-dispatch-app --base HEAD~1 --head HEAD \
  --head-trace examples/dispatch/recorded/trace.json \
  --replay examples/dispatch/recorded/index-only/trace.json \
  --out /tmp/atlas-dispatch-review
```

Open `/tmp/atlas-dispatch-review/dispatch.html`. Its row for each invocation opens the corresponding event within that run. Caller and implementation links open the pinned source. The same findings appear in `data/dispatch.json` and the individual replay JSON files.

Use `gaps --format json` for scripting. `head.sites` contains the source findings. Each entry under `head.replays[].observations` carries its run, artifact receipt, process instance, sequence, outcome and status. An exact association includes the gap ID and source span. A function association also includes the implementation file, name, span and body SHA-256. `sites_without_marker` enumerates eligible gaps without a declared marker in the selected scope of that run. Pass `--site-id ID`, `--path`, `--kind` or `--process` to narrow a lookup. Use `qatlas trace FILE --repo APP --compare-dispatch --format html` for a single-run report.

## Supply a dispatch marker

On an entry event using the existing call-span wire format, a producer can add the following fields.

```json
{
  "dispatch_site": {
    "source": "app",
    "line": 1,
    "column": 36,
    "rule": "unresolved-apply-or-index",
    "owner": ".dyn.route",
    "subject": "operand",
    "q_type": 100
  },
  "implementation": {"source": "app", "line": 2, "column": 1, "name": ".dyn.add"}
}
```

The event's own source and line locate the probe. Both additional source descriptors must identify the checked Git revision. The dispatch column points to the unresolved operator or operand in that revision's gap inventory. The implementation column points to the start of the named definition. Lines and UTF-8 byte columns start at one. The optional owner and subject disambiguate gaps at the same position. Each accepts up to 512 UTF-8 bytes.

When importing buffered JSONL logs, put the source declarations in the manifest site map and record `q_type` on the entry itself. The example harness measures `type` on the operand it supplies to the actual application. It tests the operand against the distinct lambdas in this synthetic fixture. On a successful return the event can carry `dispatch_result_type`, measured on the original application result. Atlas withholds a function association if this type is missing or callable. A partially applied q lambda can return a projection without entering the lambda body. A function claim requires a direct lambda, a unique matching source gap and definition, and a paired successful span with a measured non-callable result in a complete process stream. Lists, tables and dictionaries at supported apply-or-index sites can produce indexing observations. Code 99 includes dictionaries and keyed tables. A projection, composition, missing implementation, competing binding, reassignment, incompatible process scope, error exit or partial span retains its own status. [Harness](../examples/dispatch/harness.q) · [Site map](../examples/dispatch/recorded/manifest.json) · [q type reference](https://code.kx.com/q/ref/type/)

Atlas matches source information for the declared event. The producer is responsible for identifying the actual runtime operand, associating the probe with the actual caller and capturing the intended invocation. Atlas cannot independently prove the behaviour of an arbitrary harness or reconstruct uninstrumented invocations. The source gap stays open for other runs, inputs, loads and process states.

## Keep observations for later investigation

```sh
./qatlas index --project dispatch --repo /tmp/atlas-dispatch-app --store /tmp/dispatch.sqlite
./qatlas attach --project dispatch --repo /tmp/atlas-dispatch-app --store /tmp/dispatch.sqlite \
  --trace examples/dispatch/recorded/trace.json
./qatlas attach --project dispatch --repo /tmp/atlas-dispatch-app --store /tmp/dispatch.sqlite \
  --trace examples/dispatch/recorded/index-only/trace.json
./qatlas evidence .dyn.route --project dispatch --store /tmp/dispatch.sqlite \
  --revision 894f6de1b0d3a56c5379a63bbb0f3933c4fdca13 --format json
```

The final command works using the SQLite file and Atlas alone. The stored observation process is the capture instance ID, such as `worker-1`. Query the gap ID for its recorded events, the caller name for its matched sites, or an implementation name for associated successful calls. Each record keeps the probe, caller and implementation attribution separately and links to the SHA-256 and size of the original trace. The retained source excerpt is available with the gap under `observations.rows[].details`. The portability test removes the synthetic checkout and runs the read-only query without Git, q or the parser on PATH. [Regression tests](../tests/test_dispatch.py)

## Repeat the native experiment

```sh
python examples/dispatch/replay.py --native-q q --out /tmp/dispatch-new-mixed
python examples/dispatch/replay.py --native-q q --inputs index-only --out /tmp/dispatch-new-index
```

For each workload, a fresh q process loads the probe-free control and calls the committed business function directly. A second process runs the instrumented scenario. The collector checks returned values and trapped errors against independent expectations and saves the business checks, raw JSONL, site manifest and imported capture. Both workloads produced byte-identical retained files across two independent repetitions with q 4.1 dated 2026.05.01. A licensed q executable is required only to collect fresh observations. [Probe-free control](../examples/dispatch/control.q) · [Mixed business outcomes](../examples/dispatch/recorded/business.json) · [Dictionary-only business outcomes](../examples/dispatch/recorded/index-only/business.json)
