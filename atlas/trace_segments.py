"""Verify the bytes, sequence intervals and producer identity of a closed q recording segment."""
from hashlib import sha256
import json
import re

from .repository import AtlasError

TRAILERS = {"checkpoint-v2", "finish-v2"}
HASH = re.compile(r"[0-9a-f]{64}")


def integer(value, minimum):
    return type(value) is int and minimum <= value <= 2**63 - 1


def receipt(value):
    if (not isinstance(value, dict) or not integer(value.get("bytes"), 0)
            or not isinstance(value.get("sha256"), str) or not HASH.fullmatch(value["sha256"])):
        raise AtlasError("A probe receipt needs the original byte count and lowercase SHA-256.")
    return {"bytes": value["bytes"], "sha256": value["sha256"]}


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise AtlasError("Duplicate JSON field in probe input.")
    return result


def interval(part, ordinal, first, final_allowed):
    if not isinstance(part, dict) or not integer(part.get("segment"), 1) or part["segment"] != ordinal:
        raise AtlasError(f"Expected recording segment {ordinal}.")
    if not integer(part.get("first_seq"), 1) or part["first_seq"] != first:
        raise AtlasError(f"Segment {ordinal} must start at sequence {first}.")
    if not integer(part.get("last_seq"), first - 1) or not integer(part.get("dropped"), 0):
        raise AtlasError(f"Invalid sequence range or drop count for segment {ordinal}.")
    if type(part.get("complete")) is not bool or (part["complete"] and not final_allowed):
        raise AtlasError("A finish record belongs at the end of the final supplied segment.")
    return {k: part[k] for k in ("segment", "first_seq", "last_seq", "dropped", "complete")}


def checked_loss(part, count):
    missing = part["last_seq"] - part["first_seq"] + 1 - count
    if missing < part["dropped"]:
        raise AtlasError(f'Segment {part["segment"]} claims more drops than missing sequence positions.')
    return missing


def records(parts, paths, pid, run_id, summaries):
    first = 1
    for ordinal, (part, path) in enumerate(zip(parts, paths), 1):
        expected = receipt(part)
        count, last, size = 0, first - 1, 0
        checksum, trailer = sha256(), None
        with path.open("rb") as stream:
            for number, raw in enumerate(stream, 1):
                size += len(raw)
                if size > expected["bytes"]:
                    raise AtlasError(f"{path.name} exceeds its declared byte count.")
                checksum.update(raw)
                if not raw.strip():
                    continue
                try:
                    if trailer is not None:
                        raise AtlasError("Unexpected record after the segment trailer.")
                    row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
                    if not isinstance(row, dict):
                        raise AtlasError("Expected a probe record object.")
                    kind = row.get("record")
                    if kind in TRAILERS:
                        if row.get("run_id") != run_id or row.get("process") != pid:
                            raise AtlasError("Recording segment belongs to a different run or process.")
                        trailer = interval(dict(row, complete=kind == "finish-v2"), ordinal, first, ordinal == len(parts))
                        if last > trailer["last_seq"]:
                            raise AtlasError("An event lies beyond the segment's last attempted sequence.")
                        checked_loss(trailer, count)
                    elif kind in ("event-v2", "profile"):
                        if row.get("run_id", run_id) != run_id or row.get("process", pid) != pid:
                            raise AtlasError("Recording row belongs to a different run or process.")
                        if kind == "event-v2":
                            seq = row.get("seq")
                            if not integer(seq, last + 1):
                                raise AtlasError("Expected increasing event sequences within this segment's interval.")
                            last = seq
                            count += 1
                        yield path, number, row
                    else:
                        raise AtlasError("A recording segment requires v2 events, profiles and a v2 segment trailer.")
                except (ValueError, TypeError) as exc:
                    raise AtlasError(f"{path.name}:{number}: {exc}") from exc
        if size != expected["bytes"] or checksum.hexdigest() != expected["sha256"]:
            raise AtlasError(f"Byte receipt differs for recording segment {ordinal} ({path.name}).")
        if trailer is None:
            raise AtlasError(f"Recording segment {ordinal} lacks its closing checkpoint or finish record.")
        first = trailer["last_seq"] + 1
        summaries.append(dict(trailer, artifact=expected))


def validate_index(rows, stream, event_sequences, version):
    """Recheck accounting from a normalized capture without requiring the raw segments again."""
    if version != 2 or not isinstance(rows, list) or not rows:
        raise AtlasError("Stored recording segments require a v2 trace and a nonempty segment index.")
    first, drops = 1, 0
    seqs = iter(sorted(event_sequences))
    seq = next(seqs, None)
    result = []
    for ordinal, raw in enumerate(rows, 1):
        part = interval(raw, ordinal, first, ordinal == len(rows))
        part["artifact"] = receipt(raw.get("artifact"))
        count = 0
        while seq is not None and seq <= part["last_seq"]:
            count += 1
            seq = next(seqs, None)
        part["missing"] = checked_loss(part, count)
        part["recorded"] = count
        drops += part["dropped"]
        first = part["last_seq"] + 1
        result.append(part)
    totals = first - 1, drops, result[-1]["complete"]
    if seq is not None or totals != (stream["last_seq"], stream["dropped"], stream["complete"]):
        raise AtlasError("Recording segment coverage disagrees with the normalized process summary.")
    return result
