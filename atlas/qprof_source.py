"""Locate qprof closed-line groups within a verified original q literal."""
from hashlib import sha256
import string

from .analyze import Source, analyze_file, field
from .lineage import position
from .repository import blob_reader
from .workspace import grammar

# Outside quoted strings the pinned profiler preserves a separating space between
# these characters, plus a separator before minus following a closing bracket.
WORD = set(string.ascii_letters + string.digits + "_-`.:")
SKIP = {"comment", "comment_block", "newline_extra"}


def display(text, limit):
    """Predict the pinned profiler's leading display bytes on ordinary q syntax."""
    text = text.replace("\r\n", "\n").replace("\t", " ")
    out = []
    quoted = escaped = False
    i = 0
    while i < len(text):
        ch = text[i]
        if quoted:
            out.append(ch)
            if ch == '"' and not escaped:
                quoted = False
            escaped = ch == "\\" and not escaped
        elif ch == '"':
            out.append(ch)
            quoted, escaped = True, False
        elif ch in " \t":
            start = i
            while i + 1 < len(text) and text[i+1] in " \t":
                i += 1
            before = text[start-1] if start else ""
            after = text[i+1:i+2]
            if before in WORD and after in WORD or before in {")","]","}"} and after=="-":
                out.append(" ")
        else:
            out.append(ch)
        i += 1
    # qprof clips before replacing newline by a space and casting to a q symbol.
    prefix = "".join(out).encode()[:limit]
    try:
        return prefix.decode().replace("\n"," ").strip(" ")
    except UnicodeDecodeError:
        return None


def body_groups(source, fn, limit):
    body = field(fn, "body")
    if body is None:
        return {}
    comments = []
    for node in body.iter():
        if node.tag in {"comment", "comment_block"}:
            a = source.offsets[int(node.get("srow"))] + int(node.get("scol"))
            b = source.offsets[int(node.get("erow"))] + int(node.get("ecol"))
            comments.append((a,b))
    cursor = 0
    nodes = list(body)
    tokens = [n for n in nodes if n.tag not in SKIP]
    groups = {}
    first_line = int(fn.get("srow")) + 1
    native_line = 0
    branch = []
    for i, node in enumerate(tokens):
        if node.tag != "semicolon":
            branch.append(node)
        elif not branch:
            # Empty top-level expressions alter the native grouping.
            return {}
        last = i + 1 == len(tokens)
        delimiter = node.tag=="semicolon" and (last or int(tokens[i+1].get("srow")) > int(node.get("erow")))
        if not last and not delimiter:
            continue
        if not branch:
            return {}
        first, final = branch[0], branch[-1]
        # Strip only byte spans the source parser identifies as comments.
        raw = source.span(first, node).encode()
        start = source.offsets[int(first.get("srow"))] + int(first.get("scol"))
        while cursor < len(comments) and comments[cursor][0] < start + len(raw):
            a, b = comments[cursor]
            beg, end = a-start, b-start
            if 0 <= beg <= end <= len(raw):
                raw = raw[:beg] + bytes(10 if c==10 else 32 for c in raw[beg:end]) + raw[end:]
            cursor += 1
        loc = position(first)
        end = position(final)
        loc.update(end_line=end["end_line"], end_column=end["end_column"])
        groups[native_line] = dict(**loc, statements=[position(n) for n in branch],
                                   display=display(raw.decode(), limit))
        native_line = int(node.get("erow")) + 2 - first_line
        branch = []
    return groups


def binding(identity, src, snap):
    if not src:
        return "unmapped native filename", None
    path = src["path"]
    if not src["verified"]:
        return "source file digest differs or is unavailable", None
    if path in snap.unavailable:
        return "source analysis withheld", None
    definition = snap.definitions.get((path, identity["name"]))
    if not definition:
        return "no indexed named definition at mapped file", None
    if definition.get("ambiguous"):
        return "ambiguous or reassigned source binding", None
    location = definition.get("lambda_location")
    if not location or location["line"]!=identity["line"]:
        return "literal origin line differs or is unavailable", None
    if definition.get("processes") and identity["process"] not in definition["processes"]:
        return "producer role differs from the declared source process", None
    return "original lambda awaiting byte check", dict(path=path, blob=snap.blobs[path], source_sha256=src["sha256"],
                                                       text_sha256=definition["digest"], **location)


def locations(repo, snap, identities, limit, runtime):
    wanted = {}
    for name, doc in identities.items():
        site = doc.get("source")
        if site:
            key = (site["line"], site["column"])
            wanted.setdefault(site["path"], {})[key] = name
    mapped = {}
    if not wanted:
        return mapped
    with grammar() as library, blob_reader(repo) as read:
        for path, expected in sorted(wanted.items()):
            raw = read(snap.blobs[path])
            if sha256(raw).hexdigest()!=snap.hashes[path]:
                continue
            def capture(data, root):
                source = Source(data)
                for fn in root.iter("func_definition"):
                    loc = position(fn)
                    name = expected.get((loc["line"],loc["column"]))
                    if name is None:
                        continue
                    text = source.text(fn)
                    entry = identities[name]
                    declared = entry["identity"]["text_sha256"]
                    digest = sha256(text.encode()).hexdigest()
                    if digest != entry["source"]["text_sha256"]:
                        continue
                    if digest == declared:
                        match = "exact committed literal bytes"
                    elif (runtime == "q 4.1 2026.05.01" and
                          sha256(text.replace("\r\n","\n").replace("\n\t","\n ").encode()).hexdigest()==declared):
                        match = "q script loader normalized CRLF or first continuation tab"
                    else:
                        continue
                    entry["status"] = "matched original lambda"
                    entry["source"].update(identity_match=match, runtime_text_sha256=declared)
                    if any(n.tag in {"string","char"} and "\t" in source.text(n) for n in fn.iter()):
                        entry["notes"].append("qprof replaces physical tabs inside quoted strings with spaces during instrumentation. Measured code can return different values.")
                    mapped[name] = body_groups(source,fn,limit)
                return {}
            analyze_file(raw, library, extractor=capture)
    for doc in identities.values():
        if doc["status"] == "original lambda awaiting byte check":
            doc["status"] = "original lambda digest differs or its bytes are unavailable"
            doc.pop("source", None)
    return mapped
