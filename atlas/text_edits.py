"""Bound line comparisons and retain exact source positions for review navigation."""
from difflib import SequenceMatcher


def line_ranges(left, right, max_cells=2_000_000):
    start = 0
    while start < min(len(left),len(right)) and left[start] == right[start]:
        start += 1
    a, b = len(left), len(right)
    while start < a and start < b and left[a-1] == right[b-1]:
        a -= 1
        b -= 1
    if start == a == b:
        return [], False
    if (a-start)*(b-start) > max_cells:
        return [[start,a,start,b]], True
    matcher = SequenceMatcher(None,left[start:a],right[start:b],autojunk=False)
    return [[start+i,start+j,start+k,start+m] for op,i,j,k,m in matcher.get_opcodes() if op != "equal"], False


def source_lines(definition):
    return definition["source"].removesuffix("\n").split("\n") if definition else []


def function_edits(base, head):
    left, right = source_lines(base), source_lines(head)
    spans, coarse = line_ranges(left, right, max_cells=1_000_000)
    regions = []
    for a,b,c,d in spans:
        # A byte coordinate refers to a character present on its own side. A pure
        # insertion or deletion can have an empty side or fall after its last byte.
        prefix = None
        if b-a == d-c == 1:
            prefix = next((i for i,(x,y) in enumerate(zip(left[a], right[c])) if x != y), min(len(left[a]),len(right[c])))
        pair = {}
        for side, fn, lines, lo, hi in (("base",base,left,a,b),("head",head,right,c,d)):
            if hi == lo:
                continue
            site = dict(line=fn["line"]+lo, end_line=fn["line"]+hi-1)
            line_col = fn.get("column") if lo == 0 else 1
            if line_col and prefix is not None and prefix < len(lines[lo]):
                site["column"] = line_col + len(lines[lo][:prefix].encode())
            pair[side] = site
        regions.append(pair)
    return dict(coarse=coarse, regions=regions)


# The comparison reparses only changed RHS syntax. These bounds apply to one review.
MAX_FUNCTION_BYTES = 256 * 1024
MAX_REVIEW_BYTES = 1024 * 1024
MAX_FUNCTION_PAIRS = 64
MAX_TOKENS = 65_536
MAX_TOKEN_CELLS = 250_000


class _NoTokenMap(ValueError):
    status = "unavailable"


class _TokenLimit(_NoTokenMap):
    status = "limited"


def _tokens(definition, library):
    from .analyze import Source, analyze_file, field, mask_script_comments, syntax_encoding

    def extract(data, root):
        source = Source(data)
        statements = [item for item in root if item.tag == "progn"]
        if len(statements) != 1:
            raise _NoTokenMap("The excerpt did not parse as a single assignment.")
        expr = field(statements[0], "output")
        rhs = field(expr, "parameter2")
        if rhs is None or syntax_encoding(source, rhs)[0] != definition["shape_digest"]:
            raise _NoTokenMap("The excerpt did not reproduce the indexed right-hand syntax.")

        masked = mask_script_comments(data)
        visible = data
        if masked != data:
            # The grammar removes standalone script comment lines, retaining line numbers.
            # Restore each omitted line's width so byte offsets refer to the original blob.
            raw_lines, masked_lines = data.split(b"\n"), masked.split(b"\n")
            if len(raw_lines) != len(masked_lines):
                raise ValueError("Masked q source changed the number of lines")
            visible = b"\n".join(live if live == raw else b" " * len(raw)
                                 for raw, live in zip(raw_lines, masked_lines))
        tokens = []

        def offset(node, row, col):
            return source.offsets[int(node.attrib[row])] + int(node.attrib[col])

        def add(tag, start, end):
            if end > start:
                if len(tokens) == MAX_TOKENS:
                    raise _TokenLimit(f"The function exceeded {MAX_TOKENS:,} executable tokens.")
                tokens.append(((tag, data[start:end]), start, end))

        def gap(markup, start, end):
            # XML prints the grammar's anonymous tokens between its named children.
            # Verify their actual bytes before using an original-source coordinate.
            words = (markup or "").split()
            if not words:
                return
            for word in words:
                token = word.encode("utf-8")
                while start < end and visible[start] in b" \t\r\n":
                    start += 1
                if not visible.startswith(token, start, end):
                    raise _NoTokenMap("An anonymous grammar token could not be located in the original bytes.")
                add("", start, start + len(token))
                start += len(token)
            if visible[start:end].strip():
                raise _NoTokenMap("The anonymous grammar tokens did not cover the original source gap.")

        def walk(node):
            start = offset(node, "srow", "scol")
            end = offset(node, "erow", "ecol")
            if node.tag in {"comment", "comment_block", "newline_extra"}:
                return
            if node.tag in {"variable", "symbol", "char", "string"} or (
                    not len(node) and node.tag not in {"parameter_pass", "func_body", "list_definition", "func_definition"}):
                add(node.tag, start, end)
                return
            markup = node.text
            for child in node:
                gap(markup, start, offset(child, "srow", "scol"))
                walk(child)
                start = offset(child, "erow", "ecol")
                markup = child.tail
            gap(markup, start, end)

        walk(rhs)
        return {"tokens": tokens, "offsets": source.offsets}

    result = analyze_file(definition["source"].encode("utf-8"), library, extractor=extract)
    if "tokens" not in result:
        raise _NoTokenMap("The isolated excerpt was withheld by the q grammar.")
    return result["tokens"], result["offsets"]


