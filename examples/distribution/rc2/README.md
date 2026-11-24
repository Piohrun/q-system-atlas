# Internal RC2 qualification

Candidate `8b5627a199e74aa9acb4ff172221be7389799d51` passed the frozen engineering checks. Two separate offline builds produced the same source ZIP, grammar ZIP, demo ZIP, manifest and checksum file. All 702 archived paths, Git blob contents and Unix modes were checked against the release commit. The parser and demo include their applicable license notices. [Release record](qualification.json) · [Build manifest](build-manifest.json)

## What was exercised

| Check | Result |
| --- | --- |
| Python suite | The same 354 named tests passed with Fedora Python 3.10.20 and 3.15.2 and EL9 Python 3.9.25 and 3.11.13. The first Python 3.9 run caught a test using the later `zip(strict=True)` API. The corrected test checks case counts before comparing each pair. [Original failure](suites/initial-python39.log.gz) · [Final suite logs](suites/) |
| Semantic regression | Eight checkers passed. The 48 Finance/synthetic, 20 KX, 14 schema, 18 join, 13 dotted-field and 8 public amend cases retain their individual results. All 22 frozen mutation sites matched with zero falsely confirmed named targets. All 566 qSQL cases matched their recorded result shape. [Full results](semantics/summary.json) |
| Native q | Fresh Linux q 4.1, build 2026.05.01, passed 88 synthetic assertions across 11 fixtures. A second run from the exact candidate produced identical evidence. Each fixture has a source hash, completion marker and process exit code. [Native evidence](checks/native.json) |
| Upgrade and rollback | The RC1 and RC2 installations shared a parser cache and an evidence store. Prior reports, input hashes and observations were retained. Ambiguous, unknown and wrong-writer rule selections were rejected. Rolling back regenerated the prior review byte for byte. A separate exact-release test exercised original and migrated reconnect traces, including old-reader refusal of protected input through import, trace, both bundle options and store attachment. [Upgrade evidence](upgrade.json) · [Mixed-reader outcomes](checks/mixed-readers.json) |
| Jenkins | Jenkins 2.580.2 and its separate worker ran three synthetic Pipeline jobs. One JUnit case passed, a deliberately failing JUnit case failed the build, and the resQ-report fixture passed. All nine downloadable text, HTML and JSON reviews matched the controller's archived bytes. Jenkins identified the candidate assertion at line 7 as a source candidate. [Job receipts](jenkins/jobs.json) · [Nine archived reviews](jenkins/reviews.zip) · [Core and plugin inputs](jenkins/software.json) |
| Runtime and offline reading | The reconnect capture preserved connection generations. A stack comparison of 100 recorded samples from ten processes located the swapped callee, and Firefox followed the exact before/after source links. Detached stack and foreign-key queries ran with the application checkout absent or an empty executable PATH as specified in each receipt. The exact candidate reproduced all four result files. [Reconnect](checks/reconnect.json) · [Stack and browser](checks/stack-routes.json) · [Detached routes](checks/detached-routes.json) · [Detached foreign keys](checks/detached-foreign.json) |
| Study preparation | Eight blank packets were verified. Each condition supplies matching raw exhibits on the two changed-writer/test/subscriber cases. This validates study preparation. Human comprehension, guide upkeep and clone-triage outcomes still require participating engineers. [Packet checks](checks/writer-check.json) |

## Runtime costs

Median seconds for complete offline bundles, from three paired cold/warm runs in each workload. The many-module corpus has 1,024 files and 4,096 definitions. The large-module case has 4,805 lines. Memory is the largest resident set recorded for a bundle in either phase.

| Workload | RC1 cold / warm | RC2 cold / warm | Frozen limits, cold / warm | RC2 peak RSS |
| --- | ---: | ---: | ---: | ---: |
| Public TorQ | 3.911 / 0.449 | 5.203 / 0.622 | 15 / 4 s | 111.5 MiB |
| Many synthetic modules | 5.206 / 0.485 | 5.300 / 0.695 | 75 / 25 s | 94.8 MiB |
| One large synthetic module | 2.049 / 0.309 | 2.930 / 0.431 | 30 / 8 s | 117.9 MiB |

The RC2 bundles took longer than the archived RC1 runs on all three fixed inputs. All RC2 time and memory measurements stayed within their original limits, including cold/warm indexing and review where specified. Separate release measurements cannot isolate the reason for the increases. The receipts retain every repetition, limit, output hash and large-file source citation. [TorQ](torq/measurements.json) · [Many modules](many/measurements.json) · [Large module](large/measurements.json) · [Comparison](rc1-comparison.json)

## Check a local package

From the staged RC2 folder, run `python3 qualification/verify.py --package .`. Append `--repo /path/to/atlas-git` to compare the archived source bytes and executable bits to the exact commit. Without Git, the verifier checks the known package hashes, extracted demo, raw performance metrics, semantic outputs and retained receipt inventory. The receipts preserve observed behavior on the tested Linux systems. They do not supply a signature or a team acceptance decision.
