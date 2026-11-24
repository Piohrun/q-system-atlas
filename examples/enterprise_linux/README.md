# Run Atlas on Enterprise Linux 9

Two offline builds of the upstream Tree-sitter 0.26.11 CLI produced the same 11,250,216-byte x86-64 executable in a Red Hat Universal Base Image 9.8 userland. On that userland with glibc 2.34, Python 3.11.13 and Git 2.52.0, a non-root analyst generated three complete Atlas bundles. Each of their 27 files matched the Fedora reference byte for byte, including the source links, diagnostics and JSON. A second analyst process with a fresh output directory and independently built CLI reproduced all 27 files. Only loopback was visible, and Rust and the C compiler were absent from the analyst's executable path. [Frozen protocol](protocol.json) · [Environment and output hashes](qualified.json)

The prebuilt upstream Linux executable reports missing GLIBC_2.35 and GLIBC_2.39 on the tested system. EPEL 9's signed 0.25.10-3 CLI lacks the explicit grammar-loading option that Atlas uses. On the preparation host we built the upstream 0.26.11 CLI with the native parser features and transferred that executable to the analyst environment. The prepared q grammar from the Fedora reference worked unchanged. These checks cover this CPU architecture, userland, build of Atlas and set of inputs. [Upstream release](https://github.com/tree-sitter/tree-sitter/releases/tag/v0.26.11) · [EPEL 9 CLI](https://packages.fedoraproject.org/pkgs/rust-tree-sitter-cli/tree-sitter-cli/epel-9.html) · [Exact UBI image manifest](https://registry.access.redhat.com/v2/ubi9/python-311/manifests/sha256:7b6cb58d3ff034df7b300800bd89a469d9bd2f739d43250d76b9c9e805307ab5)

## Prepare the CLI once

Use an operator-controlled staging directory. Supply the upstream Git repository at `$TREE_SITTER_SRC` and an x86-64 Linux Rust toolchain at `$RUST_TOOLCHAIN`. The recorded build used rustc 1.99.0, Cargo 1.99.0 and the image's GCC 11.5. Set `$STAGE` to an empty absolute directory. Fetch locked crate inputs on an acquisition host or from an approved mirror.

```sh
mkdir -p "$STAGE/source" "$STAGE/cargo" "$STAGE/target"
git -C "$TREE_SITTER_SRC" archive 64402de2857cc197ecc4ca3bc144ea91fda7e72e > "$STAGE/upstream.tar"
tar -xf "$STAGE/upstream.tar" -C "$STAGE/source"
CARGO_HOME="$STAGE/cargo" "$RUST_TOOLCHAIN/bin/cargo" fetch --locked \
  --manifest-path "$STAGE/source/Cargo.toml" --target x86_64-unknown-linux-gnu
```

