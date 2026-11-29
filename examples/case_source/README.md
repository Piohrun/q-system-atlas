# Read the assertions behind a green case

In a two-revision review, choose **Test plan**, expand a changed function and follow a case under **Recorded hit**. The case lists the assertion count from the resQ report, the matching declaration in the committed test file and possible assertion expressions in that declaration. Open a source link to inspect the surrounding q code and its control flow.

The **checks price and a conditional floor** case passed and resQ recorded one assertion. The committed body contains `.tst.musteq[n;2]` and `.tst.mustgt[n;200]`. Its floor check sits inside `if[0b;…]`. Another green case recorded one assertion inside a helper and has no supported assertion syntax in its own body. A third green case bound a local function called `musteq`, contained quoted and commented examples, and recorded zero assertions. [Frozen code and line labels](protocol.json) · [Fixture test file](test_controls.q)

## Matching a case

Atlas uses resQ’s published v3 identity framing, which the 2.x release line keeps, and checks the parent test ID against the report’s exact file, suite and description. A report from another release line, or one whose manifest names another identity algorithm, keeps its verdicts and has its source match withheld. Declarative `shouldEach` rows keep separate case IDs. They point to the shared source declaration after Atlas checks the parent identity. A numbered duplicate title needs the relevant reported line. A missing line can still locate a unique supported literal identity. A report-supplied line that points to a different case is withheld. ResQ computes generated titles and parameter values when the suite runs. Atlas retains the recorded verdict and count when it cannot establish a compatible literal declaration. [Public identity code](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/lib/output/sanitize.q) · [Public v2 schema](https://github.com/Piohrun/resq/blob/a3a84159bff04d218b53fcec11b932de42072728/docs/schema/resq-report-v2.schema.json)

Supported source forms include literal `.tst.desc` or `describe` suites, directly declared `should`, `it` and `shouldEach` cases, and nested `alt` groups. Fully applied bracket assertions and standard infix assertions can produce sites. The position is a one-based UTF-8 byte column at the assertion name. The client displays an excerpt of up to 240 characters. Hooks, helper definitions, unsupported constructors, computed registrations, unapplied projections and names shadowed by visible q locals have separate or unresolved meaning. A generic q script and a resQ test file have different loaders. Native q rejected a multiline script ending with an unindented closing brace, while the public resQ loader evaluated the identical layout in these test suites. Atlas treats standalone closing brace lines as continuations for this adapter and maps positions back to the original bytes.

The scan allows 256 KiB per file, 2 MiB of distinct source across the two revisions, 4,096 scanned executions and 8,192 rendered assertion sites per revision, and 64 displayed sites per case. Files and cases beyond a budget carry an explicit reason or omission flag. The adapter uses the bundled q grammar and requires readable committed source. It never executes the fixture or loads the framework while producing a review.

## Repeat the checks

The case labels and withholding questions were committed before collection. Native q and a staged public resQ 2.3.0 release produced 11 passing execution rows per revision. They include two declarative rows and an ordinary case that ran two `forall` rows. Its result remains one case execution. The normalized artifacts retain run IDs, commits, file names, declaration lines, assertion counts and attributed coverage. Raw run digests distinguish them from the portable exhibits. The pre-implementation review emitted 22 file-only references. [Native records and baseline](recorded/receipt.json)

To recreate the project and generate a bundle with the checked-in evidence, run the browser qualification below. It starts Firefox in a private loopback namespace and checks the displayed marked character and complete line against the original Git blob.

```sh
unshare -Urn sh -c 'ip link set lo up && python3 examples/case_source/qualify.py --work /tmp/atlas-case-review'
```

To repeat just the native collection with an existing licensed q installation, run the following against a separate checkout of the pinned public release. Keep the output directory outside the synthetic fixture repository.

```sh
python3 examples/case_source/capture.py --public-resq /staged/public-resq-2.3.0 --work /tmp/atlas-case-capture
```

The same protocol ran against resQ 2.4.1 (tag `v2.4.1`, commit `db6bdf7e6a73554e07a5dd387003438c814f67e2`) with native q 4.1. Both fixture commits, all 11 execution rows per revision, their test and case IDs, declaration lines and assertion counts equal the 2.3.0 record. The capture without line annotations again located only **Risk pricing / repeated**. Pass `--release 2.4.1` with a checkout of that tag to repeat it. [resQ 2.4.1 records](recorded-2.4.1/receipt.json) · [Without line annotations](recorded-2.4.1/no-lines/receipt.json)


A second genuine capture used resQ’s `-no-line-annotations` on both revisions. All 22 green verdicts had null declaration lines. The unique **Risk pricing / repeated** case still resolved to base line 48 and head line 49. The other suite contains a computed case title, so a line-free match could conflate it with one of its literal declarations. Atlas withheld those ten source matches per revision while preserving each verdict and count. Pass `--no-lines` to the collection command to reproduce this condition. [Case identities, counts and artifact hashes](qualification.json)

In the ordinary capture, Atlas matched ten of eleven executions per revision. It withheld the computed name and linked every supported declaration and possible assertion to the predeclared line. Firefox followed 12 links from a green verdict through the Test plan, including both revisions of the two conditional-case candidates. Every jump agreed with the selected Git blob, complete displayed line and one-based UTF-8 byte position. [Browser results and source receipts](qualification.json)
