# Can a reviewer reach the right source in a large offline bundle?

At the same function search, Firefox Back used to return to the Capabilities page and discard the query. This happened in every one of six fresh-browser trials. Atlas now saves the visible query in each browser history entry. Back restored the exact result list in all six repeat trials. The fixed build passed all 78 checks across the two repositories and met all 26 per-corpus median time budgets. The additional same-URL check also passed for Back, Forward, reload and Escape. [Registered tasks and budgets](protocol.json) · [History regression check](check_history.py)

## What the reviewer looked up

In public TorQ, the reviewer searches for `.anymap.util.removeanymap`, opens the change review and follows its head citation to the call to `.os.del` at line 7. A repository-wide literal search locates the related move operation on line 9. This unmodified TorQ revision has no authored capability catalogue. The capability check requires a genuine absence result. [TorQ source at the tested commit](https://github.com/DataIntellectTech/TorQ/blob/6097ce59849b786252738fa032e439e17879009f/code/common/anymaputils.q#L7)

In the 1,024-file synthetic estate, the search term `eligibility` takes the reviewer to the *Validate trades* capability and its declared owner. A function search for `.s0112.allow` leads to the changed `p>=0` predicate at line 1. The source search locates the caller expression on line 4. Before timing, the builder checks the expected source strings against the committed blobs on both systems. [Synthetic generator](../scale_corpus/generator.py) · [Build and source checks](build.py)

## Browser wait

Each number is the median elapsed milliseconds across three new Firefox processes and profiles for that corpus. The timer begins with the browser action and ends after the expected DOM condition and two animation frames. Search uses WebDriver typing. Activation uses the rendered link or control. Fresh page load begins in a running blank browser. Starting Firefox and establishing the automation session took a separate median of 1.45 s on TorQ and 1.43 s on the synthetic runs. Filesystem pages may already have been cached.

| Action | Public TorQ | Synthetic estate |
|---|---:|---:|
| Fresh explorer | 148 ms | 139 ms |
| Search for capability | 67 ms | 60 ms |
| Open capability result or verify catalogue absence | 33 ms | 35 ms |
| Search for function | 50 ms | 49 ms |
| Open function | 34 ms | 33 ms |
| Back to exact function search | 32 ms | 33 ms |
| Open exact head source line | 51 ms | 50 ms |
| Back to function | 36 ms | 32 ms |
| Open investigation for the changed function | 166 ms | 120 ms |
| Follow investigation citation to source | 67 ms | 79 ms |
| Search all head source text | 59 ms | 66 ms |
| Open matching source line | 42 ms | 39 ms |
| Back to previous source citation | 24 ms | 27 ms |

The baseline succeeded on the other 72 checks. Routine timing variation between the two builds is visible in the raw samples. The return-to-search change addresses the observed loss of navigation state. [Baseline browser observations](observed/baseline.json) · [Fixed browser observations](observed/fixed.json)

## Bundle size and memory

| Fixed build | Public TorQ | Synthetic estate |
|---|---:|---:|
| q files / named functions | 218 / 1,191 | 1,024 / 4,096 |
| Complete HTML and JSON bundle | 16.79 MiB | 14.02 MiB |
| Explorer / review / source HTML | 3.38 / 2.91 / 0.82 MiB | 3.35 / 1.42 / 0.55 MiB |
| Single cold bundle build, peak process RSS | 4.25 s, 88.2 MiB | 5.33 s, 82.2 MiB |
| Median blank Firefox process-tree PSS | 453.0 MiB | 433.9 MiB |
| Median explorer process-tree PSS | 495.4 MiB | 489.5 MiB |
| Largest sampled browser process-tree PSS | 607.1 MiB | 591.1 MiB |

The memory sampler sums Linux proportional set size at four checkpoints in each run, after opening the blank browser, explorer, source and review. This includes Firefox and its subprocesses. A short-lived peak between checkpoints can exceed the largest sample. The compiler and bundle process high-water RSS uses Linux `wait4`. All browser sessions ran serially in a Linux network namespace with only loopback, on a shared Intel Core Ultra 7 155H workstation with 30.6 GiB of system RAM and headless Firefox 160.0. [Baseline build measurements](observed/baseline-build.json) · [Fixed build measurements](observed/fixed-build.json)

These measurements establish that the scripted routes reach known answers on this host. Engineers must select questions, interpret evidence and decide whether an answer is justified. The browser sessions measured none of that human time. The separate counterbalanced pilot measures elapsed time and grades source-backed answers from actual participants. [Human study protocol](../pilot/README.md)

## Repeat offline

Use a local TorQ Git repository containing the two commits in the protocol. Generate the synthetic repository in a fresh directory as described in its README. Run the following commands from the Atlas root on Linux with Git, tar, Firefox and Atlas's parser prerequisites installed.

```sh
python examples/scale_corpus/generator.py --repo /tmp/atlas-ui-synthetic
unshare -Urn python examples/browser_scale/build.py \
  --atlas-revision d53398e35ff455d17436fe4d8326900810b4cb4c \
  --torq /path/to/TorQ --synthetic /tmp/atlas-ui-synthetic --out /tmp/atlas-ui-fixed
unshare -Urn sh -c 'ip link set lo up && exec python examples/browser_scale/measure.py \
  --bundles /tmp/atlas-ui-fixed --atlas-revision d53398e35ff455d17436fe4d8326900810b4cb4c --out /tmp/atlas-ui-fixed.json'
unshare -Urn sh -c 'ip link set lo up && exec python examples/browser_scale/check_history.py /tmp/atlas-ui-fixed/synthetic'
```

For the baseline, use Atlas commit `17c1b30bde235f13bc6277f657a3f46e3da28e27` and fresh output paths. The runner retains each incorrect result and exits unsuccessfully when an answer or median misses its budget. Each corpus uses three fresh profiles. Their order alternates between repetitions. [Browser runner](measure.py) · [Firefox fixture](firefox.py)
