"""Protect already-recorded connection labels in a new offline trace envelope and retain input checksums."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from atlas.cli import canonical
from atlas.evidence import artifact_receipt
from atlas.import_trace import build_capture
from atlas.repository import AtlasError, resolve
from atlas.runtime import validate_trace


def write(path, obj):
    data = canonical(obj).encode("utf-8")
    path.write_bytes(data)
    return artifact_receipt(data)


def upgrade(path, destination, repo):
    raw = path.read_bytes()
    doc = json.loads(raw)
    if not isinstance(doc, dict) or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1:
        raise ValueError("Supply the original v1 capture or v1 probe manifest.")
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a fresh output directory to preserve the original evidence.")
    revision = resolve(repo,doc["revision"])
    destination.parent.mkdir(exist_ok=True,parents=True)
    receipt = dict(revision=revision,original=artifact_receipt(raw),streams=[])
    with TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)/"protected"
        stage.mkdir()
        if doc.get("kind") == "atlas-trace":
            output = dict(doc,schema_version=2)
        elif "kind" not in doc and isinstance(doc.get("streams"),list):
            spec = dict(doc,schema_version=2,streams=[])
            seen = set()
            for i, stream in enumerate(doc["streams"]):
                label = stream["id"]
                src = (path.parent/stream["log"]).resolve()
                if src in seen:
                    raise ValueError("Each process must have a separate raw stream.")
                seen.add(src)
                data = src.read_bytes()
                lines = []
                for line in data.splitlines():
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if record["record"] == "event":
                        record["record"] = "event-v2"
                    elif record["record"] not in ("finish","profile"):
                        raise ValueError("Use an original v1 raw event, finish or profile record.")
                    lines.append(json.dumps(record,sort_keys=True,ensure_ascii=False)+"\n")
                protected = "".join(lines).encode("utf-8")
                name = f"stream-{i:04d}.jsonl"
                (stage/name).write_bytes(protected)
                spec["streams"].append(dict(stream,log=name))
                receipt["streams"].append(dict(process=label,original=artifact_receipt(data),protected=artifact_receipt(protected)))
            receipt["manifest"] = write(stage/"manifest.json",spec)
            output = build_capture(stage/"manifest.json",repo,revision)
        else:
            raise ValueError("Unrecognized v1 capture or probe manifest.")
        validate_trace(output,revision,repo=repo)
        if not any(e.get("connection") and e["kind"] in {"send","receive"} for e in output["events"]):
            raise ValueError("No recorded transport generation survives in this input. Recover the original labelled producer evidence.")
        receipt["trace"] = write(stage/"trace.json",output)
        write(stage/"upgrade-receipt.json",receipt)
        stage.rename(destination)
    return receipt


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input",type=Path)
    parser.add_argument("--repo",required=True,type=Path)
    parser.add_argument("--out",required=True,type=Path)
    opts=parser.parse_args()
    try:
        print(canonical(upgrade(opts.input,opts.out,opts.repo)),end="")
    except (AtlasError,OSError,ValueError,TypeError,KeyError) as exc:
        parser.exit(1,f"{exc}\n")
