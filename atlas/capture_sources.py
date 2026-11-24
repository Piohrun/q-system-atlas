"""Check a producer's source bytes and their addressable lines in an immutable Git tree."""
import codecs
import hashlib
import subprocess

from .repository import AtlasError, command, git
from .script_text import read_q_text


def inspect(repo, revision, path):
    record = git(repo, "--literal-pathspecs", "ls-tree", "-lz", "--full-tree", revision, "--", path)
    if not record or not record.endswith(b"\0"):
        raise AtlasError(f"No committed capture source {path} at {revision[:12]}")
    header, filename = record[:-1].split(b"\t", 1)
    mode, kind, oid, size = header.split()
    if filename.decode("utf-8") != path or kind != b"blob":
        raise AtlasError(f"Capture source {path} must identify one committed file")
    oid = oid.decode("ascii")
    is_regular = mode in {b"100644", b"100755"}
    small = int(size) <= 4 * 1024 * 1024
    digest, lines, last = hashlib.sha256(), 0, b""
    retained = bytearray() if small and is_regular and path.endswith(".q") else None
    decoder = codecs.getincrementaldecoder("utf-8")()
    valid = True
    with subprocess.Popen(**command(repo, "cat-file", "blob", oid), stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
        while chunk := proc.stdout.read(256 * 1024):
            digest.update(chunk)
            lines += chunk.count(b"\n")
            last = chunk[-1:]
            if retained is not None:
                retained.extend(chunk)
            elif valid:
                try:
                    decoder.decode(chunk, final=False)
                    valid = b"\x00" not in chunk
                except UnicodeDecodeError:
                    valid = False
        error = proc.stderr.read()
        if proc.wait():
            raise AtlasError(error.decode(errors="replace").strip() or f"Cannot read capture source {path}")
    if last and last != b"\n":
        lines += 1
    if not is_regular:
        return digest.hexdigest(), dict(verified=False, digest_verified=True,
                                        verification_note="The committed blob contains a symbolic link target.")
    partial = None
    if retained is not None:
        text, partial = read_q_text(bytes(retained))
        valid = text is not None
    elif valid:
        try:
            decoder.decode(b"", final=True)
        except UnicodeDecodeError:
            valid = False
    if not valid:
        return digest.hexdigest(), dict(verified=False, digest_verified=True,
                                        verification_note="The committed blob has no verified UTF-8 source location.")
    info = dict(verified=True, lines=lines)
    if partial:
        info.update(lines=partial["terminator_line"], partial_source=dict(partial, oid=oid))
    return digest.hexdigest(), info
