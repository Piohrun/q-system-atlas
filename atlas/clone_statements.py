"""Bounded fingerprints of three consecutive outer statements during ordinary q parsing."""

from hashlib import sha256

MIN_STATEMENTS = 3
MIN_TOKENS = 16
MAX_BODY = 1024
MAX_FILE = 16000


def segments(body):
    """Yield outer statements or barriers, following the standalone block search's syntax rules."""
    separated = False
    for node in body:
        if node.tag in {"comment", "comment_block", "newline_extra"}:
            continue
        if node.tag == "semicolon":
            if separated:
                yield None, False
            separated = True
            continue
        separated = False
        if any(n.tag == "func_definition" for n in node.iter()):
            yield None, True
        else:
            yield node, False


def capture(source, body, budget):
    """Return [digest, tokens, line, column, end line, end column] rows in barrier-separated segments."""
    from .analyze import syntax_bytes

    if len(body) < MIN_STATEMENTS:
        return [], False
    groups, current = [], []
    count = 0
    for node, _ in segments(body):
        if node is None:
            if current:
                groups.append(current)
            current = []
            continue
        count += 1
        if count > MAX_BODY or count > budget:
            return [], True
        current.append(node)
    if current:
        groups.append(current)
    if not any(len(g) >= MIN_STATEMENTS for g in groups):
        return [], False
    result = []
    for group in groups:
        rows = []
        for node in group:
            raw, tokens = syntax_bytes(source, node, statement=True)
            rows.append(
                [
                    sha256(raw).hexdigest(),
                    tokens,
                    *(1 + int(node.get(k)) for k in ("srow", "scol", "erow", "ecol")),
                ]
            )
        result.append(rows)
    return result, False
