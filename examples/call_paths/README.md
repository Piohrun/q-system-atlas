# Follow a named q application between two selected functions

In the public kdb+tick fixture the subscriber `.u.sub` reaches the table selector through `.u.add`. The examiner checks every hop against its original Git blob and compares the operator text with the destination name. An offline Firefox session selected both functions, followed the cited call site at line 14, UTF-8 byte column 105, and returned to the same route with Back. [Public q source](https://github.com/KxSystems/kdb-tick/blob/85c08ff192b0a103b323246c7300a37919be6159/tick/u.q#L14-L16) · [Checked results](qualification.json)

The fictional risk service can finish an approval through either of two equal-length branches. The explorer shows one two-hop route and signals the alternative. It reports why other searches stop at a dictionary argument, a qSQL column collision, competing fee implementations, a table, a passive literal or a literal-false condition. The declared risk and archive processes share a module. The finder holds the selected process across that module. Native Linux q 4.1 independently checked three outcomes, including a real dictionary lookup returning 6. No public application was executed. [Fixture](fixture.py) · [Registered questions](questions.md)

```sh
python3 examples/call_paths/fixture.py /tmp/atlas-risk
./qatlas call-path .risk.approve .shared.finish --repo /tmp/atlas-risk --process risk
./qatlas bundle --repo /tmp/atlas-risk --base HEAD --head HEAD --out /tmp/atlas-risk-review
python3 examples/call_paths/check.py --tick /staged/kdb-tick
```

To repeat Firefox checks on Linux, run the checker with `--browser` in a private loopback-only network namespace with Firefox available. For independent native checks, pass `--q /path/to/locally-licensed-q`; the native suite loads only the synthetic files. In the synthetic project, Firefox and Python returned identical statuses, limits, directed citations and gap locations for all 1,500 in-scope endpoint and budget combinations. Repeat with `check_parity.py --html path/to/explorer.html --model path/to/explorer.json` using matching files produced by `qatlas explore --html ... --json ...`. The ordinary CLI and offline browser require neither native q nor a running service. [Using the finder](../../docs/call-paths.md)

## Existing explorer cost

The comparison wrote both ordinary explorer HTML and JSON on the same host and checked for identical artifact hashes across repeated runs of each build. On the 218-file public TorQ revision, HTML grew from 3,719,472 to 4,269,055 bytes with the indexed routes and guard evidence. Warm median generation took 0.364 s before and 0.380 s after. On the 1,024-file synthetic corpus it grew from 3,527,105 to 3,839,345 bytes, with warm medians of 0.375 s and 0.396 s. Peak measured resident memory on TorQ rose from 83,772 to 92,092 KiB. For the many-module corpus it was 68,832 KiB before and 68,528 KiB after. These figures measure generation on one host. They do not measure a developer's time to a correct answer. [Original measurements and commit IDs](costs.json) · [Measurement program](measure.py)
