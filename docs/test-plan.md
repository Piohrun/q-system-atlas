# Choose tests for a q change

Open **Test plan** in a revision review. In the repricing example, both revisions record a function hit for “preserve the row count”. Open the test link and its assertion source candidate to read the comparison in the committed body. The row count stayed at two while the stored prices doubled. Follow the head-side reader of the price field to decide whether to add an assertion on the values returned to the risk report.

```sh
./qatlas system-demo --out ./pricing-review
```

For a team change, attach the test report and coverage from each revision to the usual review command. A single side can also supply evidence.

```sh
./qatlas review --repo /staged/book --base main --head HEAD \
  --base-report before/test-results.json --base-coverage before/coverage.json \
  --head-report after/test-results.json --head-coverage after/coverage.json \
  --html review.html --json review.json --format brief
```

## Reading the evidence

| Entry in the plan | What the reviewer can do |
| --- | --- |
| **Recorded hit** | Inspect the case that entered this function in the supplied run. Atlas matches its execution ID, repository-relative q source path and symbol. A reported commit or CI SHA must match the selected revision. Open the cited case and inspect the possible assertion expressions alongside the recorded count. Passing, failing, skipped and other reported verdicts retain their recorded meanings. |
| **Declared for a capability** | Check the tests listed in that revision's `.qatlas.json` under `catalog[capability].tests`. A matching verdict shows whether the declared case ran in the supplied report. Parameterized resQ cases retain their individual execution IDs and verdicts. The declaration alone supplies no function hits. |
| **Possible caller or consumer** | Consider rerunning a case that hit the related function. The recommendation cites a source application or the field, reader role and affected qSQL operation. Verify the variable resolves to that callee or dataset in the intended process. An observed hit on a neighboring function leaves the actual call path, branch and assertion open. |
| **Check a reader** | A named write changed and Atlas found a possible reader with no attributable test in the supplied evidence. Inspect the cited expression and decide which downstream result or row set the change should preserve. |
| **Unresolved hit** | A reported hit lacks a source file, the same file reassigns the name, or its run has a dirty or user-assigned revision. Work from the source and rerun with commit-bound, file-specific evidence to identify the executed body. |
| **No attributable function hit** | Check the run's limitations. JUnit supplies case verdicts, aggregate metrics count hits for the whole run, and missing or truncated test contexts can leave individual executions unidentified. An empty result cannot establish that a function has no test. |

Each changed binding has a base and head entry. Opening a head test displays the file from the head commit. A removed function can still have useful base tests. Definitions with the same name in different files need an exact path. Repeated or rebound definitions within a single file can still be ambiguous. A dirty run or a run without a commit supplies leads that may refer to a different body.

Direct callers stay within a common declared process or a shared unlabelled file. Further caller chains and downstream readers inherit the existing impact walk's limits and source scope. In the compact terminal view, a failing or errored candidate is shown first for a binding. A selected test exercises only its recorded scenario. Atlas runs no tests while constructing the plan. [Impact scope](impact.md) · [Evidence adapters](../README.md#attach-evidence-from-an-existing-replay-or-test-job)

## Using the JSON

`test_plan.bindings` uses one row per changed function record. Its `change_index` locates the source diff in `changes`. Each side identifies the definition line, evidence state, direct hit IDs, declarations with matching execution IDs, related sites and tests, readers without attributed hits, and unresolved hit reasons. File, line, process scope and reader role retain their source provenance. `test_plan.runs[side]` gives the Git revision, supplied run ID, binding, diagnostics and limitations. Only referenced tests and declared IDs are listed there. A JUnit file or absent run can have a null run ID.

For a cited test file, a standalone report stores at most 8,000 characters of committed source, within a 160,000-character budget for each side. The file row records the original source SHA-256 and whether an excerpt was taken. For resQ 2.x reports, each referenced execution can additionally carry a `case_source` object. It records the original file blob and SHA-256, reported declaration line and assertion count when supplied. A line-checked literal suite and case declaration, or a unique supported literal identity when a line is absent, can provide exact source candidates. Click the case under **Test plan**, then expand **Assertion source candidates**. Each link opens the right revision at the assertion operator. The terminal text view prints the same locations and expressions. [Shared-file example with source receipts](../examples/case_source/README.md)

A recorded count belongs to the case execution. Source candidates can occur inside a branch that did not run, a nested function, or an iteration. A helper or fixture hook can account for a recorded assertion outside the case body. Two parameter rows can have distinct execution IDs at the same source declaration. The importer recomputes resQ’s v3 parent test ID from the file, suite and title, and withholds a report from another release line or identity algorithm. Supplied lines that conflict with this identity, computed titles, dirty or user-assigned revisions and malformed files leave a reason in the review. Other report formats retain their file and verdict evidence when supplied.

Review JSON records the SHA-256 digest and byte length of each original results, coverage, JUnit, state and runtime trace file under `artifacts.base` or `artifacts.head`. The HTML and text reviews list these under **Original evidence checksums**. A colleague can compare the recorded digest to the archived CI artifact byte for byte. These receipts cover the supplied file, including whitespace. Commit binding and hit attribution are checked separately. Atlas omits the local evidence filename from the receipt.
