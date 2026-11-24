# Provision a disconnected analyst workstation

An analyst with a compatible Linux x86-64 system, Git and Python can run Atlas against local Git repositories after unpacking the Atlas source, its prepared grammar and a separately staged Tree-sitter CLI. No compiler, Rust, native q, RPM tooling or administrator privileges are needed on the analyst workstation. The qualified CLI is Fedora 45's `tree-sitter-cli-0.26.11-1.fc45.x86_64.rpm`. Its ELF uses glibc, the system loader and libgcc, including the GLIBC_2.39 symbol version. An independent build of the same upstream CLI was also qualified on an Enterprise Linux 9.8 x86-64 userland with glibc 2.34. [Enterprise Linux build and 27-file comparison](../examples/enterprise_linux/README.md). [Fedora package and runtime dependencies](https://packages.fedoraproject.org/pkgs/rust-tree-sitter-cli/tree-sitter-cli/fedora-45.html)

## Prepare the transfer once

Use a connected acquisition host or an approved Fedora mirror to obtain the following five files. The package and source RPM names below identify the exact Fedora release. Keep the three RPMs in their original signed form. The source tree includes the staging script and digest pins. The operator obtains the third-party packages separately. [Pinned inputs and installer](../tools/toolchain_stage.py)

| File in the input directory | Supplier |
| --- | --- |
| `tree-sitter-cli-0.26.11-1.fc45.x86_64.rpm` | [Fedora binary RPM](https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Everything/x86_64/os/Packages/t/tree-sitter-cli-0.26.11-1.fc45.x86_64.rpm) |
| `rust-tree-sitter-cli-0.26.11-1.fc45.src.rpm` | [Fedora CLI source RPM](https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Everything/source/tree/Packages/r/rust-tree-sitter-cli-0.26.11-1.fc45.src.rpm) |
| `rust-ansi_colours-1.2.3-5.fc45.src.rpm` | [Fedora diagnostic library source RPM](https://dl.fedoraproject.org/pub/fedora/linux/releases/45/Everything/source/tree/Packages/r/rust-ansi_colours-1.2.3-5.fc45.src.rpm) |
| `RPM-GPG-KEY-fedora-45-primary` | Use Fedora's installed `/usr/share/distribution-gpg-keys/fedora/RPM-GPG-KEY-fedora-45-primary`. The published fingerprint is `4F50 A611 4CD5 C697 6A7F 1179 655A 4B02 F577 861E`. [Fedora signing keys](https://fedoraproject.org/security/) |
| `GPL-3.0.txt` | Save the [GNU GPL version 3 text](https://www.gnu.org/licenses/gpl-3.0.txt) with this filename. |

On a preparation host with Python and Fedora RPM 6, run the following from the Atlas source tree. Staging can run with networking disabled.

```sh
python3 tools/toolchain_stage.py stage --inputs /staging/fedora-inputs --out /staging/toolchain.zip
```

The command compares the five inputs with pinned SHA-256 digests. It checks all three RPM signatures and payloads with the Fedora key in a temporary RPM database. The transfer ZIP contains those five original files byte for byte. Two offline stagings produced a 2,836,485-byte ZIP with SHA-256 `cec89418facc8f115320d859dce5417983f7797992731b3eef7ae1c17ebb1760`. Keep the transfer with the source and matching parser ZIPs from your trusted release. [Atlas release preparation](offline-parser.md)

## Install without system changes

In the commands below, `DIST` is the directory holding the three ZIPs and `INSTALL` is a new installation directory you can write. Use absolute paths. Python's ZIP extractor is sufficient.

```sh
mkdir "$INSTALL"
python3 -m zipfile -e "$DIST/source.zip" "$INSTALL"
python3 -m zipfile -e "$DIST/parser.zip" "$INSTALL/parser"
python3 "$INSTALL/q-system-atlas/tools/toolchain_stage.py" install \
  --transfer "$DIST/toolchain.zip" --out "$INSTALL/cli"
export PATH="$INSTALL/cli/bin:$PATH"
export QATLAS_PARSER_DIR="$INSTALL/parser"
python3 "$INSTALL/q-system-atlas/qatlas" index --project desk --repo "$APPLICATION" \
  --ref HEAD --store "$DATA/atlas.sqlite"
```

Python starts the standard `qatlas` entry point directly, so the sample also works with extractors that discard Unix executable modes. The installer confirms the transfer's pinned package hashes, extracts selected regular files from the verified RPMs, checks the executable's digest and runs its version probe. It writes the executable, four notice files and a receipt under `$INSTALL/cli`. The unpacker uses Python's standard Zstandard codec when available. Its compatibility path uses the platform's `libzstd.so.1` through Python's standard `ctypes` module. Both decoded the same Fedora binary and notices during qualification. The full end-to-end run used Python 3.15.2.

### Notices and source provenance

Fedora's binary contains the MIT-licensed Tree-sitter CLI and Rust dependencies under several licenses. The installed notices include the CLI's original MIT text, Fedora's 117-entry license inventory, the LGPLv3 text from the exact `ansi_colours` 1.2.3 source crate and the GPLv3 text it references. The Fedora build log identifies `rust-ansi_colours-devel-1.2.3-5.fc45`. The CLI source RPM contains the upstream crate, Fedora patches and spec. The remaining Rust build dependencies come from Fedora's build repositories. Retain access to those repositories and your supplier's corresponding-source and relinking materials for any onward distribution. The measured reproducibility covers staging Fedora's existing signed binary. [Fedora build log](https://kojipkgs.fedoraproject.org/packages/rust-tree-sitter-cli/0.26.11/1.fc45/data/logs/x86_64/root.log) · [Fedora source package](https://packages.fedoraproject.org/pkgs/rust-tree-sitter-cli/) · [GNU LGPLv3](https://www.gnu.org/licenses/lgpl-3.0.html)

## What ran on a fresh filesystem

The qualification created two empty filesystem roots under a non-root UID. Each could access a read-only public Git checkout, Python's standard library, Git, the required platform libraries and a local writable directory. Only loopback was visible. Both initially failed the index command because the CLI was absent from their tool path. One then used the reference Fedora CLI. The other installed the original RPM bytes using the offline transfer. Both used the same source and prepared grammar archives.

Both indexed the real KX change to `tick/c.q`, queried the index for `f`, and located the timed upsert in `taq/daily.q`. Index output, evidence JSON, lineage JSON, and cold and warm review JSON all matched byte for byte. The retained receipt records the Atlas version, application commits and output digests. [Qualification receipt](../examples/offline_toolchain/observed.json) · [Public KX change](https://github.com/KxSystems/kdb/commit/c98a5c14ee47cd466b0fb08b11633e851c5cc11f)

To repeat the comparison on a Fedora 45 qualification host with Bubblewrap, `ldd`, the reference CLI and the staged KX Git history, run:

```sh
python3 examples/offline_toolchain/qualify.py --release "$DIST" \
  --transfer "$DIST/toolchain.zip" --repo "$KX_SAMPLES"
```
