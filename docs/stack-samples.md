# Follow a native q call stack

A busy function can serve several callers. A count next to its name hides which route led there. Atlas groups complete sampled paths and shows the contribution of each caller. The offline importer reads fixed output from the native q call-stack sampler. Capturing fresh snapshots is a separate, optional operation.

From the Atlas source directory, reconstruct the synthetic Git tree and open the saved capture. These commands need the normal offline indexing tools. The capture already contains the profiler observations.

```sh
python examples/stack_samples/capture.py --out /tmp/atlas-stack-fixture --fixture-only
./qatlas stack-samples examples/stack_samples/recorded/native.json \
  --repo /tmp/atlas-stack-fixture/repo --format html \
  --trace-output /tmp/atlas-stack-fixture/profile.json > /tmp/atlas-stack-fixture/stacks.html
```

The retained native sample contains ten snapshots. Five reach `.sample.spin` through `.sample.left` and five through `.sample.right`. The shared function is the deepest observed frame in all ten. The report keeps unnamed outer frames and links each entry in a sampled path to its frame counts. [Retained native frames](../examples/stack_samples/recorded/native.json) · [Synthetic q workload](../examples/stack_samples/worker.q)

| Measure | How Atlas calculates it |
| --- | --- |
| Self | Count snapshots in which this exact frame is the leaf, including an unrecognized leaf. |
| Inclusive | Count snapshots containing this frame anywhere. Recursion can repeat a frame within a path and contributes one inclusive count per snapshot. |
| Path count | Count snapshots with the same complete outermost-to-leaf sequence. The native execution offset can change within a function. The frame identity uses the source file, native name, definition line/column and available function-text digest. |
| Coverage | Distinguish requested, observed, empty, failed and missing snapshots. An observed empty stack remains in the percentage denominator. |

To include the path analysis in a change review, pass `--stack-samples FILE` to `qatlas bundle`. The capture revision must equal the review head. Each distinct run/process pair gets its own HTML and JSON report. Matched functions link directly to their lines in the bundle’s source browser.

## Bind captured frames to source

Supply a source map from the filename in the native frame to the repository-relative file and SHA-256 of the file captured with the process. A source match also requires the native assigned name, exact lambda start line and zero-based UTF-8 byte column, and the SHA-256 of the native function text to match the indexed literal lambda. A native root name such as `..f` is looked up as the q root binding `f`. Matching uses the declared file even when the same q name is present elsewhere. Rebinding, aliasing or loading different code can leave a frame unmatched. The raw frame remains in the path with its own count and a reason. For untracked/system frames, a matching basename or familiar caller cannot establish a source mapping.

The importer accepts native frame objects from `.j.j .Q.prf0 pid` in the order returned by q. Wrap each resulting array in a numbered sample record. Include either the native `text` or `text_sha256` for source verification. Including both checks agreement. The optional `pos` is the instruction's position inside the original function text. The importer counts function appearances and records the native carets separately inside each matched function. The bundled fixture aliases local installation paths and uses text hashes for application frames before distributing the recorded file. [KX native sample columns and frame order](https://code.kx.com/q/kb/profiler/)

| Capture field | Meaning |
| --- | --- |
| `kind`, `schema_version` | `atlas-q-stacks`, version 1. |
| `revision`, `sources` | Full Git revision and entries with `file`, `path`, `sha256`. The native `file` key matches exactly. |
| `run_id`, `scenario`, `producer`, `runtime`, `process`, `label` | Identify this capture, workload scenario and one process instance. |
| `interval_ns`, `requested` | Requested interval and number of snapshot attempts. The interval describes the schedule. |
| `samples` | A record has `seq` and either `frames` or `error`. A native frame uses `name`, `file`, `line`, `col`. |
| `workload_sha256` | Optional input digest required by the repeated-profile comparison. |

The command accepts `--format text`, `json` and `html`. A single capture is bounded to 32 MiB, 50,000 attempts, 256 frames per snapshot and 250,000 total frame entries. HTML and JSON include all distinct frames and paths within those bounds. Text displays the first forty of each and reports truncation.

## Capture and compare runs

On a supported, licensed Linux q installation, collect the example using a fresh output directory and a distinct run ID.

```sh
python examples/stack_samples/capture.py --out /tmp/atlas-stack-run --run-id native-run-1
./qatlas stack-samples /tmp/atlas-stack-run/native.json --repo /tmp/atlas-stack-run/repo \
  --trace-output /tmp/atlas-stack-run/profile.json
```

