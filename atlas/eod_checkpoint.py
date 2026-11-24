"""Take a read-only content checkpoint of selected q partition tables and root domain files."""
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import stat

from .eod_observation import MAX_BYTES, checkpoint, parse_json, part, uniqueness

DIRECTORY = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


@contextmanager
def opened(name, flags, parent=None):
    fd = os.open(name, flags, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def stamp(info):
    return info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def watch_inventory(root_fd, pairs, domains, max_bytes, *, read_bytes):
    states, receipts, existing = {}, {}, set()
    budget = max_bytes

    def current(parent, name, key):
        try:
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            states[key] = None
            return None
        states[key] = stamp(info)
        if len(states) > 16_384:
            raise ValueError("EOD checkpoint exceeded 16,384 selected filesystem entries.")
        return info

    def file(parent, name, key, expected):
        nonlocal budget
        if not stat.S_ISREG(expected.st_mode):
            raise ValueError(f"Expected a regular EOD file at {key}.")
        budget -= expected.st_size
        if budget < 0:
            raise ValueError("Selected EOD files exceed the byte budget.")
        if not read_bytes:
            return
        if len(receipts) >= 8192:
            raise ValueError("EOD checkpoint exceeds 8,192 files.")
        with opened(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, parent) as fd:
            if stamp(os.fstat(fd)) != stamp(expected):
                raise ValueError(f"EOD file changed while opening {key}.")
            digest = sha256()
            remaining = expected.st_size
            while remaining:
                chunk = os.read(fd, min(remaining, 1024 * 1024))
                if not chunk:
                    raise ValueError(f"EOD file shortened during checkpoint at {key}.")
                digest.update(chunk)
                remaining -= len(chunk)
            if os.read(fd, 1) or stamp(os.fstat(fd)) != stamp(expected):
                raise ValueError(f"EOD file changed while reading {key}.")
        receipts[key] = dict(bytes=expected.st_size, sha256=digest.hexdigest())

    def walk(parent, name, prefix, depth, info):
        if depth > 12:
            raise ValueError("EOD checkpoint exceeded 12 path components.")
        if not stat.S_ISDIR(info.st_mode):
            file(parent, name, prefix, info)
            return
        with opened(name, DIRECTORY, parent) as fd:
            if stamp(os.fstat(fd)) != stamp(info):
                raise ValueError(f"EOD directory changed while opening {prefix}.")
            with os.scandir(fd) as entries:
                for child in entries:
                    child_name = part(child.name, "directory entry")
                    key = prefix + "/" + child_name
                    child_info = current(fd, child_name, key)
                    if child_info is None:
                        raise ValueError(f"EOD entry vanished while listing {key}.")
                    walk(fd, child_name, key, depth + 1, child_info)
            if stamp(os.fstat(fd)) != stamp(info):
                raise ValueError(f"EOD directory contents changed during checkpoint at {prefix}.")

    for name in sorted(domains):
        info = current(root_fd, name, name)
        if info is not None:
            file(root_fd, name, name, info)
    for partition, table in sorted(pairs):
        directory = current(root_fd, partition, partition)
        if directory is None:
            continue
        if not stat.S_ISDIR(directory.st_mode):
            raise ValueError(f"The selected EOD partition {partition} must be a directory.")
        with opened(partition, DIRECTORY, root_fd) as fd:
            if stamp(os.fstat(fd)) != stamp(directory):
                raise ValueError(f"EOD partition changed while opening {partition}.")
            prefix = f"{partition}/{table}"
            info = current(fd, table, prefix)
            if info is not None:
                if not stat.S_ISDIR(info.st_mode):
                    raise ValueError(f"The selected EOD table {prefix} must be a directory.")
                existing.add((partition, table))
                walk(fd, table, prefix, 2, info)
    return states, receipts, existing


def take(root, selected, domains, max_bytes, table_reads=None):
    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW") or os.scandir not in os.supports_fd:
        raise ValueError("EOD filesystem checkpoints require POSIX directory-descriptor support.")
    if not 1 <= len(selected) <= 128 or len(domains) > 64 or max_bytes <= 0:
        raise ValueError("Select 1–128 EOD tables, up to 64 root domains and a positive byte budget.")
    pairs = []
    for path in selected:
        components = path.split("/")
        if len(components) != 2:
            raise ValueError("Use partition/table for each EOD watch.")
        pairs.append(tuple(part(c, "partition/table component") for c in components))
    pairs = uniqueness(pairs, "watched tables")
    domains = uniqueness([part(n, "root domain") for n in domains], "watched domains")
    with opened(root, DIRECTORY) as root_fd:
        origin = os.fstat(root_fd)
        states, files, existing = watch_inventory(root_fd, pairs, domains, max_bytes, read_bytes=True)
        check, _, finish = watch_inventory(root_fd, pairs, domains, max_bytes, read_bytes=False)
        if states != check or finish != existing or not os.path.samestat(origin, os.stat(root, follow_symlinks=False)):
            raise ValueError("Selected EOD filesystem entries changed during checkpoint. Retry on a stable copy.")
    if table_reads is None:
        table_reads = []
        for partition, table in sorted(pairs):
            exists = (partition, table) in existing
            table_reads.append(dict(partition=partition, table=table, status="unavailable" if exists else "absent",
                                    reason="No independent table readback supplied." if exists else "Watched directory absent."))
    else:
        for row in table_reads if isinstance(table_reads, list) else []:
            if isinstance(row, dict) and row.get("status") == "absent" and (row.get("partition"), row.get("table")) in existing:
                raise ValueError("A watched EOD table directory exists but its readback says absent.")
    return checkpoint(dict(files=files, tables=table_reads), pairs, domains)


def run(args):
    from .cli import canonical
    table_reads = None
    if args.readback:
        with args.readback.open("rb") as reader:
            raw = reader.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("EOD cold readback JSON exceeds 16 MiB.")
        table_reads = parse_json(raw)
    print(canonical(take(args.root, args.table, args.domain, args.max_bytes, table_reads)), end="")


def add_commands(sub):
    command = sub.add_parser("eod-checkpoint", help="Hash selected local q partition table files and root enumeration files.")
    command.add_argument("--root", type=Path, required=True, help="Existing local database directory to observe.")
    command.add_argument("--table", action="append", required=True, metavar="PARTITION/TABLE", help="Explicit watched table. Repeat as needed.")
    command.add_argument("--domain", action="append", default=[], metavar="FILE", help="Optional root enumeration file to hash.")
    command.add_argument("--max-bytes", type=int, default=256 * 1024**2, help="Maximum total bytes to read (default 256 MiB).")
    command.add_argument("--readback", type=Path, metavar="JSON", help="Optional independently captured table readback list.")
    command.set_defaults(action=run)
