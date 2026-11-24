# Compare repeated q profiles

Use `qatlas profile-runs` when a change review raises a performance question. Each result compares one function at a particular source path, process instance ID and measurement method. Expand **Individual readings** to inspect the underlying timing or count for every capture.

## Open the measured example

The example replays one trade through a synthetic tickerplant and RDB. Two consecutive reads of the q wall clock bracket one invocation of `.desk.reprice` on the RDB. Fresh q workers run each revision six times, alternating which revision starts each block. Subscription, filtering, delivery and insertion all happen before the measured call.

```sh
./qatlas system-demo --out /tmp/atlas-system --keep-repo /tmp/atlas-pricing-repo
./qatlas profile-runs --repo /tmp/atlas-pricing-repo --base HEAD~1 --head HEAD \
  --workload examples/profiles/workload.json \
  --base-run examples/profiles/runs/base-*.json \
  --head-run examples/profiles/runs/head-*.json \
  --html /tmp/repeated-profiles.html
```

Open the HTML locally, use the default terminal report, or choose `--format json` for machine-readable output. Building the comparison needs Git, Python, the Tree-sitter CLI and either a C compiler or a prepared grammar directory. A licensed q runtime is required only to collect new native observations. [Prepared grammar setup](offline-parser.md)

| Recorded site | Base | Head |
| --- | ---: | ---: |
| Independent process runs | 6 | 6 |
| Median time per call | 5,242.5 ns | 6,404.5 ns |
| Middle half of runs | 4,651.25–6,770.5 ns | 4,938.5–8,177.25 ns |
| Full range | 4,540–18,960 ns | 4,818–8,588 ns |

The observed difference between medians is +1,162 ns per call. The middle halves overlap. One base run took 18,960 ns and remains in the report. Scheduling, the cost of reading the wall clock and a cold process can all affect measurements this small. These observations cannot establish that the edit caused a slowdown.

To collect fresh observations into a new directory, run `python3 examples/profiles/collect.py --q /path/to/q --out /tmp/fresh-captures`. The collector uses the existing native replay and checks the pinned harness files against the workload descriptor. The two subscriber scripts differ in their post-measurement assertion on the stored price. Each block runs serially. Each capture has a unique run ID and its original application blob hash. The command executes only the two synthetic fixture blobs supported by the replay harness.

A two-capture `qatlas review` also displays the totals recorded by its producer. For example, 200 ns across 10 invocations means 200 ns in total. Each side retains its process label, call count and supplied workload digest. Different scenario, runtime, producer or workload identities leave the readings separate. When neither producer supplied a workload digest, a pair with matching scenario labels is marked as having unknown exact inputs. Measurements in a harness also require the same reported harness digest. Revision-scoped source can change between commits.

## Compare your own workload

1. Save a workload descriptor or an exact input fixture. Include the input data digest, setup, worker configuration, collector version, placement of the timing probe and warmup policy in the descriptor when those affect the experiment.
2. Run the workload repeatedly on each revision. Give each independent execution a unique `run_id`. In every Atlas trace v1, set the additional top-level `workload_sha256` field to the lowercase SHA-256 of the exact file supplied to `--workload`. For example, compute this value in the collector with `hashlib.sha256(workload.read_bytes()).hexdigest()`. This is the producer's assertion about what ran. Atlas recomputes the digest from the supplied bytes. A matching digest cannot establish hardware equivalence or prove that an upstream collector executed the described workload.
3. Record a function-level profile at the entry line of the measured q definition. Provide its process ID, qualified function name, repository-relative path through a revision-scoped source, measurement method and units as described in the [capture contract](runtime.md). Use consistent process identifiers, process labels and clocks across the independent executions. Atlas verifies the revision, file bytes and named entry using the Git repository. The recorder supplies the runtime identity, invocation counts and timing values.
4. Pass the capture files as `--base-run` and `--head-run`, with refs for the two committed trees. Supply specific file lists or shell globs. Reordering input files gives the same output. A missing workload digest, a mismatched revision or source blob, or a repeated run ID causes the command to fail before producing its report. Copying a capture under a different filename does not add a run.

## Read the measurements

A **timed-calls** reading is total recorded nanoseconds divided by the recorded invocation count for that function in one run. A **call-count** reading is the number of observed calls per run. A **stack-samples** reading is the percentage of snapshots containing the frame at the stated sampling interval. The JSON retains each total, count and denominator. A run missing a site stays explicitly missing.

Each run gets equal weight. The descriptive statistics use inclusive, linearly interpolated quartiles and the median. Outliers fall beyond 1.5 interquartile ranges from the nearest quartile. They remain in the distribution. A delta is the head median minus the base median, in nanoseconds per call, calls per run, or percentage points. The quartile overlap indicator describes this sample and supplies no confidence level.

Atlas withholds a numeric delta for sites with fewer than five independent run IDs on either side, different recorded scenarios, producers or runtimes, a missing or ambiguous site, unverified source, or an incomplete profiled process. A second assignment to the binding in the same file, including a guarded assignment, also keeps the reported readings separate. Timings also require equal, positive invocation counts. Stack profiles require the same sampling interval and denominator. Different clocks and methods have separate rows and require a matching series on both sides. Five is a reporting threshold. The repetitions needed to answer a particular performance question depend on workload variability, experimental design and the size of effect that matters.

Use `qatlas stack-samples` to inspect raw native q paths, see self and inclusive counts, and produce source-matched inclusive profile inputs for this command. [Native q stack samples](stack-samples.md)

## Import a qprof statement profile

A native `.prof.data` export can identify which closed q statement groups completed, how many times they completed and their aggregate elapsed times. Attach original runtime identities to inspect the matching source group. [qprof import and review](qprof.md)
