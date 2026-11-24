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

The source browser embeds each distinct readable q blob once across the two revisions. Both Git snapshots and the cached reports can contain application source. Tracked UTF-8 files that fail the q grammar remain readable. Symbolic links, files over 4 MiB, non-UTF-8 files and files containing NUL bytes carry a reason for omission. The static comparison uses exact line text. Large replacement regions can include unchanged lines and carry an explicit notice.
