"""Locate reported .Q.prf0 execution carets in verified UTF-8 lambda text."""
from bisect import bisect_right
from hashlib import sha256


def locate(frame, counts, snapshot):
    """Count recursive appearances at the same position once within a single sample."""
    data = offsets = None
    if frame.get("function"):
        start, col = frame["line"], frame["col"]
        d = snapshot.definitions[frame["path"], frame["function"]]
        lines = snapshot.source_lines[frame["path"]][start-1:d["end_line"]]
        fragments = [ln.encode("utf-8") for ln in lines]
        fragments[-1] = fragments[-1][:d["end_column"]-1]
        fragments[0] = fragments[0][col:]
        literal = b"\n".join(fragments)
        if sha256(literal).hexdigest() == frame["text_sha256"]:
            data = literal
            offsets = [0]
            for part in fragments[:-1]:
                offsets.append(offsets[-1] + len(part) + 1)
    locations = []
    for position, (inclusive, leaf) in sorted(counts.items()):
        row = dict(position=position if position >= 0 else None, inclusive=inclusive, self=leaf)
        if position < 0:
            row["status"] = "no native caret"
        elif data is None:
            row["status"] = "source text unverified"
        elif position >= len(data):
            row["status"] = "outside verified function text"
        elif data[position] in (10,13) or data[position] & 0xC0 == 0x80:
            row["status"] = "between lines or inside a UTF-8 character"
        else:
            i = bisect_right(offsets, position) - 1
            line = start + i
            column = (col if i == 0 else 0) + position - offsets[i] + 1
            segment = fragments[i]
            ix = position - offsets[i]
            right = segment[ix:ix+72].decode("utf-8", errors="ignore")
            before = segment[max(0,ix-72):ix].decode("utf-8", errors="ignore")
            row.update(status="source located", line=line, column=column,
                       before=("…" if ix > 72 else "") + before, at=right[0],
                       after=right[1:] + ("…" if len(segment) > ix+72 else ""))
        locations.append(row)
    return locations
