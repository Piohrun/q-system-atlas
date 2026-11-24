# Does the requested q timer interval match delivery?

Two fresh pairs of native q processes requested a 10 ms interval. The light callback arrived about every 10.1 ms. A callback that did 30 ms of busy work arrived about every 39.1 ms. Follow the changed setting to either process in the bundle, then open the named handler at its exact Git source line. The results apply to this synthetic workload on this host. [Open the first recorded report](recorded/timer-report.html) · [Preregistered protocol](protocol.md)

| Requested interval and workload | Observed entries per process | Entry gap median, repeats 1 / 2 | Callback elapsed median, repeats 1 / 2 | Callbacks longer than requested across both runs |
| --- | ---: | --- | --- | ---: |
| 10 ms, light | 6 | 10.138 / 10.138 ms | 0.0023 / 0.0071 ms | 0 of 12 |
| 10 ms, busy | 6 | 39.088 / 39.078 ms | 30.008 / 30.008 ms | 12 of 12 |
| 20 ms, light | 4 | 20.126 / 20.148 ms | 0.0038 / 0.0090 ms | 0 of 8 |
| 20 ms, busy | 4 | 40.127 / 40.091 ms | 30.008 / 30.011 ms | 8 of 8 |

Each six-entry window supplied five adjacent gaps. Each four-entry window supplied three. Eight disabled windows recorded zero entries in 80.21–80.32 ms of measured time each. The driver waited at least 80 ms before requesting the next setting or ending observation. At resume, q executed a guarded `system "t 20"` when the business count was six. The source comparison preserves that guard. The Git base requested 250 ms and was not timed. The public 250→1 ms source change is a separate case with no attached delivery evidence. [Application callback](application.q) · [Guarded resume](resume.q) · [Public timer change](../public_changes_05/README.md)

All eight processes reached the same application checkpoints. The first disable observed six calls and checksum 21. The second disable and final read observed ten calls and checksum 55. The four probe-free processes used the original callback. Matching states check the outcome of this workload. Observer overhead and real operating-system scheduling both affect measured times. The experiment measured neither scheduled ticks nor the scheduler’s policy for dropping or coalescing them.

## Inspect offline

The archived data is bound to synthetic Git commit `2a21eeb766a53a8f2cd686cab1d0f768a7d941cb` and native q 4.1 (2026.05.01). The command below creates that exact two-commit checkout. It requires Git and Python. Reading the archived reports and generating the bundle require no q executable or license.

```sh
python3 examples/timer_delivery/measure.py --repo /tmp/atlas-timer-app
./qatlas trace examples/timer_delivery/recorded/trace-1.json --repo /tmp/atlas-timer-app \
  --ref HEAD --compare-timers --format text
./qatlas bundle --repo /tmp/atlas-timer-app --base HEAD~1 --head HEAD \
  --head-trace examples/timer_delivery/recorded/trace-1.json \
  --replay examples/timer_delivery/recorded/trace-2.json --out /tmp/atlas-timer-bundle
```

Open `review.html` in the generated bundle. Under **Timer configuration changes**, select the busy process beside the head setting. Its window shows the requested period, actual gap distribution, callback duration, observed clock and sample counts. The callback body link opens line 4 of `application.q`. The registration link opens the value assigned to `.z.ts` on line 10. **Runtime** in the system explorer also opens the timer measurements. A headless Firefox check followed the change to the exact busy window, opened the callback source, navigated Back, and reopened the explorer timer section after reload. [Browser check](check_navigation.py)

## Reproduce the native measurement

Supply a locally licensed q executable. The synthetic applications use standard input/output. On the measurement host the q license service was required to launch new q processes. The independent source checks and HTML navigation ran in a private, network-disabled environment with loopback available for the browser driver.

```sh
python3 examples/timer_delivery/measure.py --repo /tmp/new-timer-app \
  --q /path/to/q --out /tmp/new-timer-captures
```

The runner verifies the hashes of the source, observer, driver and protocol against the workload descriptor. Repeat two reverses workload order. Each run records the native process IDs, checkpoint triples and buffered timestamps, then writes a standard Atlas trace with two process instances and its own run ID. The four timestamped cases and four controls ran serially on the same host. Fresh timings vary. [Workload descriptor](workload.json) · [First native process records](recorded/native-1.json) · [Second native process records](recorded/native-2.json) · [Trace one](recorded/trace-1.json) · [Trace two](recorded/trace-2.json)

The clock is `.z.p`, q’s UTC wall timestamp, converted into nanoseconds relative to an origin in the same process. The observer reads the requested interval before entry, samples the clock immediately before invoking the saved callback value and again immediately after it returns, then appends both rows in memory. Elapsed callback time includes the original callback’s own work, including its checkpoint output and timer reset on the final call of a window. Entry-to-entry gaps also include other event-loop and collector work. Setting timestamps mark observer readback after applying the request. Elapsed windows therefore begin and end at observation boundaries. The native callback argument carries a timestamp. This recorder deliberately uses measured function-entry timestamps for delivery gaps. [Observer source](observer.q) · [KX callback and timestamp reference](https://code.kx.com/q/ref/dotz/#zts-timer)
