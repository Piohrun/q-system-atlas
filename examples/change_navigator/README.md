# Triage a wide q change by assignment

Open **Changes** in the Explorer of an Atlas review bundle. Enter a path fragment, a symbol, or words from both. Choose a process and capability to find the affected source on either reviewed revision. When both filters are active, the selected process and capability must occur together on at least one side. Select **Base** or **Head** to restrict ownership to that revision.

A result explains its classification, shows the two ownership declarations when they differ and offers source links at verified locations. Expand **Compare source excerpts** to inspect changed lines, including whitespace. The first differing q token is linked when available. Larger bodies, template limits or source recovery can give a source-region or declaration anchor instead. Each link identifies its basis. Pagination shows up to 40 rows at a time. The URL retains the filter values and page, including when a developer uses Back after reading the full file.

**Status** distinguishes removal from a path, uncertain bindings and withheld analysis. When the full review identifies the same qualified function and syntax at a unique new path, both rows link the possible move to the opposite revision. **Change kind** separates q syntax, layout/comments, binding or ownership changes, definitions, top-level q and changes visible only in Git file content. Review links open the specific function investigation, top-level hunk or timer entry when available. Top-level and file rows use declared process scope from each revision. Capability declarations apply to named functions. A raw-file result for withheld analysis can still link to readable committed text. Named source changes and changes to top-level expressions in the same file get separate rows. Entirely unreadable source carries its Git identity and coverage status.

The full change review stays available. Test outcomes, guide changes, measured runtime behavior, and unrelated deployment declarations have their own sections there. The machine-readable navigation inventory is `change_inventory` in `data/system.json`. It uses the same rows shown in the Explorer, including Git blob IDs, byte columns, coverage, status, both sets of labels, and any excerpts capped by the top-level review. Each changed q file has a row or a represented function. A context change can also surface a function whose source bytes are unchanged.

## A repeatable assignment

The fixture uses 128 eight-module q services from Atlas’s scale corpus. All 128 services change their price predicate and the layout of a calculation. Sixty-four also change the field used to decode quantity. Additional files move ownership, remove a function, change a timer, change a top-level parameter and function together, edit a comment, add a script and introduce a grammar error. [Frozen tasks and budgets](protocol.json) · [Generator](generator.py)

```sh
python3 examples/change_navigator/generator.py --repo /tmp/atlas-wide-review-app
./qatlas bundle --repo /tmp/atlas-wide-review-app --base HEAD~ --head HEAD \
  --out /tmp/atlas-wide-review
```

For an archived assignment, select **Archive pricing** and **Retired curves**. Both `.old.retire` and `.desk.context` belonged to that scope on the base revision. Only the former was removed. The latter moved to **Live pricing** and **Active curves**. For a source change, enter `startup/clock.q`. Its two links show the timer changing from 1000 to 250 milliseconds. Filtering to **RDB**, **Validate trades** and **q syntax** finds 128 price predicate changes across four pages. Enter `ops/unchecked.q` to inspect a malformed head source and the uncertain function record.

Before the navigator, three Firefox sessions returned no head-Explorer search matches for the retired symbol, old process, old capability or uncertain symbol. Searching the clock path found its head script. The full review did contain the removal and timer change and had 324 function investigations with no filter controls. These are automated task outcomes observed in a browser. Participant review times remain unmeasured. [Preserved baseline](baseline.json)

```sh
unshare -Urn sh -c 'ip link set lo up && python3 examples/change_navigator/measure.py --work /tmp/atlas-wide-qualification'
```

The qualification builds the same bundle with an empty then populated parse cache three times. It checks file hashes, all expected cohorts, the maximum displayed row count and five actual source links in each of three fresh Firefox sessions. The recorded interaction times include WebDriver input and browser rendering on the test workstation. [Firefox driver](verify.py)


## Measured run

The two revisions each contain 1,030 q files. The review produced 324 changed-function records across a change touching 326 q files. The navigator returned 329 rows, including 193 q-syntax changes, 128 layout changes, one ownership change, two definition records, three top-level records and two file records. One definition was removed, and the other had an unreadable syntax tree on the head revision. The 128 matching RDB predicate changes occupied four pages. [Frozen classifications and source assertions](verify.py)

On an Intel Core Ultra 7 155H workstation running Fedora 45 and Firefox 160, the median empty-cache build took 7.30 seconds and the warm-cache build took 1.23 seconds. All ten output files were byte-identical across the six builds. Their combined size was 18,563,020 bytes, compared with 17,785,915 bytes in the earlier baseline bundle. The interval between those two commits also contains other Atlas changes. Peak build memory was 107,100 KiB. [Build samples and artifact hashes](qualification.json)

Three Firefox sessions with private loopback rendered at most 40 results at a time. Across 51 filter operations, the median elapsed time was 81 ms. The 15 direct source jumps took a median 48 ms and matched the selected revision, path, blob, line, UTF-8 byte column and selected character. Back restored the assigned scope and page. A separate two-path control verified the possible-move links in both directions. A fourth session compared every byte of the selected source lines with Git, including both forms of the changed price predicate. [Browser samples and source receipts](qualification.json)

The implementation archive passed all 324 repository tests with networking disabled. [Test command and result](qualification.json)
