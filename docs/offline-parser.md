# Distribute Atlas to compiler-free Linux machines

An administrator can build the pinned q grammar on a Linux preparation host. Analysts then need Python 3.9+, Git, the same Tree-sitter CLI version, the Atlas source distribution and the prepared directory. Browsing an already generated HTML report requires only a browser.

## Prepare once

On a preparation host with a compatible platform, the Tree-sitter CLI and a C11 compiler named `cc`, run the following from Atlas.

```sh
./qatlas prepare-parser --out ./staged/atlas-q-parser
```

This runs offline. The output directory contains two files:

- `q.so` contains the q grammar compiled from the C sources and headers shipped with Atlas.
- `manifest.json` records the SHA-256 of every grammar source and header, the q library digest, language ABI, Tree-sitter CLI version, Linux platform, machine architecture, pointer width and byte order. It also records the compiler version and build flags and includes both upstream MIT license notices.

Atlas tests the library by parsing a known q function with the installed CLI before publishing the directory. Concurrent identical preparations can share a destination. A rerun verifies the existing bundle and preserves its contents. Choose a new versioned path when preparing for a different grammar or target platform.

Distribute the two files together through the same trusted process as the Atlas release. Choose a directory maintained by the administrator, with read and traversal access for analysts. The manifest checks consistency and integrity against the installed sources. Authenticating the administrator's distribution is part of your normal software delivery process. The shared library is native executable code.

## Use the prepared directory

```sh
export QATLAS_PARSER_DIR=/opt/atlas/parsers/q-release
./qatlas review --repo /work/book --base HEAD~1 --head HEAD --cache /work/cache/atlas.sqlite --html review.html
```

Run `./qatlas doctor` on the analyst machine to confirm the installed CLI and the prepared directory before the first review. Set an absolute path explicitly. Atlas reads `manifest.json` and `q.so` from that directory. It checks the current CLI, grammar sources, language ABI, platform and library digest, then uses the CLI to load the library and parse the known function before opening the parse cache. Analysis runs directly against the selected library. A project checkout supplies the source blobs to analyze. Atlas never discovers a parser directory or compiler settings from that checkout.

If source, platform, library or CLI checks fail, prepare a matching bundle or restore the originally distributed files. Unset `QATLAS_PARSER_DIR` to use the ordinary temporary build on a machine with `cc`. The cache key and report provenance use the language sources and tool version in both modes. A cache built on a preparation host can be reused locally with the matching Atlas release.

## Verify a rollout

Given the same Git refs, evidence, Atlas release and CLI, the two modes produce byte-identical review JSON. For example, record a baseline on the preparation host and repeat the command on the analyst machine.

```sh
./qatlas review --repo /work/book --base HEAD~1 --head HEAD --format json > compiled.json
QATLAS_PARSER_DIR=/opt/atlas/parsers/q-release \
  ./qatlas review --repo /work/book --base HEAD~1 --head HEAD --format json > prepared.json
cmp compiled.json prepared.json
```

The release test also repeats the comparison on cold and warm SQLite caches with `cc` absent from the analyst PATH. The Tree-sitter CLI remains an external runtime prerequisite. Native q is needed only when producing new native measurements.

## Rebuild a distribution from an exact Atlas commit

```sh
unshare --user --map-root-user --net -- python3 tools/offline_release.py --ref HEAD --out ./release-a
unshare --user --map-root-user --net -- python3 tools/offline_release.py --ref HEAD --out ./release-b
diff -rq release-a release-b
(cd release-a && sha256sum -c SHA256SUMS)
```

The script reads regular Git blobs from the selected trusted Atlas revision into a clean directory. It creates `source.zip`, platform-specific `parser.zip`, a complete `demo.zip`, a manifest and `SHA256SUMS`. It normalizes archive paths, timestamps and executable modes, and runs the selected revision's parser preparation and example build in that directory. The manifest records the full commit, analysis rules, compiler, parser platform, Python version and the SHA-256 of each archive. A new destination prevents an interrupted build from publishing partial archives. The same environment and toolchain are required for byte-identical native binaries. Browser and CI consumers can use the generated reports without a parser toolchain.

Two separate network-disabled builds of candidate `2bf854a27bff948ed6aeb0c38e6a3afc23b7dbe8` produced identical bytes for all five files, including the native parser archive. The second build used a different calling timezone, hash seed and file creation mask. Each archive passed ZIP integrity checks and all checksum entries verified.

## Upgrade a compiler-free installation and retain its reports

Use one installation directory per **full Atlas commit**. Two development builds can both report `0.5.0-dev`. The distribution manifest identifies the commit and analysis rules. Keep reports, original evidence, parser caches and any indexed evidence store outside the installation directory. Unpack the new release alongside the previous one, then use its executable and parser together.

