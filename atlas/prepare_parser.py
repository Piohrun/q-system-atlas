"""Prepare and verify the vendored q grammar for compiler-free analyst machines."""
import hashlib
import json
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from .repository import AtlasError

SOURCES = Path(__file__).resolve().parents[1] / "vendor/q-grammar/src"
FLAGS = ("-std=c11", "-shared", "-fPIC", "-O2")
LIBRARY = "q.so"
MANIFEST = "manifest.json"


def require_tool(name):
    if not shutil.which(name):
        raise AtlasError(f"Missing {name}. See docs/offline-parser.md for the offline prerequisites.")


def compile_grammar(library):
    require_tool("cc")
    subprocess.run(["cc", *FLAGS, "-I", SOURCES, SOURCES / "parser.c", SOURCES / "scanner.c", "-o", library], check=True)


def _hash(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def _requirements():
    require_tool("tree-sitter")
    abi = re.search(rb"^#define LANGUAGE_VERSION (\d+)$", (SOURCES / "parser.c").read_bytes(), re.M)
    if abi is None:
        raise AtlasError("The pinned grammar source lacks a language ABI")
    return dict(kind="qatlas-prepared-parser", schema_version=1, language_abi=int(abi[1]), compiler_flags=list(FLAGS),
                tree_sitter_cli=subprocess.check_output(["tree-sitter", "--version"], text=True).strip(),
                platform=dict(system=sys.platform, machine=platform.machine(),
                              pointer_bits=struct.calcsize("P") * 8, byteorder=sys.byteorder),
                license_notices={name: (SOURCES.parent / name).read_text(encoding="utf-8")
                                 for name in ("LICENSE", "tree-sitter-LICENSE")},
                grammar_sources={p.relative_to(SOURCES).as_posix(): _hash(p)
                                 for p in sorted(SOURCES.rglob("*")) if p.is_file()})


def _probe(library):
    from .analyze import analyze_file
    try:
        result = analyze_file(b".atlasprobe.identity:{[x] x};\n", library)
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise AtlasError("Tree-sitter could not load the prepared q library on this host") from exc
    if result["withheld"] or [r["name"] for r in result["definitions"]] != [".atlasprobe.identity"]:
        raise AtlasError("The prepared q library failed the named-function probe")


def verify_bundle(directory, expected=None):
    """Read only fixed filenames from the explicitly selected, administrator-trusted directory."""
    directory = Path(directory)
    if not directory.is_absolute():
        raise AtlasError("QATLAS_PARSER_DIR must be an absolute path")
    root = directory.resolve(strict=True)
    manifest_path, library = root / MANIFEST, root / LIBRARY
    if any(p.is_symlink() or not p.is_file() for p in (manifest_path, library)):
        raise AtlasError(f"Expected regular {MANIFEST} and {LIBRARY} files in the prepared parser directory")
    manifest = json.loads(manifest_path.read_bytes())
    if not isinstance(manifest, dict):
        raise AtlasError("Malformed prepared parser manifest")
    compiler = manifest.get("compiler")
    if not isinstance(compiler, str) or not compiler.strip() or not compiler.isprintable():
        raise AtlasError("Prepared parser manifest lacks its compiler version")
    for key, value in (expected or _requirements()).items():
        if type(manifest.get(key)) is not type(value) or manifest[key] != value:
            raise AtlasError(f"Prepared parser {key} differs from the installed Atlas grammar or host")
    if _hash(library) != manifest.get("library_sha256"):
        raise AtlasError("Prepared q library SHA-256 differs from the manifest")
    _probe(library)
    return library


def prepare(directory):
    destination = Path(directory).expanduser().resolve()
    expected = _requirements()
    if destination.is_dir() and any(destination.iterdir()):
        verify_bundle(destination, expected)
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".qatlas-prepare-", dir=destination.parent) as tmp:
        stage = Path(tmp) / "parser"
        stage.mkdir()
        library = stage / LIBRARY
        compile_grammar(library)
        compiler = subprocess.check_output(["cc", "--version"], text=True).splitlines()[0]
        manifest = dict(expected, library_sha256=_hash(library), compiler=compiler)
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        verify_bundle(stage, expected)
        try:
            stage.rename(destination)
        except OSError:
            # Another preparer can atomically publish an equivalent directory first.
            if not destination.is_dir():
                raise
            verify_bundle(destination, expected)
    return destination


def add_commands(sub):
    cmd = sub.add_parser("prepare-parser", help="Compile a verified q parser bundle for compiler-free analysis.")
    cmd.add_argument("--out", type=Path, required=True, help="Destination directory for q.so and its manifest.")
    cmd.set_defaults(action=lambda args: print(prepare(args.out)))
