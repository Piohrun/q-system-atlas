# Which fields does a q query produce?

A reviewer following a field needs the name and shape that q actually returns. The 566-case experiment compares Atlas's projected names, group names and recognized name collisions to native q's lowering of each synthetic template into functional qSQL. Each case gets its own source file in a deterministic temporary Git repository. A rejected expression cannot prevent another case from being inspected.

| Template | Initial cases | Exact matches on candidate acdda8c | Exact matches after repair | Additional combinations matched after repair |
| --- | ---: | ---: | ---: | ---: |
| Select | 151 | 60 | 151 | 97/97 |
| Exec | 146 | 52 | 146 | 13/13 |
| Update | 146 | 70 | 146 | 13/13 |

The initial set includes repeated aliases, names that already end in digits, implicit primitive and named function outputs, qualified names, virtual row indices and named/unnamed exec projections. Both a missing name and an incorrect name count as a mismatch. The additional cases vary the operand and operator, casts, temporal components, indexing, list expressions and cross-clause collisions. The labels came from a native language probe. Both sets are engineering regression cases. They do not measure comprehension or field accuracy on an independent public application.

The installed q 4.1 release was 2026.05.01 on Linux. Native `parse` supplied output and group dictionary keys and detected invalid expressions. Thirteen separately executed assertions checked values and new fields on a named table, including an update spelling the same alias twice. The publicly documented collision between select and grouping names is version-sensitive. The returned dictionary for a single aliased exec differs from the result of a single unaliased exec. A repeated physical result name stays visible in projection order; its mapping to a unique field is withheld. [KX qSQL templates](https://code.kx.com/q/basics/qsql/) · [Executed assertions](../../tests/fixtures/qsql_labels.q)

```sh
python3 examples/qsql_outputs/check.py --strict
python3 examples/qsql_outputs/check.py --atlas /staged/earlier-atlas/qatlas
python3 examples/qsql_outputs/check.py --native-q /opt/approved-q/q --oracle /tmp/native-labels.json.gz --strict
```

The first two commands use recorded labels and require only the Atlas analysis toolchain. The third regenerates the native oracle in a disposable working directory before scoring. No application code is loaded into q. Dotted lookups, complex higher-order expressions, source binding and runtime schemas can still leave value dependencies unresolved even when the output name agrees. [Code and corpus generator](check.py) · [Native labels](q-4.1-labels.json.gz) · [Baseline receipt](baseline-acdda8c.json) · [Corrected 566-case receipt](regression-862c653.json)
