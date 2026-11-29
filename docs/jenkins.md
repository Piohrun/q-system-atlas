# Read an Atlas review from a Jenkins build

Download the archive from the build’s **Artifacts**, extract it with directories intact, and open the bundle’s `index.html` locally. Reviewers can follow links between the change review, committed source, dependency map, and other available evidence. The bundle includes machine-readable `data/review.json` and a plain-text `review.txt`.

## Add the stages to an existing job

Use the two stages from the [scripted Jenkinsfile](../examples/jenkins/Jenkinsfile) on the **same node and workspace** as the application checkout. For a job that already has a `node` block, put the stages inside it. The sample node label is `atlas-linux`. The agent needs Bash 4+, Python 3.9+, Git and the Tree-sitter CLI. Supply a C compiler or set `QATLAS_PARSER_DIR` to the absolute path of a matching prepared grammar. Provision a trusted, read-only Atlas installation and configure `ATLAS_HOME` as its absolute directory. Load the recipe and the executable from that installation. [Offline deployment](offline-parser.md)

The existing job supplies a checkout with both commits and their Git objects already present. The Atlas stages read committed source and existing test artifacts. Native q and a test runner are needed in the upstream test stage only when generating fresh evidence. Use local Jenkins artifact storage for an offline deployment. The recipe uses the standard Pipeline shell, workspace and archive steps. The optional Jenkins test-history display uses the JUnit plugin with SCM check publication disabled. [Archive step](https://www.jenkins.io/doc/pipeline/steps/core/#archiveartifacts-archive-the-artifacts) · [JUnit step](https://www.jenkins.io/doc/pipeline/steps/junit/#junit-archive-junit-formatted-test-results)

### Choose the commits and evidence

| Job environment | Value |
| --- | --- |
| `ATLAS_BASE` | Required full baseline commit or local ref. For a PR-only diff, pass the merge base computed by the job. |
| `ATLAS_HEAD` | Head commit or ref. Defaults to `HEAD`. Use the same checkout SHA that the test stage measured. |
| `ATLAS_BASE_RESULTS`, `ATLAS_HEAD_RESULTS` | Optional resQ v2 run directories. Each holds `test-results.json` and, when collected, `coverage.json`. Atlas checks recorded SHAs and joins coverage by run ID. |
| `ATLAS_EVIDENCE_MANIFEST` | Optional Atlas JSON manifest for per-revision evidence. Use it to attach coverage and performance reports from separate runs of the same commit. Manifest paths are relative to the manifest. [Format and example](review-followons.md#attach-coverage-and-benchmarks-from-separate-runs) |
| `ATLAS_BASE_JUNIT`, `ATLAS_HEAD_JUNIT` | Optional alternative for either revision. Supply one JUnit XML file containing suites and named test cases. Atlas labels the revision as user-assigned and displays case outcomes. A head XML file also populates the Jenkins tests tab when the JUnit plugin is installed. |
| `ATLAS_BASE_MUTATION`, `ATLAS_HEAD_MUTATION` | Optional resQ `mutation-report.json` for that revision. A report from a resQ release after 2.4.1 records its commit and source digests, and Atlas links each survivor to the reviewed source. A report that records another commit fails collection. |
| `ATLAS_BASE_STATE`, `ATLAS_HEAD_STATE` | Optional Atlas scenario JSON with observed values bound to exact source hashes. |
| `ATLAS_BASE_TRACE`, `ATLAS_HEAD_TRACE` | Optional Atlas trace capture from the respective commit. Matching workload, runtime, producer, method and site allow a profile comparison. |
| `ATLAS_HEAD_EXIT` | Optional numeric exit status from the upstream head test command. Preserve this when the job should collect the review after a test runner fails. |

Paths may be absolute or relative to the application workspace. Choose one test format per side. Omit both for a source-only comparison. Baseline artifacts may live outside the head checkout. A wrong recorded SHA, invalid report, invalid source hash or missing requested file fails collection. Jenkins must supply its normal `WORKSPACE` and `BUILD_NUMBER` values.

To continue into the review stage after your existing test command fails, capture the exit status in its current stage. For example, with a provisioned resQ runner and a suite under `tests`:

```groovy
env.ATLAS_HEAD_EXIT = sh(returnStatus: true, script: '''
    "$RESQ_BIN" cover tests --source src -cov-contexts -json -outDir artifacts
''').toString()
env.ATLAS_HEAD_RESULTS = 'artifacts'
```

Use a fresh test-output directory for each run, and list it in the application's `.gitignore` or place it outside the checkout. resQ records a dirty tree when Git shows an untracked file, so one step's report directory marks the next step's run dirty and Atlas then withholds that run's attribution. A resQ report that also records what kind of difference Git saw is bound to its commit when no q source was changed or untracked. Run `"$ATLAS_HOME/qatlas" doctor --repo "$WORKSPACE" --results artifacts` on the agent to see how a run binds before the review stage. [Review a project tested with resQ](resq.md)

For separate coverage and benchmark runs, capture the correctness command's status in `ATLAS_HEAD_EXIT` and set `ATLAS_EVIDENCE_MANIFEST` to the file that lists both runs. Omit `ATLAS_HEAD_RESULTS` when the manifest already names the head report. If the correctness runner terminates before writing a report, omit the corresponding report and coverage entries and preserve its nonzero exit status. Atlas can still build a review from source and any available evidence.

### Build outcome

The first stage generates the full offline workspace in a fresh directory, then archives it recursively. A legacy `ATLAS_HEAD_JUNIT` XML copy is kept on the agent for the Jenkins test-history step. The second stage fails the build for a reported primary head failure or error, an empty primary head report, an explicitly incomplete primary resQ run, or a nonzero `ATLAS_HEAD_EXIT`. The review displays each benchmark run's separate verdict. The job can apply its performance policy separately after archival. Skipped and pending cases retain their recorded outcomes. A missing optional head report is shown explicitly. A failed validation removes the partial bundle and returns an error. A retry writes a separate bundle. Jenkins retention controls how long each build’s archived files stay accessible.

### Reproduce on an agent shell

From the installed Atlas directory with an existing checkout, set values like these before running the same two shell stages that Jenkins invokes.

```sh
export ATLAS_HOME="$PWD"
export WORKSPACE=/data/builds/app
export BUILD_NUMBER=42
export ATLAS_BASE='HEAD~1'
export ATLAS_HEAD=HEAD
# If the test stage produced JSON, point this to its actual run directory.
export ATLAS_HEAD_RESULTS='artifacts'
ATLAS_REVIEW_DIR=$("$ATLAS_HOME/examples/jenkins/review.sh" collect) || exit $?
export ATLAS_REVIEW_DIR
printf 'Review bundle: %s/%s\n' "$WORKSPACE" "$ATLAS_REVIEW_DIR"
"$ATLAS_HOME/examples/jenkins/review.sh" check-head
```

## Full-bundle controller verification

The current recipe ran on a loopback-only Jenkins LTS 2.580.2 controller with a separate Linux agent. The controller served every generated bundle file after each build. Two builds used actual resQ 2.3.0 coverage and benchmark reports from two native q runs of the same synthetic commit.

| Head evidence | Jenkins result | Archived evidence |
| --- | --- | --- |
| Passing correctness run and separately reported benchmark regression | SUCCESS | Full workspace with coverage attribution and the failed benchmark verdict |
| Same reports and a recorded head test exit status of 17 | FAILURE | Same full workspace and both run IDs |
| JUnit with one deliberately failing test | FAILURE | Full workspace including source, data files and CodeTour. Jenkins also reported the failed case. |

## Controller verification for the earlier three-file recipe

The earlier Jenkinsfile ran on Jenkins LTS 2.580.2 with OpenJDK 25.0.5 and JUnit plugin 1458.1460.vd53b_087eeb_2c. A disposable Linux controller had zero build executors. A separate remoting agent labeled `atlas-linux` ran the stages from three existing synthetic application checkouts. Only loopback was available during execution. Jenkins used local artifact storage.

| Head evidence | Jenkins result | Evidence retrieved from Jenkins |
| --- | --- | --- |
| Native resQ 2.3.0 JSON and coverage, with a matching base run | SUCCESS | Archived review attributed the passing test to `.desk.reprice` |
| JUnit XML emitted by the native resQ head run | SUCCESS | JUnit test report returned one passing case |
| Generic JUnit XML with a deliberate failing limit test | FAILURE | JUnit test report retained one failing case and the review remained downloadable |

The controller’s artifact endpoint returned `review.html`, `review.json` and `review.txt` for each build. Every JSON report identified synthetic commit `2c333c8d3f7023b5a2528136f4d741a8e8aab8e7`. The source checkout, controller and agent were disposable. A separate [shell integration test](../tests/test_ci_recipe.py) exercises incorrect revision binding, runner exit status, retries and source-only review.

### Frozen Atlas candidate and fresh public resQ reports

On 2026-11-24 the three jobs above ran again against Atlas commit `20b0f1a0a6667fc2ce035214dab519dc1b8e8fa7` in a new loopback-only Jenkins controller and separate worker. Each build produced three downloadable reviews. The deliberately failing JUnit case remained visible in Jenkins test history. The archived JSON from all three jobs carried the candidate’s independently computed analysis rules digest.

Public resQ 2.3.0 ran the synthetic suite on each clean revision with native q 4.1 (2026.05.01). Both the public report validator and the coverage validator with its matching report passed on each pair. The archived resQ review preserved the exact raw artifact hashes, test ID, passing verdict and attributed source path on both revisions. Independent table observations recorded two returned rows both times and stored prices of `10 20` at base and `20 40` at head. Run IDs and raw hashes identify these individual executions. [Machine-readable receipt](../examples/jenkins/observed/candidate2.json) · [Nine original review artifacts](../examples/jenkins/observed/candidate2-artifacts.zip)

## Identifying the q runner

The tested public q framework is `Piohrun/resq` at commit `a3a84159bff04d218b53fcec11b932de42072728`. A public repository-name search on 2026-11-24 identified a separate exact-name `resqkit` project whose README describes a TypeScript emergency-call backend. We could not verify a distinct public q test reporter under that name. An internal distribution can use the Atlas integration through the actual resQ v2 or JUnit contract it emits. [Pinned q reporter contract](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/REPORTING.md) · [Separate ResQKit project](https://github.com/RosogaMatei/resqkit/blob/main/README.md)
