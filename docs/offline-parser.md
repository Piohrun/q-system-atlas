# Distribute Atlas to compiler-free Linux machines

An administrator can build the pinned q grammar on a Linux preparation host. Analysts then need Python 3.10+, Git, the same Tree-sitter CLI version, the Atlas source distribution and the prepared directory. Browsing an already generated HTML report requires only a browser.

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

Set an absolute path explicitly. Atlas reads `manifest.json` and `q.so` from that directory. It checks the current CLI, grammar sources, language ABI, platform and library digest, then uses the CLI to load the library and parse the known function before opening the parse cache. Analysis runs directly against the selected library. A project checkout supplies the source blobs to analyze. Atlas never discovers a parser directory or compiler settings from that checkout.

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
