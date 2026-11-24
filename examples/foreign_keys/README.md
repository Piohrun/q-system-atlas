# Check which table supplied a dotted q field in one run

An intraday process calls `.fk.desk[]` twice using the same q code. Both calls read `trader.desk` from `.fk.rows`. The column initially references `fkPeopleA`. A later setup step re-enumerates it against `fkPeopleB`. Atlas can show which table and column supplied matching values for the rows checked in each call. The source report by itself identifies the possible base column `trader`. [Synthetic application](app.q) · [Frozen observation conditions](conditions.json)

```sh
python3 examples/foreign_keys/replay.py --repo /tmp/atlas-lookup-app
./qatlas lineage .fk.desk --repo /tmp/atlas-lookup-app \
  --lookup-observation examples/foreign_keys/recorded/synthetic-intraday.json \
  --lookup-observation examples/foreign_keys/recorded/synthetic-restart.json
```

The first call agrees with the desk values reached by looking up the two keys in `fkPeopleA.id`. The second agrees with both lookups in `fkPeopleB.id`. A restarted q process independently uses `fkPeopleA`. Searching `fkPeopleB.desk` selects the agreeing window that reached that remote field. Add `--format html` for a standalone page, or `--format json` for the precise source location, both schema digests, ordered hops and typed comparison counts. The input files and Git checkout are sufficient for all three formats. [Recorded first process](recorded/synthetic-intraday.json) · [Recorded restart](recorded/synthetic-restart.json)

| Original question | Recorded result on q 4.1 |
| --- | --- |
| Did the same query read a different remote desk after re-enumeration? | The application returned `fx credit` first, then `rates equity`. Both rows agreed with the independent lookup in each window. |
| Did a second hop follow the rebind? | The original path used `fkPeopleA.area → fkAreaEast.region` and returned SE, NE. The second used `fkPeopleB.area → fkAreaWest.region` and returned NW, SW. |
| Is every dotted selector a foreign key? | The timestamp expression `ts.minute` succeeded with no foreign-key entry. The ordinary `qty` projection also supplies no remote table. `trader.missing` failed in q. |
| What happens if state changes while the collector is working? | Re-enumerating the column inside one window changed the reported schema and withheld its result. Changing one target value with identical schema left one of two values equal. Atlas withheld that remote field as well. |
| Do empty samples or null keys establish the path? | A zero-row query and a query with a null foreign key each withheld the remote field. |

[Independent application results](recorded/control.json) · [Additional rejection checks](../../tests/test_lookup_observations.py)

## What the probe measures

The included fixture explicitly loads the application in a disposable q process. The collector captures `meta`, `fkeys` and the key names of an allowlisted set of in-memory tables. It follows the foreign-key metadata and looks up the selected business keys in each keyed table using explicit key-column searches. It then invokes the original function once. The collector compares the returned vector with the independent lookup for the first 16 rows or all rows when fewer exist. It records the number of rows, native vector types and elementwise equality count. No application row values are carried in the lookup capture. A separate execution of the synthetic application records the expected business results for the experiment. [Native probe](probe.q) · [KX fkeys](https://code.kx.com/q/ref/fkeys/) · [KX meta](https://code.kx.com/q/ref/meta/)

Each capture identifies one run and q instance. The before, query and after records carry the same run ID, process role, instance identifier, function and window number. Each records a UTC timestamp and the digest of the loaded lambda text. The archived capture includes content-addressed before and after schemas. Atlas checks the full revision, source-file and collector digests, the matching lambda body, the declared process scope and the exact selector byte position in the Git blob. It requires consistent `meta` and `fkeys`, a captured single-key remote table at every hop and a captured terminal field with the expected native vector type. The result cites the source and one observation window. Static field walks and OpenLineage use their existing source evidence.

This version accommodates a named zero-argument function whose complete body directly returns one aliased template `select` projection from a fully qualified input table. Grouping, filtering, ordering, arbitrary q calls and multi-key remote tables can change row correspondence and are outside this observation contract. A matching sample describes the rows checked. A schema change outside the capture window, other processes, or a later call can yield a different answer. The collector supplies the runtime identity and timestamps. The checks verify internal consistency and revision alignment; the capture producer remains the source of those observations.

To make a fresh recording with an installed licensed q, use new directories. This command creates two q process captures and a separate control run.

```sh
python3 examples/foreign_keys/replay.py --repo /tmp/atlas-lookup-fresh \
  --native-q /path/to/q --out /tmp/atlas-lookup-evidence
python3 examples/foreign_keys/check.py
python3 -m unittest discover -s tests -p test_lookup_observations.py
```
