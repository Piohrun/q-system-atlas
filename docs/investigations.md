# Follow a changed writer through a review

In a bundle, open a changed function in **Change review** and look for **Follow this change**. You can also start in the Explorer. A changed function has an **Investigate this change** link. An affected head table lists the changed writer candidates that the impact search recognized. Each route points back to the selected path-qualified definition.

In the synthetic system demo, open **Tables → trade → .desk.reprice**.

1. **Changed source** opens the base or head definition in the local source browser. The head assigns the update to a named table. The return value still reports two rows.
2. **Possible downstream effects** links `trade.px` to the actual expression in `.risk.exposure`. Inspect the highlighted line in the Explorer to see how `px` contributes to exposure. The link names the declared intraday process. For a relative table name, the two sites still require the same invocation-time dataset.
3. **Tests with attributed hits** opens the head or base verdict and the corresponding assertion file. In this example the test asserts `n musteq 2`. The recorded scenario alongside the change shows stored prices changing from 10 and 20 to 20 and 40. The assertion explains why the verdict stayed green.
4. **Recorded execution** links to the exact recorded span for `.desk.reprice` on `book-1` in the buffered-pipe replay. Its implementation path and line were declared by the harness and verified against the head file. The original trace with matching topic names supplies no equivalent binding-level span.
5. **Declared ownership and walkthroughs** opens the maintained capability entry or an authored tour at the step for this function. **Open questions at this binding**, when present, links to each unresolved head source expression and describes the observation needed to investigate it.

The investigation uses the same immutable Git revisions, impact groups, recorded test attribution and trace validation as the underlying views. It links replay spans only where the exact function, committed file, verified digest and declaration line agree. A recorded write links only when its declared statement identifies a unique source-matched operation. An absent link leaves the execution question open. A test-file link can lead to several assertions when the artifact identifies only the file. Each evidence category shows at most six distinct links and reports when more are available. The standalone review continues to embed its source and evidence for use as a single file.

A table spelling can identify separate data in an intraday and a historical process. The Explorer opens a table within the writer's or reader's declared process. If the spelling has several scopes, its overview offers each process or unassigned file separately. Each view lists its own source sites, changed writers and any service or storage label declared for that process in the manifest. A shared file appears in each applicable process. Deployments can verify their actual live bindings independently.

A two-process fixture changed the intraday writer of `.feed.book.mark`. The impact search found the live reader and the shared function's live instance. Firefox opened the archive table view with its archive reader and no changed writer, then the live view with its changed writer and the direct link back to the source review. [Scoped table regression](../tests/test_table_scopes.py)

## Questions examined against the feasibility plan

The original feasibility assessment asks whether an engineer can move from a change to a process, table, test or replay, then identify an unresolved dependency. Inspection of the existing review and Explorer exposed three concrete boundaries.

| On-call question | What the existing views supplied | Current result |
| --- | --- | --- |
| A named table write changed. Which reader, assertion, replay and owner should I inspect? | The Explorer had static table sites and an authored tour. The review had observed state and test verdicts. The selected change had no direct links to the head reader's line, the assertion file or a matching span in another replay. | The per-change route connects these specific sites, with paths, revision sides and evidence labels. |
| Is this static write the one observed by an RDB? | Runtime captures can contain a topic and process marker without an implementation anchor. Several functions or processes can use the same spelling. | The route requires an exact declared implementation or validated write-statement location. Unanchored markers remain in their replay. An actual process identity and attributable marker may require further collection. |
| Is the guide still correct after moving the writer or changing a capability's owner? | The Explorer exposes declared ownership and resolves tours at the selected head. An unresolved tour anchor remains visible. A head guide alone cannot show who last verified the ownership or estimate repair effort. | The upkeep exercise measures a paired before/after repair on known source. Claims about ongoing maintenance cost require participating engineers. [Upkeep exercise](../examples/pilot/upkeep.md) |

The separate participant protocol measures whether these tasks become faster while preserving correctness. Link and browser checks establish which paths an engineer can follow. They supply no estimate of comprehension time. [Comprehension pilot](../examples/pilot/README.md) · [Acceptance record](acceptance.md)

In a network-disabled Firefox run, both a 1,250-pixel viewport and a 390-pixel viewport followed the table-to-writer link, opened the focused downstream q line, inspected `n musteq 2`, landed on the target replay span, opened the selected head source and reached the capability owner and authored walkthrough step. The pages fit both viewport widths and loaded local resources.
