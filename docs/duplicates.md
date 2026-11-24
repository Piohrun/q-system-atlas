# Compare repeated q source

A reviewer changing an end-of-day handler can use Atlas to find other functions with the same sequence of q operations. Open each cited revision and check its caller, bindings and tests before deciding whether the sites should change together.

```sh
./qatlas duplicates --repo ./project --ref HEAD
./qatlas duplicates --repo ./project --ref HEAD --mode blocks --html ./blocks.html
./qatlas duplicates --repo ./project --ref HEAD --mode blocks --min-statements 4 --min-tokens 24 --format json
```

The default search compares entire named function definitions with at least eight syntax tokens. It ignores formatting and comment trivia. In a restricted class of closed arithmetic expressions it also normalizes formal parameter names. The report labels the method for each group. Shared syntax at two sites is a reason to inspect their inputs and effects.

## Find repeated blocks

Block mode looks inside the outer body of each indexed named function. The defaults are three consecutive complete statements and sixteen syntax tokens in total. A seed must occur in two differently named functions. Atlas extends matches to their first difference and reports pairwise-maximal runs. A repeated run may occur within a larger candidate elsewhere. Repetitions of a single identical statement are excluded, and overlapping sites within each group and body segment are counted separately as omissions.

Comparison uses the parser's complete statement representation. It retains operand roles, operators, identifiers, literal spelling, grouping and argument holes. Parameter names must agree in block mode. Final and intermediate expressions can match. Comments between statements and differences in indentation can survive in the original source excerpts. An empty statement or a statement containing an inner lambda breaks a run. Atlas never concatenates statements across these boundaries or across functions. Expressions nested inside conditionals and qSQL are considered only within their enclosing statement. Projection bodies may contribute source even when bound inputs differ.

The JSON includes the full Git revision, analyzer version, group fingerprint, containing function and exact half-open byte range. The first line and UTF-8 byte column are both 1. The end position is immediately after the last token. Excerpts retain the source from the first token to the last and are clipped only after 4,096 characters. The full ranges remain available for longer snippets. Atlas verifies the canonical bytes when grouping statements. The SHA-256 fingerprint identifies the evidence for a group.

Search covers regular, parseable q files accepted by the snapshot. Check source diagnostics for missing or ambiguous definitions. A shared sequence may have different bindings, table contents, side effects or process ownership. Renamed locals, equivalent qSQL expressions and different algorithms can all yield distinct syntax.

### Limits

Block mode accepts 2–32 statements for the seed and a positive token minimum. The index stops at 150,000 statements or 48 MiB of distinct canonical statement data. A seed appearing more than 128 times is excluded. At most 250,000 seed-site pairs and 2,000,000 extension comparisons are considered. Any of these search limits appears in the report. Results are sorted by descending token count and statement length, then by source position. The JSON distinguishes groups omitted beyond 100, sites omitted beyond 64 per group and overlapping sites. A search that hits a limit can miss candidates.

## Reproduce the public example

Stage the TorQ Git clone and the Atlas parser on the review machine, then run the following against local objects.

```sh
./qatlas duplicates --mode blocks --repo ./TorQ --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 --format json --html ./torq-blocks.html > torq-blocks.json
./qatlas duplicates --repo ./TorQ --ref e901a32e044f14b7d3b3a6a117119ed8c6b36f99 --format json > torq-functions.json
```

In the network-disabled run, the snapshot contained 1,191 named definitions. Block mode examined 3,130 statements and found 381 definitions with at least one eligible segment. There were 347 barriers containing nested lambdas, 42 source diagnostics and no search limit. Four groups returned nine source ranges. Each snippet matched the bytes independently extracted from the pinned Git blob.

One group covers the server lookup and the two queries that split results by database process. Both the write-down engine and the end-of-day handler use those three statements. Their surrounding operations differ. The whole-function search produced 25 groups and did not pair these two functions. [Write-down engine, lines 89–91](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/dqe.q#L89-L91) · [End-of-day handler, lines 131–133](https://github.com/AquaQAnalytics/TorQ/blob/e901a32e044f14b7d3b3a6a117119ed8c6b36f99/code/processes/dqe.q#L131-L133)

The other groups concern subscription handling, performance-test startup and a timezone test. These results establish what matched at this revision. The [clone triage exercise](../examples/clone_triage/README.md) measures whether engineers consider sampled pairs worth maintaining together.

## Inspect formerly matching source during a change review

Open **Matching source** in a normal review or follow **Inspect matching source** on a changed function. Atlas compares group membership in both committed revisions. When one copy changes, the group retains the original pattern, each indexed sibling, the two source locations and any file-attributed function test hits. A bundle opens each range in its base or head Git blob. [Worked public and synthetic examples](../examples/clone_changes/README.md)

The review uses the whole-function rules above at eight tokens and also compares windows of three adjacent complete outer statements at sixteen total tokens. The statement window retains names, literal values and operand roles; an empty statement or a statement containing an inner function breaks the window. Review block windows cover named, directly assigned lambdas. Different named functions must contribute for a block pattern to qualify. The standalone block search can additionally extend windows into longer runs. Multiple review windows can describe the same longer region.

The review identifies source owners by path and qualified name. If a function no longer contains the earlier window, unique unchanged neighbouring statements can identify a corresponding region in the other revision. Function boundaries can supply one end. Otherwise the report opens the containing definition and labels the block correspondence unresolved. Repeated windows report their individual same-revision source ranges without pairing ordinals across edited bodies. A rename or move can appear as a departure and an arrival.

Source bindings that retained a fingerprint, independently changed, disappeared, or now match appear separately. When a bounded group changes together and uniquely corresponding sites still share new syntax, both fingerprints are recorded. A path with unavailable parsing or repeated definitions retains an unresolved state. File-scoped test hits refer to the containing function. A bare test verdict supplies no statement execution evidence. Process and capability labels describe source ownership. A maintenance decision still requires review of inputs, effects and tests.

The review indexes fingerprints directly without materializing member pairs. It examines up to 100,000 function definitions and 150,000 indexed outer statements per side. Exceeding either bound withholds that mode on both sides. Individual files have a 16,000-statement extraction budget and individual bodies have a 1,024-statement ceiling. The report displays up to 32 changed groups, 12 owners in a group, three matching ranges per owner and six associations of each test evidence kind. Each excerpt contains up to 480 source characters; the full half-open Git range remains available. Known omissions are counted.