```sh
(cd "$DIST" && sha256sum -c SHA256SUMS)
REV=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["revision"])' "$DIST/manifest.json")
mkdir -p "$INSTALL_ROOT"
mkdir "$INSTALL_ROOT/$REV"
unzip -q "$DIST/source.zip" -d "$INSTALL_ROOT/$REV"
unzip -q "$DIST/parser.zip" -d "$INSTALL_ROOT/$REV/parser"
QATLAS_PARSER_DIR="$INSTALL_ROOT/$REV/parser" "$INSTALL_ROOT/$REV/q-system-atlas/qatlas" \
  review --repo "$APPLICATION" --base "$BASE" --head "$HEAD" \
  --cache "$DATA/parse.sqlite" --head-report "$DATA/head/test-results.json" \
  --head-coverage "$DATA/head/coverage.json" --html "$DATA/review-$REV.html"
```

Create the installation at a fresh path and retain each revision’s output file. The hash manifest must come from your trusted distribution process. Hashes verify byte consistency. The archive preserves the executable mode of `qatlas`; use an extractor that restores Unix modes. Set `DIST`, `INSTALL_ROOT`, `DATA` and `APPLICATION` to absolute paths. For rollback, select the earlier executable and its matching parser directory. The cache keeps parsed results under each rules fingerprint. Use `evidence --rules SHA` when querying a project/revision stored with multiple analyzers.

The qualification below compares two builds of the new distribution, verifies every source file and executable mode against the selected Git commit, then exercises the old and new extracted installations on the same retained synthetic inputs. Run the two build commands above using the target commit for each. Supply the archived prior distribution for `--previous`. The qualification host additionally needs `unzip` and locally available Git objects for both Atlas revisions.

```sh
unshare --user --map-root-user --net -- python3 examples/distribution/qualify.py \
  --previous /releases/previous --first /builds/current-a --rebuilt /builds/current-b
```

On the measured upgrade from `2bf854a2` to `20b0f1a0`, both extracted installations reproduced all 18 example files byte for byte with only Python, Git and Tree-sitter on the analyst PATH. The two new builds matched across all five distribution files. Eight original input hashes survived, including the revision-bound test results, coverage, state and replay for both application commits. The new release rejected the old grammar even with a warm cache. Selecting the old installation reproduced the earlier review bytes. [Qualification receipt](../examples/distribution/candidate2.json)

A second isolated rollout from `20b0f1a0` to `ee0bbeb7` used the same grammar. Both source archives were independently matched to Git (327 and 346 files), and the new installation accepted the earlier prepared parser. The same application commit was indexed twice into one SQLite store. Identical test artifacts retained their byte-level receipts under both rule keys. A state attachment made only under the newer rules appeared only in that snapshot. Omitting the rules selector listed both keys, an unknown key failed, and the new analyzer rejected a write against the earlier rules. Explicit queries retrieved one old observation and two new observations. [Second rollout receipt](../examples/distribution/ee0bbeb.json)

The candidate containing the write-matrix and guide-change work at `acdda8c1` also passed the full upgrade from `20b0f1a0`. All 367 new source entries matched Git. Both compiler-free rebuilds reproduced their respective packaged examples, and querying the original rules still returned the original single observation after the new state attachment. [Integrated candidate receipt](../examples/distribution/acdda8c.json)

## What the distribution contains

At `4bad46b6`, all 375 source entries matched Git. A recursive inspection opened the nested archives and found 383 source-package files, 19 standalone demo files and two parser-package files. The standalone demo now includes the selected source revision's MIT notice alongside its 18 generated files. Both network-disabled builds produced identical bytes across the five distribution files. The extracted analyst installation reproduced the demo with only Python, Git and Tree-sitter on its tool path. Its HTML contained no external asset references. [Archive digests and inspection receipt](../examples/distribution/provenance-4bad46b.json)

The only native binary was the Linux x86-64 q grammar. A fresh checkout of the recorded upstream grammar, followed by Atlas's two published patches and `tree-sitter generate --abi 15`, reproduced `parser.c` byte for byte. The scanner and three headers matched the unmodified pinned Git blobs. The binary exported the grammar and five external-scanner routines. Its only ELF shared-library dependency was `libc.so.6`. The parser manifest includes both upstream MIT notices. Building the distribution calls Python, Git, Tree-sitter and a C compiler. Imports in all 55 Atlas Python modules and the release builder resolved to Atlas or the Python standard library. Collecting new native measurements separately requires an operator-provided q installation. [Grammar and patch provenance](../vendor/q-grammar/UPSTREAM) · [Upstream header notice](https://github.com/tree-sitter/tree-sitter/blob/v0.24.3/LICENSE)

The two compressed historical reports record counts, relative paths and digests for all 531 TorQ and 579 KX-samples first-parent commits in their pinned histories. All nine Jenkins report files matched their recorded hashes, and the three JSON reports identified the same synthetic pricing revisions. The 61 q examples and probe templates had zero whole-file matches among the locally available Git objects for TorQ, the Finance Starter Pack, KX samples and kdb-tick. The public comprehension pilot constructs its source packets on demand from the operator's TorQ clone and copies that project's license into both snapshots. Inspection found no build-host name, home directory, working-directory path, private-key header or q license payload in retained evidence. The receipt records the inspected commits, hashes and scope. [Historical input checks](../examples/distribution/provenance-4bad46b.json) · [Public study materials](../examples/pilot/public_study.md)
