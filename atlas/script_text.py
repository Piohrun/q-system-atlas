"""Read a UTF-8 q script or a byte-exact executable prefix ending at a verified standalone backslash."""
from hashlib import sha256
import re


def _terminator(data, first_invalid):
    """Conservative lexical proof for q scripts with an undecodable footer. Return byte end and line."""
    stack = []
    block = 0
    after_k_line = False
    cursor = 0
    for number, raw in enumerate(data[:first_invalid].split(b"\n"), 1):
        end = cursor + len(raw) + 1
        if end > first_invalid:
            return None
        cursor = end
        line = raw.removesuffix(b"\r")
        if any(c < 32 and c != 9 for c in line):
            return None
        marker = line.rstrip(b" \t")
        if block:
            # q nests block comments: a solitary slash inside one opens another.
            block += (marker == b"/") - (marker == b"\\")
            continue
        if marker in {b"/", b"\\"}:
            if stack:
                return None
            if marker == b"\\":
                return end, number
            block = 1
            continue
        if not marker or marker.lstrip(b" \t").startswith(b"/"):
            continue
        if after_k_line and line[:1] in (b" ", b"\t"):
            return None
        # q's k) prefix selects K for one expression. Accept only a complete
        # column-zero name assignment on one line, without strings, commands
        # or external-language prefixes. Indented K continuations are withheld.
        after_k_line = line.startswith(b"k)")
        if after_k_line:
            if stack or not re.fullmatch(rb"k\)[A-Za-z][\w.]*:[A-Za-z0-9_ .:$;@#+*/'!?=><,()\[\]{}|-]+", line):
                return None
            line = line[2:]
        elif re.match(rb"[A-Za-z][\w.]*\)|#!", line.lstrip(b" \t")):
            return None
        if line.startswith(b"\\"):
            # These system commands have q arguments or a simple literal namespace.
            # Other commands may interpret quoting, comment markers and delimiters differently.
            if stack or not re.match(rb"\\(?:d|ts?)(?=\s|:|$)", line):
                return None
        quoted = False
        i = 0
        while i < len(line):
            c = line[i]
            if quoted:
                if c == 92:
                    i += 1
                elif c == 34:
                    quoted = False
            elif c == 34:
                quoted = True
            elif c == 47 and (i == 0 or line[i - 1] in b" \t"):
                break
            elif c in b"([{":
                stack.append(c)
            elif c in b")]}":
                if not stack or stack.pop() != {41: 40, 93: 91, 125: 123}[c]:
                    return None
            i += 1
        # Avoid guessing across continued strings or an explicit trailing backslash.
        if quoted or (after_k_line and stack) or line[:i].rstrip(b" \t").endswith(b"\\"):
            return None
    return None


def read_q_text(data):
    if b"\x00" in data:
        return None, None
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError as exc:
        boundary = _terminator(data, exc.start)
        if boundary is None:
            return None, None
        end, line = boundary
        prefix = data[:end]
        return prefix.decode("utf-8"), dict(
            kind="terminated-script-prefix", parsed_bytes=end, raw_bytes=len(data), omitted_bytes=len(data)-end,
            terminator_line=line, first_omitted_line=line+1, raw_sha256=sha256(data).hexdigest(),
            parsed_sha256=sha256(prefix).hexdigest())


def prefix_message(info):
    return (f'Partial source. The UTF-8 script prefix ends at the standalone backslash on line {info["terminator_line"]}. '
            f'Bytes [0, {info["parsed_bytes"]}) of {info["raw_bytes"]} are available. '
            f'The {info["omitted_bytes"]}-byte footer is omitted.')
