# Follow a returned q value into its caller

A function can return a dictionary whose key names stay stable while the calculation behind a value changes. Open the changed function’s **Returned dictionary keys and possible caller uses** panel. Each key links to the symbol at the return site and the expression in the corresponding value position. **Possible caller lookup** links to the application assigned to a local and the first index used later. Both the change review and the explorer expose these links.

In the public order-book repair, the returned key `book` has the local expression `book` in the first position of a four-key dictionary on line 59. The unchanged caller assigns the possible result to `res` at line 68. Its first literal lookup of `book` occurs inside the condition at line 70. Two later uses occur on lines 73 and 75. The reviewer can open each position in the committed source. The public case contributed Git source evidence. The qualification used Atlas commit `460d7cd`. [Return site](https://github.com/submartingle/orderbook-sim-q/blob/fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41/refactor-claude-2026-05/ob_mosim.q#L59) · [Caller assignment and use](https://github.com/submartingle/orderbook-sim-q/blob/fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41/refactor-claude-2026-05/ob_mosim.q#L68) · [Offline Firefox results](public.json)

## Read a change

When both revisions contain one supported literal dictionary return, the review compares key order, keys added or removed, and changes in each directly returned value expression. If a value expression names a local, a change earlier in the calculation can affect that local while leaving its return expression unchanged. A key present only in the base can leave an unchanged caller indexing a name that is absent at the new return site. The report keeps each return’s source coordinates alongside that possibility.

The synthetic fixture renamed `book` to `price` while leaving the original lookup spelling intact. Native q 4.1 returned a null long for that missing key. With duplicate symbols, it preserved both entries and returned the first matching value on this input. Unequal key/value lengths produced a length error. Looking up the symbol-keyed dictionary with a numeric argument produced a type error. A guarded path returned a scalar null on one input and a dictionary on another. KX documents duplicate-key operations as undefined, so the recorded first match gives no portable rule for another dictionary. [KX dictionary semantics](https://github.com/KxSystems/docs/blob/2bb6037febe577d517ffef680c42b74374a8a2ef/docs/basics/dictsandtables.md#L57) · [q source](fixture.q) · [Native checks](observe.q) · [Captured values and q version](native.json)

## Scope of the source analysis

- A directly returned dyadic `!` with a literal vector of simple symbol keys and a matching positional expression or supported literal vector can supply unique field mappings. Computed or duplicate keys and unmatched value lists carry a reason. Alternative types and branches are visible when the same function also contains this return form.
- Direct final expressions, explicit returns, early returns inside control expressions, and the value branches of a terminal odd-argument `$[...]` have separate positions. A stage in the middle of a function or a dictionary literal inside a nested lambda supplies no outer return contract. General aliases, computed construction, indirect function returns, branch feasibility and exception paths require other evidence.
- Atlas follows a named, direct bracket application assigned to a local and a later first index of that local. Bracket and unary symbol syntax are supported. A second index selects something inside the first value and supplies no further field mapping. Numeric or variable first indices remain explicit. A write in the same statement, indexed modification or conditional reassignment invalidates the old local origin. A later direct assignment can establish a different possible source.
- Candidate functions retain file and process scope. Explicit argument holes, applied locals, unknown external or data bindings, a known projection, a reassigned function or an argument count that differs from the candidate lambda’s rank prevent a field match. Compatible same-name definitions remain individual candidates. Execution, actual load order, IPC delivery and downstream propagation each require independent evidence.
- Per function, the output limits are 128 fields per literal site, 32 return sites, 128 caller lookups and 128 incoming caller uses. Each lookup allows up to 32 candidate definitions. Reasons or omission counts accompany the relevant result. Changed key lists are computed only for a complete single-site mapping on both revisions.

In the review JSON a definition’s `return_keys.sites` contains its source alternatives. Each mapped member carries a `key_site`, a `value_site` and its expression. `result_lookups` belongs to the caller. `return_key_consumers` is the reverse view for a possible producer. Positions use one-based lines and UTF-8 byte columns with exclusive ends. The change’s `return_key_changes` records the single-site comparison. [Frozen R1–R10 questions](protocol.json) · [Regression checks](../../tests/test_return_keys.py)

## Reproduce

The static tests use the normal offline q grammar. The optional native command uses a separately supplied licensed q executable. To reproduce the public check, stage the two Git revisions, the offline Atlas indexing tools and Firefox. The browser runs in a private network namespace with only loopback enabled.

```sh
python3 -m unittest discover -s tests -p test_return_keys.py -v
python3 examples/return_keys/check.py --q q
unshare -Urn sh -c 'ip link set lo up && exec python3 examples/return_keys/check.py --public "$1"' \
  sh /staged/orderbook-sim-q.git
```
