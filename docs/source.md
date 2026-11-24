# Inspect the exact code behind a finding

Open **Change review → Changed q queries**, then select the base or head file location. The source browser opens the individual Git blob at that revision and highlights the cited line. The same navigation works from recognized test-plan locations, downstream consumers and function histories when the cited revision is included in the bundle. A standalone review retains its source excerpts.

Use **File** to open another script and **Line** to jump directly to a location. Each line number is a shareable fragment within this bundle. Earlier and later links page through long scripts. The comparison panel shows the nearest changed region, its base and head lines, and links to the other edits. Switching revision opens the first edit on the selected side; line numbers can shift between revisions. A missing file, an empty file, and a change in the final newline have separate messages.

**Find literal text in this revision** searches either all tracked q files or the selected file. It includes comments, string literals and code whose function analysis was withheld. Choose a result to open the exact line. The search is case-sensitive and counts matching lines. It displays up to 2,000 lines in pages of 40. A hit can be a spelling shared by unrelated code.

## Search from the shell

```sh
./qatlas search '.desk.reprice' --repo /path/to/project --ref HEAD --limit 20
./qatlas search 'update px:' --repo /path/to/project --ref HEAD~1 --path src/pricing.q --format json
```

The CLI needs only Python and Git. It reports the full selected commit, each matched file's Git blob ID, the one-based line and the first match's one-based UTF-8 byte column. The JSON includes the total number of matching lines, how many were omitted and each skipped path. A match limit controls output size. Its default is 50.

The source browser embeds the available text of each distinct readable q blob once across the two revisions. Both Git snapshots and the cached reports can contain application source. Tracked UTF-8 files that fail the q grammar remain readable. Symbolic links, files over 4 MiB, files with an undecodable executable prefix and files containing NUL bytes carry a reason for omission. The static comparison uses exact line text. Large replacement regions can include unchanged lines and carry an explicit notice.

## Scripts with a non-UTF-8 footer

Atlas can display a UTF-8 prefix when the first undecodable byte occurs after an unambiguous, standalone, column-zero q script terminator. The prefix includes the terminator line and its line ending. A backslash ending a multiline comment does not terminate the script. Open delimiters, an unfinished string, ambiguous command syntax, an undecodable program prefix or a NUL byte anywhere prevent this exception. A balanced, single-line `k)` assignment is eligible. Indented K continuations are withheld. Regular Git files must still meet the 4 MiB limit. [KX script syntax](https://code.kx.com/q/learn/startingkdb/language/#scripts)

Search, line references and extracted definitions cover only the available bytes. A partial-source notice identifies their exclusive byte end, the terminator line and the omitted byte count. Syntax recovery can still withhold function analysis on an otherwise readable prefix. When two partial files share a prefix and their raw blobs differ, the source browser identifies the footer change. When only one side is partial, it withholds the complete-file line comparison.

The source, search and review JSON retain the original Git blob ID or path-to-blob mapping. Each partial source records SHA-256 checksums for the complete object and the displayed prefix. Verify either against the local repository.

```sh
git cat-file blob "$blob" | sha256sum
git cat-file blob "$blob" | head -c "$parsed_bytes" | sha256sum
```


A long function can change far below its entry point. In a change review, **Follow this change → first source edit** opens the first changed region on either revision. **Compare source** lists up to six regions per side. For a one-line replacement the link marks the first differing character using its one-based UTF-8 byte column. Inserted or deleted lines have an anchor only on the side where they exist. The JSON includes all computed function regions with the corresponding blob IDs. On a large replacement that exceeds the comparison budget, Atlas gives the enclosing range and identifies that some interior lines may be identical. [Worked 4,805-line module](../examples/large_module/README.md)
