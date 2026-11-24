# Follow a q file operand

A writer can use `insert` on a q file handle. A reader can use `get` on the same spelling. Atlas shows the operation, source line, process scope and literal or computed handle. Inspect the process working directory, mounted filesystem and a fresh reader's results before attributing a table dependency to the two processes.

In an Atlas checkout containing this example, run:

```sh
./qatlas lineage --repo . --ref HEAD '.disk.flat'
./qatlas lineage --repo . --ref HEAD '`:book' --format html > book.html
./qatlas deployment --repo . --ref HEAD --format json > deployment.json
```

The lineage target accepts an exact q file operand or an owning function. The deployment view shows file sites beside authored table and IPC declarations. Its `--process` filter applies the committed source-to-process mapping. Filters for an authored service, storage name, table binding or peer select declarations associated with that identity. An absolute path alone cannot identify a shared filesystem. [Source fixture](sites.q) · [Deployment filters](../../docs/deployment.md)

## What the independent reader observed

The experiment ran the checked-in synthetic functions on native q 4.1 for Linux dated 2026.05.01. Each capture used new temporary directories. After the writer exited, a fresh q process opened the files without loading any writer definitions. Two complete captures gave identical JSON bytes. Fresh native q starts required this host's license daemon. The Atlas lineage and deployment commands ran with networking disabled. [Native results and persisted file digests](observed.json)

| Writer input | Independent check |
| --- | --- |
| A table literal sent to `set`, followed by `upsert` and `insert` | The single regular file `book` reopened as a table with values 2, 4, 6 and 9. |
| The same operations on `tree/`, with `insert` using `tree` | The writer created `tree/.d` and `tree/v`. Reading either directory spelling returned the same four rows. |
| A numeric vector sent to `set`, then `upsert` and `insert` | The file reopened as a long vector with values 2, 4, 6 and 9. A separate file reopened as the scalar 41. |
| A named in-memory table and a table supplied by value | The named table grew to three rows. The value call returned four rows and left the named table at three. A new process could not look up that in-memory binding. |
| Text and byte writes through `0:` and `1:` | `read0` returned the two original lines. `read1` returned the expected bytes. `get` on the plain text file raised an error. |
| Template `select`, `exec`, functional `?` and a `select` over `get` | A fresh query reader returned the expected table rows or long vector. The source report can show candidate column `v` while the physical dataset remains unknown. |
| An incompatible append, a keyed table and plain symbol columns supplied to directory-form `set`, `insert` on a missing file, and three template/functional qSQL mutations on the two file forms | All seven calls failed. The reader and a complete file-inventory comparison verified the same persisted bytes. An `upsert` supplied a table literal at another absent path and created a table there. |
| A second working directory used the same relative spelling `book` | Initially the object was absent. The second writer stored 123. Its fresh reader returned 123 and the first directory kept its original bytes. |

Run the native check with a locally licensed q installation. The program executes only the included synthetic fixture, writes under a fresh temporary directory and prints JSON.

```sh
python3 examples/disk_storage/check.py --q q > capture.json
cmp capture.json examples/disk_storage/observed.json
```

The analyzer records a supplied table literal and the directory form of a write when visible in source. It leaves persisted type, existing layout, runtime errors and physical identity open. A computed `hsym` operand remains unresolved. An ordinary argument to `upsert` can hold a table value, a named binding or a file handle. Compressed file specifications, partition helpers, symlinks, mount mappings and concurrent writers need separate evidence. [KX get and set](https://code.kx.com/q/ref/get/) · [KX upsert](https://code.kx.com/q/ref/upsert/) · [KX insert](https://code.kx.com/q/ref/insert/)

## A public timed write

The pinned KX samples tree contains a timed upsert at `taq/daily.q:9:4`. An offline lineage query for the literal q operand reported the source blob `57dbeb4ffdc82a50287f67449a6a257d17153717`, a relative directory-form handle and the timed-expression phase. It could not establish which directory the application used or whether a particular run succeeded. In the separate synthetic native fixture a repeat variable of 2 produced two persisted rows, and a literal zero repetitions produced no file. The underlying startup diagnostic still flags execution count and side effects for review. [KX samples source, line 9](https://github.com/KxSystems/kdb/blob/1daebf73349199b1318649fc2c5656cab2b4a7f2/taq/daily.q#L9) · [Native timing fixture](timed.q)
