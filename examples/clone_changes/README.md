# Which sibling should I inspect after this q code changes?

TorQ's write-down database and ticker-log replayer once used the same q statements to set partition attributes, log completion and run garbage collection. A WDB end-of-day fix changed only the write-down database. A head-only search no longer returned that shared block. The two-revision review retained the original WDB source and the surviving replayer copy, giving the reviewer a specific sibling to inspect. Its intent or need for a similar change remains a human judgment. [Public fix](https://github.com/DataIntellectTech/TorQ/commit/a3badfbf3596032eb1d911121f223952327dbdd2) · [Replayer in the head revision](https://github.com/DataIntellectTech/TorQ/blob/a3badfbf3596032eb1d911121f223952327dbdd2/code/processes/tickerlogreplay.q#L326-L331)

| At the same Git change | What the source establishes |
| --- | --- |
| WDB before the fix | The attribute-setting statement and adjacent operations appear at lines 277–281. [Base WDB source](https://github.com/DataIntellectTech/TorQ/blob/fd1004c59f006bf2a13c6bdd71b3a2fa18b050c8/code/processes/wdb.q#L277-L281) |
| WDB after the fix | The new code contains separate branches and a local lambda. The report cites the complete new `.wdb.merge` body. It leaves exact statement correspondence unresolved. A reviewer can inspect the conditional path around lines 285–293. [Head WDB source](https://github.com/DataIntellectTech/TorQ/blob/a3badfbf3596032eb1d911121f223952327dbdd2/code/processes/wdb.q#L257-L294) |
| Replay after the fix | The complete ticker-log replay Git blob is unchanged. The two overlapping three-statement windows identify the original four-statement run. The standalone maximal-block search found the attribute-setting run in the base and zero corresponding groups in the head. [Machine-readable observations](recorded/public.json) |
| A separate coordinated DQE change | Both the write-down engine and end-of-day handler replaced their server lookup and retained their shared calculation. Unique surrounding source anchors allow one **edited together** group to show the new shared syntax. [Public DQE commit](https://github.com/DataIntellectTech/TorQ/commit/2d09f34aac48ce33f9a9e026ae8e36759902ce98) |

The asymmetric example was the first qualifying change in 366 examined first-parent transitions, starting at `e901a32`. The initial 100 transitions had none under the registered predicate. This search measured whether the source predicate could locate a worked example. Human triage remains unmeasured. [Questions fixed before measurement](questions.md) · [Search boundaries](public-search.md) · [Commit-by-commit scan](public-transitions.tsv)

## Try the synthetic review offline

A front-office fee rate changes, a back-office copy stays untouched, operations edits its own rate, an archive file disappears, and a rebate calculation now matches the new front-office expression. Two longer calculation wrappers also shared a three-statement block. Only the front-office block changes. Its before/after ranges are unambiguous and the back-office copy moved down one line without changing its expression. The fixture also contains same-name bindings in two files and a rebound definition. [Open the ordinary change review](recorded/synthetic.html#clone-changes)

```sh
python3 examples/clone_changes/fixture.py /tmp/atlas-clone-app
./qatlas bundle --repo /tmp/atlas-clone-app --base HEAD~1 --head HEAD \
  --base-junit examples/clone_changes/recorded/base.xml \
  --head-junit examples/clone_changes/recorded/head.xml --out /tmp/atlas-clone-bundle
```

In `review.html`, find `.front.calc`, follow **Inspect matching source**, then open `.back.calc` at its head location. It is line 3, byte column 28. The base front-office calculation is line 2, byte column 31. The local Firefox check followed both links and used Back between them. [Browser check](check_navigation.py)

Two genuine native q assertions ran in each fixture revision. At input 2, the front-office fee changed from 51 to 53 and the back-office fee stayed 51. The authored capability supplies a test suggestion. The attached JUnit files contain verdicts and supply no function hits. Unit tests separately exercise file-attributed, name-only, dirty-revision and rebound hit records. [Native readings](recorded/readings.json) · [Native harness](native.py) · [Attribution and bound tests](../../tests/test_clone_changes.py)

For fresh native readings, use `python3 examples/clone_changes/native.py --repo /tmp/atlas-clone-app --q /path/to/q --out /tmp/new-fee-readings`. The harness stages the exact two synthetic q files from Git and executes only those files with the pinned revision IDs. Reading the saved review and building a new bundle require no q runtime.

## Reproduce the public and scale checks

Run `python3 examples/clone_changes/public.py --repo /staged/TorQ --cache /tmp/atlas-clone-cache.sqlite` with the full public Git history. It reruns both standalone block searches and the two-revision comparisons. The optional history search accepts `--skip` and `--count`; the two recorded slices were 0/100 and 100/430. [Search program](search_history.py)

On the 1,024-file synthetic repository, three interleaved cold/warm pairs per build gave median cold review times of 5.257 s at parent `655ef97` and 5.218 s with the comparison at `bc001ff`. Warm medians were 0.376 s and 0.379 s respectively. Two groups added 46,178 bytes to the review JSON, from 1,666,193 to 1,712,371 bytes. The parse cache grew by 32,768 bytes. Maximum measured RSS was 57,172 KiB for the parent and 56,784 KiB for the detector. Each build produced identical output hashes across all six of its runs. These measurements concern machine costs on the recorded host. [Timing receipt](performance.json) · [Measurement driver](bench.py) · [Corpus](../scale_corpus/README.md)
