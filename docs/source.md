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

## Jump to the first changed q token

In **Follow this change → Changed source**, choose **first inserted q token**, **first removed q token** or **first changed q token**. With a pure insertion or deletion, the opposite revision offers the nearest surviving token as context. **Compare source** also includes these links. Inside a standalone review the link marks the expression in the excerpt. Inside a bundle it opens the Git blob at the first token’s one-based UTF-8 byte column.

In the public order-book recovery change, four lines of explanation precede a two-token edit to the calculation. The head link lands at line 58, column 10 on the insertion. The base link lands at line 54, column 10 on the existing call beside it. Firefox opened both from the ordinary offline bundle and the highlighted characters matched the underlying Git blobs. These locations establish where to inspect the change. Its behavior needs a separate scenario. [Base source](https://github.com/submartingle/orderbook-sim-q/blob/11a99eb4575ca1fc52407fcd6110c239edc2f1d1/refactor-claude-2026-05/ob_mosim.q#L54) · [Head source](https://github.com/submartingle/orderbook-sim-q/blob/fb5b268c7d9ab0b36d622485df7cd8ce9e0d3e41/refactor-claude-2026-05/ob_mosim.q#L58) · [Browser and limit checks](../examples/large_module/token-navigation.json)

Atlas compares the concrete syntax of a named function’s right-hand side, including parameters, operators, punctuation and literal bytes. It avoids a second parser pass for identical indexed syntax. When the fingerprints differ, the same local q grammar reparses each excerpt and must reproduce its indexed fingerprint. Atlas aligns token kinds and spellings, ignoring grammar-recognized comments and spacing. Names and strings each count as one token. The first changed run has an exclusive end byte column. When the parser finds a structural change with the same token sequence, Atlas reports that distinction and retains the text comparison. A change to resolution in another file can also leave a function’s own syntax unchanged.

The review JSON keeps the blob IDs and textual regions in `source_edits`. Its `executable` record distinguishes changed tokens on a side from `base_context` or `head_context` on the other side. An entire added or removed definition has its binding position. Comparison handles up to 64 changed pairs and 1 MiB of combined source per review, 256 KiB and 65,536 tokens per function, and 250,000 alignment cells after trimming a shared prefix and suffix. When a bound or verification check prevents a token comparison, the reason accompanies the source links.

**Compare source** lists up to six textual regions per side, including comment changes. For a single-line replacement the link marks the first differing character. A pure line insertion or deletion has a textual anchor on its own side. The JSON retains all computed textual regions. Large line replacements can include unchanged interior lines and carry a notice. [Worked 4,805-line module](../examples/large_module/README.md)

## Scripts with a non-UTF-8 footer

Atlas can display a UTF-8 prefix when the first undecodable byte occurs after an unambiguous, standalone, column-zero q script terminator. The prefix includes the terminator line and its line ending. A backslash ending a multiline comment does not terminate the script. Open delimiters, an unfinished string, ambiguous command syntax, an undecodable program prefix or a NUL byte anywhere prevent this exception. A balanced, single-line `k)` assignment is eligible. Indented K continuations are withheld. Regular Git files must still meet the 4 MiB limit. [KX script syntax](https://code.kx.com/q/learn/startingkdb/language/#scripts)

Search, line references and extracted definitions cover only the available bytes. A partial-source notice identifies their exclusive byte end, the terminator line and the omitted byte count. Syntax recovery can still withhold function analysis on an otherwise readable prefix. When two partial files share a prefix and their raw blobs differ, the source browser identifies the footer change. When only one side is partial, it withholds the complete-file line comparison.

The source, search and review JSON retain the original Git blob ID or path-to-blob mapping. Each partial source records SHA-256 checksums for the complete object and the displayed prefix. Verify either against the local repository.

```sh
git cat-file blob "$blob" | sha256sum
git cat-file blob "$blob" | head -c "$parsed_bytes" | sha256sum
```
