# Check the function index against q's own parser

Run this on a project before relying on its map. q reads the committed text of every q file, and the check lists where Atlas's index of named functions and their references differs.

```sh
python3 examples/native_index/check.py --repo /path/to/project --ref HEAD --native-q q --output native-index.json
```

Add `--strict` to exit with status 1 when a definition or reference is missing. The command needs a licensed q and the Atlas parser toolchain. It reads committed Git blobs into a temporary directory under numbered names and never loads or evaluates them.

## What q supplies

The [oracle](oracle.q) groups each script into statements with `.Q.ld`, the function q's loader uses, and passes each statement to `parse`. A top-level name assigned a lambda literal is one row. `value` of the compiled lambda lists the globals it references, and the oracle adds those of the lambdas nested inside it. The oracle tracks the namespace through `\d` and through `system "d .name"`. It binds a name in the namespace current at that point of the statement and qualifies the lambda's globals in the namespace the statement started in, because q parses a whole statement before it runs any of it.

A statement that begins with `/`, with another system command, or with a language prefix such as `k)` contributes no row. A file with a statement q cannot parse is counted and left out of the comparison. So is a file Atlas withheld.

## What is compared

| Result | Meaning |
| --- | --- |
| `lambda q binds, absent from the index` | q binds a name to a lambda and Atlas has no definition for it in that file. A name defined more than once in the file is excluded, because Atlas reports those separately. |
| `indexed definition q does not bind` | Atlas indexes a function under a name q does not bind there. A wrong namespace appears as this row together with the one above. |
| `indexed function q references, no fact` | The lambda's globals include a function indexed somewhere in the repository, and the Atlas definition has no fact that names it. |
| `indexed projection or other callable` | Atlas also indexes a named projection such as `twice:pair[2;]`. q stores a projection, so the oracle has no lambda row. |
| `application q holds as query data` | Atlas reports a function applied inside a qSQL template. q compiles the template to a parse tree, so the name is data to the compiled lambda. |
| `definition inside a longer statement` | q reports the first line of the statement. An indented definition continues the statement above it. Atlas reports the line of the name. |

The first three rows are disagreements to investigate. The last three are explained differences of scope.

## Recorded results

Native q 4.1 (2026.05.01) read the public revisions below. The baseline column is the same check on Atlas commit `ddcca74`.

| Corpus | Functions compared | References to indexed functions | Disagreements, baseline | Disagreements, current |
| --- | ---: | ---: | ---: | ---: |
| [TorQ](https://github.com/DataIntellectTech/TorQ) `629c9330` | 1,160 | 1,256 | 57 | 2 |
| [TorQ Finance Starter Pack](https://github.com/DataIntellectTech/TorQ-Finance-Starter-Pack) `50fcd5ad` | 29 | 14 | 0 | 0 |
| [KX kdb](https://github.com/KxSystems/kdb) `1daebf73` | 145 | 122 | 11 | 0 |
| [KX kdb-tick](https://github.com/KxSystems/kdb-tick) `85c08ff1` | 14 | 9 | 1 | 0 |
| [resQ](https://github.com/Piohrun/resq) 2.4.1 `db6bdf7e` | 1,495 | 2,728 | 320 | 0 |

The baseline disagreements came from five source forms. Each is read as q reads it now.

- A lambda applied where it is written, protected with `@[{..};x;handler]` or `.[{..};args;handler]`, or completed by an iterator after a bracket projection contributed nothing from its body. A stored or passed lambda contributed only a nested-scope gap. Its body now also lists what it reaches, with that qualifier.
- `system "d .name"` was not read as a namespace switch, so every later function in the file carried a root-namespace name.
- A compound assignment to a name the function does not assign with a plain colon, such as `trade,:rows`, amends the global. It produced no write.
- `reset:init:{...}` binds two names. Neither was indexed.
- The grammar reads `0:.ns.f x` as the atom `0:.` and the name `ns.f`. The name lost its leading dot.

The two remaining TorQ rows are `@[getserverids;servertype;handler]` in `code/processes/gateway.q`. The first argument is a name. The same syntax amends a list, so the site stays an unresolved indirect operation, and the function is defined in another file under an unqualified name.

[Counts and every remaining difference](recorded/public.json)

## The fixture

[fixture.q](fixture.q) holds one case of each form above and of the namespace rules. q's rows for it are [recorded](recorded/fixture.json) with the digest of the fixture, and the unit test `tests/test_native_index.py` compares the index with them without a q runtime. To record them again after changing the fixture, run the oracle on it and replace the rows and the digest.

```sh
printf '%s\n' "$PWD/examples/native_index/fixture.q" > /tmp/files.txt
q examples/native_index/oracle.q /tmp/files.txt /tmp/rows.jsonl -q
```

## Limits

The check covers names bound to lambda literals at the top level of a script and references to functions indexed in the same repository. It does not compare reads of data globals, table and column facts, projections, views, definitions under a conditional, or code that a runtime `value`, `eval` or loader creates. A reference inside a qSQL template is outside what the compiled lambda exposes. Agreement here establishes that these names and references match q's reading of the text. Which definition is live in a running process depends on load order and runtime rebinding.
