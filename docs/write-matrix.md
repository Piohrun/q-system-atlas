# Which table could this q expression write?

The two q expressions below can affect different tables.

```q
update v:v+1 from .wm.target
update v:v+1 from `.wm.target
```
 With the bare variable, q can return an updated table value and leave the named table unchanged. If that variable holds a symbol, q can write the table named by the symbol. With the fully qualified symbol literal, the expression identifies the table it would write if execution reaches the update and succeeds.

Atlas got 21 of 22 labelled source sites right on the first run. It incorrectly identified a write to `.wm.target` in a functional delete whose fourth argument was the literal general list `()`. Native q raised `type` and the business tables stayed unchanged. After the correction, both Atlas's source facts and its lineage report agree on all 22 sites. They identify eight possible qualified targets and zero incorrect named targets on this corpus. [First result](../examples/write_matrix/recorded/first-source.json) · [Corrected result](../examples/write_matrix/recorded/final-source.json)

## Source and execution

The 22 labelled q functions contain one mutation expression each. The initial 21 cases were committed in `2bc7a0d`. A native syntax check corrected two intended row deletes to use an empty symbol vector and supplied a separate invalid-specification control. The final source and labels were committed together in `879d10a` before the first Atlas run. The verifier checks both files by SHA-256. [q source](../examples/write_matrix/queries.q) · [Frozen source labels](../examples/write_matrix/source-labels.json)

The 32 native trials each start a fresh q process. The oracle compares six business inputs before and after each trial, together with the q type and value returned or the trapped q error. A qualified target can be apparent in a function that was never called or a conditional body that did not run. Among the three control-flow trials only the true guard changed the table. The open-coded global alias trials switch its value from a table to a symbol while keeping the function unchanged. [Expected native outcomes](../examples/write_matrix/native_cases.py) · [Captured states and returns](../examples/write_matrix/recorded/native.json)

| Construct | Source sites | Qualified targets | False targets | Uncertain targets | Native trials | Changed state | q errors |
|---|---:|---:|---:|---:|---:|---:|---:|
| Template update | 6 | 1 | 0 | 4 | 9 | 5 | 0 |
| Template delete | 4 | 1 | 0 | 2 | 6 | 3 | 0 |
| Functional update | 2 | 1 | 0 | 1 | 3 | 2 | 0 |
| Functional delete | 3 | 1 | 0 | 1 | 4 | 2 | 1 |
| Control flow | 2 | 2 | 0 | 0 | 3 | 1 | 0 |
| Insert | 2 | 1 | 0 | 1 | 3 | 2 | 1 |
| Upsert | 2 | 1 | 0 | 1 | 3 | 2 | 0 |
| As-of join | 1 | 0 | 0 | 1 | 1 | 1 | 0 |
| **All** | **22** | **8** | **0** | **11** | **32** | **18** | **2** |

The remaining three source sites are two table-value expressions and the invalid delete. The uncertain column includes runtime bindings, an unqualified symbol whose namespace depends on invocation and an as-of join whose in-place behaviour depends on the q version. On the tested q version the named left join operand changed. The two trapped errors occurred for an insert receiving a table value and the invalid functional delete.

## Functional qSQL boundaries

The fourth argument of a functional row delete can be an empty **symbol vector**. A general list, an empty dictionary with general-list keys and an empty dictionary with symbol keys are different q values. The shape of the grouping argument matters as well. The supplementary experiment checks 88 fixed expressions against an in-memory table with three rows. It compares both source-analysis outputs with native outcomes. These controls were designed after the first discrepancy. [Expressions and verifier](../examples/write_matrix/boundaries.py) · [Native control results](../examples/write_matrix/recorded/functional-boundaries.json) · [KX functional qSQL](https://code.kx.com/q/basics/funsql/)

| Cases | Native outcome | Atlas interpretation |
|---:|---|---|
| 40 | `type` with unchanged business state | The literal general list as a write or grouping specification, and the literal `()!()` update dictionary, identify an invalid form. |
| 28 | Ordinary updates or row deletes succeeded | Passing a table value returned a value. Passing the table-name symbol changed the named table on the supplied data. |
| 8 | Empty symbol-keyed updates succeeded and left the table unchanged | The update dictionary contains zero column assignments. |
| 4 | `rank` with unchanged business state | A literal empty symbol-keyed grouping dictionary with a value-update dictionary remains an unverified write. |
| 8 | Ordinary or grouped selects succeeded | The source describes reads. Empty projection forms can be valid for select. |

After the initial general-list correction, the first 72 supplementary controls still exposed 12 named write claims on erroring expressions. Their exact q source is retained. The corrected rules withhold a named write on all 44 erroring controls and all eight zero-column updates. Of the 28 ordinary successes, 14 selected the named table. [Intermediate discrepancies](../examples/write_matrix/recorded/first-boundary-discrepancies.json)

## Repeat the experiment

From the repository root, the default command reanalyzes the frozen Git fixture, checks the recorded native results and fails on a classification mismatch. It uses Atlas's ordinary Git and parser prerequisites.

```sh
python examples/write_matrix/check.py
```

To collect fresh native evidence, supply a local licensed q executable and a new output directory.

```sh
python examples/write_matrix/check.py --native-q q --out /tmp/atlas-write-evidence
```

The retained capture used q 4.1 dated 2026.05.01. Two complete native captures produced byte-identical outcome ledgers. Only the fixed synthetic q expressions in the verifier are executed. The controlled check covers in-memory inputs on this version. Computed specifications, application-defined callbacks, storage effects, concurrent writers and other q versions require their own evidence. A named source operand by itself cannot establish that a production run reached an expression, matched any rows, passed type checks or changed a value.