The recorded archive SHA-256 is `a4668bc777ca5b6e24a4cb39da4c5df894fa1cb3019fdcaf48486871aad72f1c`. Retain the upstream source, Cargo.lock, original crate archives and their notices with the operator's build inputs. The native build selects eight workspace packages and 134 registry packages. The input inventory records the package versions, declared license expressions, and the archive digests checked against the upstream lockfile. Atlas's own distribution contains the application and grammar. The separately built CLI remains under its upstream and dependency terms. [Input inventory](build-inputs.json) · [Upstream license](https://github.com/tree-sitter/tree-sitter/blob/64402de2857cc197ecc4ca3bc144ea91fda7e72e/LICENSE)

Stage this image by its amd64 manifest digest on the preparation host, then use it offline. Here `$UBI_IMAGE` is the already staged name or image ID corresponding to that digest. The image and Rust toolchain are only build prerequisites.

```sh
podman run --rm --pull=never --network=none --read-only --cap-drop=all \
  --userns=keep-id --user "$(id -u):$(id -g)" --security-opt label=disable \
  -v "$STAGE/source:/src:ro" -v "$STAGE/cargo:/stage/cargo:rw" \
  -v "$STAGE/target:/stage/target:rw" -v "$RUST_TOOLCHAIN:/opt/rust:ro" \
  -e PATH=/opt/rust/bin:/usr/bin:/bin -e CARGO_HOME=/stage/cargo \
  -e CARGO_TARGET_DIR=/stage/target -e CARGO_NET_OFFLINE=true -e CARGO_INCREMENTAL=0 \
  -w /src --entrypoint /opt/rust/bin/cargo "$UBI_IMAGE" \
  build --locked --offline --release -j 4 -p tree-sitter-cli --bin tree-sitter --no-default-features
sha256sum "$STAGE/target/release/tree-sitter"
```

Both recorded builds yielded `5b92a3f29ca39dc79c8c8f15364e3008a232987df6f8dca38bcdb6d835ee7f0d`. A different toolchain or compiler options can change the resulting executable. Transfer the locally approved executable to a user-owned `bin` directory and preserve its executable bit. For ordinary analysis, put that directory on PATH and set `QATLAS_PARSER_DIR` to the absolute path of the matching prepared grammar. [Offline parser setup](../../docs/offline-parser.md)

## Check an installation

Use a clean checkout of the Atlas analysis commit `1bb1e6f` to reproduce the recorded hashes. Supply local clones of the public tickerplant and order-book repositories. The checker creates a third, synthetic Git history with a deliberately incomplete lambda, verifies that the source was withheld, and hashes the entire output of each ordinary CLI bundle. Use a new output directory on each run. Compare the `products` objects with the recorded receipt. Python, Git and the CLI versions describe the host and are recorded separately. [Public input revisions](../public_changes_05/questions.json)

```sh
python3 examples/enterprise_linux/check.py --atlas "$ATLAS" --timer "$TIMER" \
  --orderbook "$ORDERBOOK" --out "$STAGE/analyst-run"
```

## Use the EL9 system Python

At Atlas commit `e6ac980`, the full offline suite passed all 324 tests on each of UBI 9.8's system Python 3.9.25 and its Python 3.11.13. System Python used SQLite 3.34.1. Before the compatibility change, the command-line scripts launched by the suite failed when their shebang selected 3.9. The follow-up also fixed a test that assumed the machine had a personal Git identity. For a rerun, put the selected interpreter first on PATH as `python3` so subprocesses use it too. [Versions, checksums and first-run results](python39.json)

The same three review bundles reproduced all 27 Fedora reference files under both EL9 interpreters. Two offline builds with system Python and GCC 11.5 reproduced the entire five-file distribution. Using its unpacked source and prepared parser, the Jenkins agent shell recipe collected a three-format review and the original JUnit XML for a passing case and a failing case. Its head gate returned 0 and 1 respectively. These two runs exercised the shell stages. The separate Jenkins controller trial records archive and build behavior. [Controller trial](../../docs/jenkins.md)

## Transfer evidence between Fedora and EL9

A build job on Fedora can give its SQLite database to an analyst on Enterprise Linux 9. We also tested an EL9 build as the starting point. Each initial database contained two immutable q revisions and the original receipts for one native stack capture on each revision. A writer on the other platform attached a second head capture and replayed it. The first attachment added evidence and the replay reused it. On both platforms, a reader restricted to the Atlas program, system Python and a read-only copy recovered identical complete query answers and independently verified both endpoint Git blobs. In both directions the original base answer stayed intact while the head acquired its second process. [Registered inputs](store-transfer.json) · [Eight readbacks and database digests](store-transfer-qualified.json)

Fedora used SQLite 3.53.4. EL9 used 3.34.1. The two initial databases occupied 335,872 bytes each and had different file hashes. Compare the transferred file with its own sender’s checksum. Comparing the canonical revision-specific query output provides a separate check of evidence equivalence. The readers had an empty executable PATH, no application checkout and no native sample files. The writer reconstructs the fixture and checks each original SHA-256 before attachment. [Portable test driver](transfer_store.py)

On the first host run `transfer_store.py create --store FILE` using Python. Copy the closed database and run `transfer_store.py read --store COPY` on each host. On the receiving writer run `transfer_store.py extend --store COPY`, then repeat the read with `--extended` against read-only copies. Run the sequence in both directions with the same Atlas implementation. The checker writes no production data and uses the synthetic routing example included with Atlas.
