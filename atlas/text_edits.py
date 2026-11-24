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
