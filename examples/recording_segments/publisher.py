"""Publish a prepared q packet as an immutable file, then durably update the local v2 manifest."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile


def encoded(document):
    return (json.dumps(document,sort_keys=True,indent=2,ensure_ascii=False)+"\n").encode()


def receipt(data):
    return dict(bytes=len(data),sha256=sha256(data).hexdigest())


@contextmanager
def directory_lock(path):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        yield fd
    finally:
        os.close(fd)


def sync_new(path, data, parentfd, *, replace=False):
    """Sync an owned temporary file, publish its name on the same filesystem and sync the directory."""
    with NamedTemporaryFile(dir=path.parent,prefix=".pending-",delete=False) as tmp:
        temp=Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            if replace:
                os.replace(temp,path)
            else:
                try:
                    os.link(temp,path)
                except FileExistsError:
                    with path.open("rb") as existing:
                        if existing.read()!=data:
                            raise ValueError("Immutable destination already has different bytes.")
                        os.fsync(existing.fileno())
        finally:
            temp.unlink(missing_ok=True)
    os.fsync(parentfd)


def initialize(root, run):
    """Create one manifest with no acknowledged streams. An existing run may be reopened via publish()."""
    if run.get("schema_version")!=2 or run.get("streams")!=[]:
        raise ValueError("Initialize a v2 manifest with an empty stream list.")
    # An existing parent must already be durable. Checkpoints sync files and entries inside this directory.
    root.mkdir()
    with directory_lock(root.parent) as parent:
        os.fsync(parent)
    with directory_lock(root) as fd:
        sync_new(root/"manifest.json",encoded(run),fd)


def unpack(packet):
    lines=packet["lines"]
    if not isinstance(lines,list) or not lines or any(not isinstance(s,str) or "\n" in s or "\r" in s for s in lines):
        raise ValueError("Expected complete single-line JSON strings.")
    footer=json.loads(lines[-1])
    if footer.get("record") not in {"checkpoint-v2","finish-v2"} or footer["segment"]!=packet["segment"]:
        raise ValueError("Expected matching segment footer.")
    token=json.loads(packet["token"])
    if not isinstance(token.get("session"),str) or not 0<len(token["session"].encode())<=256:
        raise ValueError("Prepared packet needs a bounded writer session.")
    if token["footer"]!=footer:
        raise ValueError("Prepared acknowledgement token and footer differ.")
    return ("\n".join(lines)+"\n").encode("utf-8"),footer


def publish(root, pid, label, packet):
    """Supply the token and actual file bytes after the immutable segment and manifest have been synced."""
    data,footer=unpack(packet)
    number=footer["segment"]
    if not re.fullmatch(r"[A-Za-z0-9_@.-]{1,128}",pid) or pid in {".",".."}:
        raise ValueError("Use a bounded process-instance identifier safe for local filenames.")
    if type(number) is not int or number<1:
        raise ValueError("Invalid segment number.")
    name=f"{pid}.{number:06d}.jsonl"
    descriptor={"log":name,**receipt(data)}
    with directory_lock(root) as fd:
        manifest_path=root/"manifest.json"
        manifest=json.loads(manifest_path.read_bytes())
        if manifest["run_id"]!=footer["run_id"] or pid!=footer["process"] or manifest["schema_version"]!=2:
            raise ValueError("Prepared segment does not belong to this run and process.")
        streams=manifest["streams"]
        selected=[s for s in streams if s["id"]==pid]
        if selected:
            stream,=selected
            if stream["label"]!=label:
                raise ValueError("Existing process label differs.")
        else:
            stream=dict(id=pid,label=label,segments=[])
            streams.append(stream)
        previous=stream["segments"]
        owner=root/(".writer-"+pid+".json")
        binding=encoded(dict(run_id=footer["run_id"],process=pid,session=json.loads(packet["token"])["session"]))
        if owner.exists():
            if owner.read_bytes()!=binding:
                raise ValueError("Process identifier belongs to a different writer session.")
        elif previous:
            raise ValueError("Existing stream has no local writer ownership record.")
        if number<=len(previous):
            if previous[number-1]!=descriptor:
                raise ValueError("Registered segment has a different receipt.")
            durable=(root/name).read_bytes()
            if durable!=data:
                raise ValueError("Registered file differs from its prepared bytes.")
            # A previous attempt might have renamed the manifest then failed its final directory sync.
            os.fsync(fd)
            return packet["token"],durable
        if number!=len(previous)+1:
            raise ValueError("Cannot publish a segment out of order.")
        first=1
        if previous:
            old=previous[-1]
            old_bytes=(root/old["log"]).read_bytes()
            if receipt(old_bytes)!={k:old[k] for k in ("bytes","sha256")}:
                raise ValueError("Previous segment bytes differ from its manifest receipt.")
            boundary=json.loads(old_bytes.splitlines()[-1])
            if boundary["record"]=="finish-v2":
                raise ValueError("Cannot append to a finished process stream.")
            first=boundary["last_seq"]+1
        if footer["first_seq"]!=first or footer["last_seq"]<first-1:
            raise ValueError("Attempt interval does not follow the preceding segment.")
        if not owner.exists():
            sync_new(owner,binding,fd)
        sync_new(root/name,data,fd)
        previous.append(descriptor)
        sync_new(manifest_path,encoded(manifest),fd,replace=True)
        durable=(root/name).read_bytes()
        if durable!=data:
            raise ValueError("Published bytes differ from the prepared segment.")
    return packet["token"],durable