def _token_site(definition, offsets, first, last):
    from bisect import bisect_right

    def point(byte):
        row = bisect_right(offsets, byte) - 1
        return definition["line"] + row, byte - offsets[row] + (definition["column"] if row == 0 else 1)

    line, column = point(first[1])
    end_line, end_column = point(last[2])
    return dict(line=line, column=column, end_line=end_line, end_column=end_column)


def _first_run(base, head, maps):
    left, right = ([token[0] for token in stream] for stream, _ in maps)
    start = 0
    while start < min(len(left), len(right)) and left[start] == right[start]:
        start += 1
    a, b = len(left), len(right)
    while start < a and start < b and left[a - 1] == right[b - 1]:
        a -= 1
        b -= 1
    if a == b == start:
        return dict(status="structure-only", reason="The indexed tree changed with identical token spellings and kinds.")
    if (a - start) * (b - start) > MAX_TOKEN_CELLS:
        return dict(status="limited", reason=f"The unmatched token regions exceeded {MAX_TOKEN_CELLS:,} alignment cells.")
    matcher = SequenceMatcher(None, left[start:a], right[start:b], autojunk=False)
    kind, i, j, k, m = next(op for op in matcher.get_opcodes() if op[0] != "equal")
    result = dict(status="changed", operation=kind)
    for side, definition, (tokens, offsets), lo, hi in (
            ("base", base, maps[0], start + i, start + j),
            ("head", head, maps[1], start + k, start + m)):
        if lo < hi:
            result[side] = dict(_token_site(definition, offsets, tokens[lo], tokens[hi - 1]), tokens=hi - lo)
        elif tokens:
            pos = lo if lo < len(tokens) else lo - 1
            relation = "next token" if lo < len(tokens) else "previous token"
            result[side + "_context"] = dict(_token_site(definition, offsets, tokens[pos], tokens[pos]), relation=relation)
    return result


def add_executable_edits(changes, library):
    count = used = 0
    for change in changes:
        old, new = change["base"], change["head"]
        edits = change["source_edits"]
        if old is None or new is None:
            definition = old or new
            side = "base" if old else "head"
            edits["executable"] = dict(status="definition-removed" if old else "definition-added",
                                       **{side: dict(line=definition["line"], column=definition["column"])})
            continue
        if not old.get("shape_digest") or not new.get("shape_digest"):
            edits["executable"] = dict(status="unavailable", reason="The definition lacks an indexed syntax fingerprint.")
            continue
        if old["shape_digest"] == new["shape_digest"]:
            edits["executable"] = dict(status="same-syntax")
            continue
        sizes = [len(definition["source"].encode("utf-8")) for definition in (old, new)]
        reason = None
        if max(sizes) > MAX_FUNCTION_BYTES:
            reason = f"A function exceeded the {MAX_FUNCTION_BYTES:,}-byte source limit."
        elif count >= MAX_FUNCTION_PAIRS:
            reason = f"This review reached its limit of {MAX_FUNCTION_PAIRS} reparsed function pairs."
        elif used + sum(sizes) > MAX_REVIEW_BYTES:
            reason = f"Reparsing this pair would exceed the {MAX_REVIEW_BYTES:,}-byte review limit."
        if reason:
            edits["executable"] = dict(status="limited", reason=reason)
            continue
        used += sum(sizes)
        count += 1
        try:
            maps = [_tokens(definition, library) for definition in (old, new)]
            edits["executable"] = _first_run(old, new, maps)
        except _NoTokenMap as exc:
            edits["executable"] = dict(status=exc.status, reason=str(exc))


def token_jump(executable, side):
    if executable.get("status") != "changed":
        return None
    if point := executable.get(side):
        verb = {"insert": "inserted", "delete": "removed", "replace": "changed"}[executable["operation"]]
        return f"first {verb} q token", point
    if point := executable.get(side + "_context"):
        return f'{point["relation"]} beside edit', point
    return None
