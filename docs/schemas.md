# Read a table declaration change

```sh
./qatlas schema --repo ./application --base HEAD~ --ref HEAD
./qatlas schema --repo ./application --ref HEAD --table .desk.book --format json
```

Review HTML includes **Table declarations** when a source literal changes. The schema command also shows declarations without a change. Each literal carries its Git blob, q function or startup scope, source position and field initializers. Atlas distinguishes key and value fields and preserves their ordinals. Each field with a recognized flat empty-vector initializer has a q type name and list type code. For example, changing ``amount:`long$()`` to ``amount:`int$()`` changes the declared type from long (7) to int (6). The native differential example separately measures type and value for a function call. [q type reference](https://code.kx.com/q/basics/datatypes/) · [Native behavior comparison](differential.md)

The type recognizer covers common built-in symbol casts of an empty list, lower-case single-letter casts, empty strings and selected literal zero-takes. A dynamic initializer or enumeration domain retains its source text and an unknown type. A directly written attribute on a recognized initializer is recorded separately. These are source descriptions of a literal. Table creation, later amendments and persistence require separate evidence.

The report distinguishes global declarations, function-local bindings and anonymous table expressions. A literal inside a recognized `if`, `while` or `$[]` arm shows the guard. A parse hole, ambiguous pair or incomplete column list withholds individual field-change claims. Multiple literals in the same scope remain individually inspectable on each side.

A three-argument function trap can return a constant table on error. For example, ``book:@[value;`book;([]amount:`long$())]`` retains the current value on successful lookup and uses the displayed schema only on the error path. Atlas records the destination and the fallback guard for supported literal forms. A dynamically rebound operator can change the expression's meaning. Native q checks confirmed that a missing name selects the fallback and an existing table with different columns passes through.