The parent q process starts its own bounded synthetic child and samples it five times at a requested ten-millisecond interval in each of two phases. KX documents that `.Q.prf0` stops the target during each snapshot and requires a matching q binary. The experiment host's license configuration required access to its license daemon for fresh q starts. Saved-capture import and profile comparison ran with networking disabled. [KX sampler requirements](https://code.kx.com/q/kb/profiler/)

The trace export contains inclusive counts for source-matched functions, the observed denominator and the requested interval. Multiple native frame identities mapping to the same source site contribute at most once per snapshot. Failed or missing attempts mark the series incomplete. Short calls can fall between snapshots. These counts measure appearances in captured stacks. Invocation counts and elapsed durations require separate measurements. Supply independent run IDs and a fixed workload file to the existing repeated-profile command. [Compare repeated profiles](profiles.md)

A same-revision repeatability check ran the synthetic native sampler ten times, five independent process runs per comparison side. The hundred observed snapshots produced median inclusive shares of 50% for each caller and 100% for the shared workload on each side. The repeated-profile report gave a zero-percentage-point difference for all three functions. This fixed example allocates equal numbers of samples to its two phases. [Recorded repeated-profile measurements and per-run receipts](../examples/stack_samples/recorded/series.json)

## Which expression was on the stack?

Two calls to the same callee inside `.sample.branch` occur on different lines. The synthetic parent took five snapshots during each branch. Two fresh native q runs both reported caret offset 29 for the first five and 61 for the next five. The committed UTF-8 text has `£` on the first line and `été` on the second. The mapped locations are `worker.q:9:21` and `worker.q:10:12`, the dot starting each `.sample.spin` call. The caller has ten inclusive samples and zero self samples. The per-site observations show where it was waiting in those snapshots. [Synthetic worker](../examples/stack_samples/positions/worker.q) · [First run](../examples/stack_samples/positions/caret-1.json) · [Second run](../examples/stack_samples/positions/caret-2.json)

Open **Recorded execution carets** in a matched frame. Follow a location to the highlighted character in the bundle's source browser. A raw offset beyond the lambda, a missing offset, a newline and a byte inside a multibyte character are retained without a source location. Position zero points at the opening byte when supplied. Separate positions from recursive activations in one snapshot can each count once, while the enclosing function counts once. A caret can mark a caller waiting on a child or an interpreter control expression. Sampling cannot show how long an individual character took to execute.

Recreate the source tree with `python examples/stack_samples/capture.py --positions --fixture-only --out /tmp/positions`. Omit `--fixture-only` to take fresh samples with a locally licensed q. Attach a saved capture using `qatlas attach --stack-samples CAPTURE --repo REPO --project ID --store DATABASE` after indexing the same revision. A detached `qatlas evidence .sample.branch` query retains the observed counts, revision-scoped source sites, run identity and SHA-256 of the exact raw artifact. [Detached evidence workflow](stored-observations.md)

## Did the caller change across revisions?

Use `qatlas stack-routes` to compare adjacent named frames across two sets of raw native captures. In the example, the same functions have equal inclusive counts before and after a routing change. The report links each of four changed caller/callee pairs to the two definitions in each relevant revision. It also shows two unchanged pairs. Each reading retains the process instance, number of observed snapshots containing the pair and number of usable snapshots in that capture. [Native measurement, CLI and bundle commands](../examples/stack_routes/README.md)

Atlas counts an adjacent pair once per snapshot, including recursion. An unnamed or unmatched frame interrupts the path. A reading of zero means that both endpoints were independently source-matched in that capture and no matching adjacency was sampled. A missing endpoint or potentially conflicting unmapped frame leaves the share unavailable. Observed empty stacks count towards the denominator. Missing and failed attempts retain their own counts. Captures keep their original raw paths for inspection.

For the difference between median shares, supply at least five distinct run IDs per revision for the same process role, runtime, scenario, producer, workload digest, requested sample count and interval. Each run contributes equal weight. Multiple instances carrying one run ID are visible and withhold the difference. The supplied descriptor must hash to the value in every capture. The median difference also stays open for incomplete runs or missing endpoint matches. The report retains individual readings for interpretation.

The paired comparison accepts up to 32 captures per revision and 128 MiB in total. It displays up to 500 distinct pairs, selecting by total snapshot appearances and reporting the number omitted. It compares only functions retaining the same name and repository-relative source path. Each side separately verifies the containing file, lambda location and body digest. [Frame matching and native caret interpretation](#which-expression-was-on-the-stack)
