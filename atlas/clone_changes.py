"""Compare q source fingerprint memberships across two immutable revisions."""

from collections import defaultdict
from functools import lru_cache
from hashlib import sha256

from .clone_statements import MIN_STATEMENTS, MIN_TOKENS
from .test_plan import RunIndex, side_plan

MAX_GROUPS = 32
MAX_OWNERS = 12
MAX_RANGES = 3
MAX_EXCERPT = 480
MAX_EVIDENCE = 6
MAX_STATEMENTS = 150_000
MAX_FUNCTIONS = 100_000
BLOCK = "three exact statements"


def _index(snap, include_functions, include_blocks):
    buckets = defaultdict(lambda: defaultdict(list))
    if include_functions:
        for owner, d in snap.definitions.items():
            if d.get("shape_size", 0) >= 8 and d.get("shape_digest"):
                method = "parameter-normalized function" if d.get("clone_digest") else "exact function syntax"
                fingerprint = d.get("clone_digest") or d["shape_digest"]
                buckets[method, fingerprint][owner].append(None)
    if include_blocks:
        for owner, segments in snap.clone_statements.items():
            for j, seg in enumerate(segments):
                for i in range(len(seg) - MIN_STATEMENTS + 1):
                    window = seg[i : i + MIN_STATEMENTS]
                    if sum(r[1] for r in window) < MIN_TOKENS:
                        continue
                    digests = tuple(r[0] for r in window)
                    if len(set(digests)) > 1:
                        # Digests have fixed length, so concatenation preserves statement boundaries.
                        buckets[BLOCK, digests][owner].append((j, i))
    return buckets


def _qualified(method, bucket):
    return len(bucket) >= 2 and (method != BLOCK or len({key[1] for key in bucket}) >= 2)


def _coords(rows):
    return [rows[0][2], rows[0][3], rows[-1][4], rows[-1][5]]


def _between_anchors(origin, other, pos):
    """Identify the region between two unique unchanged neighbours in either revision."""
    seg, at = pos
    left = origin[seg][at - 1][0] if at else None
    end = at + MIN_STATEMENTS
    right = origin[seg][end][0] if end < len(origin[seg]) else None
    # A segment edge surrounded by a nested lambda/empty statement is not a function boundary.
    if (left is None or right is None) and (len(origin) != 1 or len(other) != 1):
        return None

    def anchored(digest, edge):
        if digest is None:
            return (0, -1) if edge == "start" else (0, len(other[0]))
        if sum(r[0] == digest for g in origin for r in g) != 1:
            return None
        positions = [(j, i) for j, g in enumerate(other) for i, r in enumerate(g) if r[0] == digest]
        return positions[0] if len(positions) == 1 else None

    a, b = anchored(left, "start"), anchored(right, "end")
    if not a or not b or a[0] != b[0] or a[1] + 1 >= b[1]:
        return None
    # Without either outside statement there is no anchor independent of the containing definition.
    if left is None and right is None:
        return None
    return other[a[0]][a[1] + 1 : b[1]]


def _source(snap, owner, coords, kind):
    path, name = owner
    a, b, c, d = coords
    lines = snap.source_lines.get(path, [])
    data = []
    length = 0
    complete = True
    for number in range(a, c + 1):
        if number > len(lines):
            complete = False
            break
        raw = lines[number - 1].encode("utf-8")
        if number == c:
            raw = raw[: d - 1]
        if number == a:
            raw = raw[b - 1 :]
        text = raw.decode("utf-8")
        if data:
            length += 1
        remaining = MAX_EXCERPT - length
        data.append(text[: max(0, remaining)])
        length += len(text)
        if length > MAX_EXCERPT or length == MAX_EXCERPT and number < c:
            complete = False
            break
    return dict(
        kind=kind,
        line=a,
        column=b,
        end_line=c,
        end_column=d,
        excerpt="\n".join(data)[:MAX_EXCERPT],
        excerpt_truncated=not complete,
    )


def _side(snap, other, owner, method, own, opposite, evidence):
    path, name = owner
    d = snap.definitions.get(owner)
    omit = method == BLOCK and owner in snap.clone_omissions
    reasons = []
    if path in snap.unavailable:
        reasons.append("file analysis unavailable")
    if owner in snap.duplicates:
        reasons.append("repeated binding in this file")
    if d is None and owner in snap.runtime_bindings:
        reasons.append("runtime assignment without a unique named definition")
    if omit:
        reasons.append("statement extraction bound reached")
    if not d:
        state = "unresolved" if reasons else "definition absent" if path in snap.blobs else "file absent"
        return dict(state=state, blob=snap.blobs.get(path), limitations=reasons, ranges=[], occurrences=0)
    if d.get("reassigned_in_file") or d.get("conditionally_reassigned"):
        reasons.append("another assignment may replace the binding")
    if d.get("ambiguous"):
        reasons.append("other source definitions share this qualified name")
    full = [d[k] for k in ("line", "column", "end_line", "end_column")]
    segments = snap.clone_statements.get(owner, [])
    if method != BLOCK:
        ranges = [_source(snap, owner, full, "definition")]
    elif own:
        ranges = [
            _source(snap, owner, _coords(segments[j][i : i + MIN_STATEMENTS]), "matching statements")
            for j, i in own[:MAX_RANGES]
        ]
    else:
        coords = None
        if len(opposite) == 1 and segments and not omit:
            region = _between_anchors(other.clone_statements[owner], segments, opposite[0])
            coords = _coords(region) if region else None
        ranges = [
            _source(
                snap,
                owner,
                coords or full,
                "between unique source anchors" if coords else "containing definition only",
            )
        ]
    return dict(
        state="unresolved" if omit else "indexed",
        blob=snap.blobs.get(path),
        processes=d["processes"],
        capabilities=d["capabilities"],
        occurrences=len(own),
        omitted_ranges=max(0, len(own) - MAX_RANGES),
        ranges=ranges,
        limitations=reasons,
        tests=evidence(owner),
    )


def _test_lookup(snap, run, side):
    index = RunIndex(snap, run)

    @lru_cache(maxsize=MAX_GROUPS * MAX_OWNERS)
    def evidence(owner):
        path, name = owner
        # No impact walk is needed for a direct source/test association.
        change = {"path": path, "name": name, side: snap.definitions[owner], "status": "source comparison"}
        plan = side_plan(index, change, side, {}, {})

        def trim(rows):
            return rows[:MAX_EVIDENCE]

        direct = [dict(id=t, status=index.tests[t].get("status")) for t in trim(plan["direct"])]
        return dict(
            state=plan["state"],
            run_id=(run or {}).get("run_id"),
            revision_binding=index.binding,
            direct=direct,
            declared=[dict(id=t["id"]) for t in trim(plan["declarations"])],
            unresolved=trim(plan["unresolved_hits"]),
            omitted=sum(
                max(0, len(plan[k]) - MAX_EVIDENCE) for k in ("direct", "declarations", "unresolved_hits")
            ),
        )

    return evidence


def _disposition(owner, base, head, a, b):
    if owner in a and owner in b:
        d, e = base.definitions[owner], head.definitions[owner]
        if len(a[owner]) != len(b[owner]):
            return "occurrence count changed"
        return (
            "sibling source unchanged"
            if d["digest"] == e["digest"]
            else "still matches in an edited definition"
        )
    snap, side = (head, "head") if owner in a else (base, "base")
    if (
        owner in snap.duplicates
        or owner[0] in snap.unavailable
        or owner in snap.runtime_bindings
        and owner not in snap.definitions
    ):
        return side + " binding unresolved"
    if owner not in snap.definitions:
        if owner in a:
            return "file removed" if owner[0] not in snap.blobs else "named definition absent at head"
        return "file added" if owner[0] not in snap.blobs else "named definition added at head"
    return "no longer matches" if owner in a else "now matches"


def _updated_group(method, owners, base, head, before, after):
    """Check that the same owners still share the new syntax at corresponding source ranges."""
    if len(owners) > MAX_OWNERS or any(len(positions) != 1 for positions in owners.values()):
        return None
    target = None
    for owner, positions in owners.items():
        current = head.definitions.get(owner)
        if current is None:
            return None
        if method != BLOCK:
            if current.get("shape_size", 0) < 8:
                return None
            fp = (
                ("parameter-normalized function", current["clone_digest"])
                if current.get("clone_digest")
                else ("exact function syntax", current["shape_digest"])
            )
        else:
            segments = head.clone_statements.get(owner)
            if not segments:
                return None
            region = _between_anchors(base.clone_statements[owner], segments, positions[0])
            if not region or len(region) != MIN_STATEMENTS:
                return None
            fp = method, tuple(r[0] for r in region)
        if target is not None and fp != target:
            return None
        target = fp
    matches = after.get(target, {})
    if (
        len(matches) != len(owners)
        or matches.keys() != owners.keys()
        or any(len(sites) != 1 for sites in matches.values())
        or before.get(target)
    ):
        return None
    return target


def _fingerprint(fp):
    return sha256("".join(fp).encode()).hexdigest() if isinstance(fp, tuple) else fp


def compare(base, head, evidence):
    if not (base.definitions or head.definitions or base.duplicates or head.duplicates):
        return None
    include_functions = max(len(s.definitions) for s in (base, head)) <= MAX_FUNCTIONS
    totals = [sum(len(seg) for segs in s.clone_statements.values() for seg in segs) for s in (base, head)]
    include_blocks = max(totals) <= MAX_STATEMENTS
    limits = []
    if not include_blocks:
        limits.append(f"Block comparison withheld beyond {MAX_STATEMENTS} indexed statements per revision.")
    if not include_functions:
        limits.append(
            f"Function comparison withheld beyond {MAX_FUNCTIONS} indexed definitions per revision."
        )
    for side, s in (("base", base), ("head", head)):
        if s.clone_omissions:
            limits.append(
                f"{side} omitted {len(s.clone_omissions)} oversized or budget-limited statement bodies."
            )
    before, after = (_index(s, include_functions, include_blocks) for s in (base, head))
    candidates = []
    for key in before.keys() | after.keys():
        method, fp = key
        a, b = before.get(key, {}), after.get(key, {})
        qa, qb = _qualified(method, a), _qualified(method, b)
        if not (qa or qb):
            continue
        if a.keys() == b.keys() and all(len(sites) == len(b[k]) for k, sites in a.items()):
            continue
        rank = 0 if qa and not qb else 1 if qa else 2
        candidates.append((rank, 0 if method != BLOCK else 1, min(a.keys() | b.keys()), method, fp))
    candidates.sort()
    paired = {}
    absorbed = set()
    for rank, _, _, method, fp in candidates[:MAX_GROUPS]:
        key = method, fp
        if rank == 0 and not after.get(key):
            match = _updated_group(method, before[key], base, head, before, after)
            if match:
                paired[key] = match
                absorbed.add(match)
    candidates = [r for r in candidates if (r[3], r[4]) not in absorbed]
    if not candidates and not limits:
        return None
    tests = [_test_lookup(s, evidence.get(side), side) for side, s in (("base", base), ("head", head))]
    groups = []
    for rank, _, _, method, fp in candidates[:MAX_GROUPS]:
        successor = paired.get((method, fp), (method, fp))
        together = successor != (method, fp)
        a, b = before.get((method, fp), {}), after.get(successor, {})
        keys = a.keys() | b.keys()
        # Reserve space for changed sites and still-matching siblings even in large templates.
        altered, retained = [], []
        for k in sorted(keys):
            state = "edited here and still matches sibling" if together else _disposition(k, base, head, a, b)
            (retained if state == "sibling source unchanged" else altered).append((k, state))
        reserve = min(3, len(retained), max(0, MAX_OWNERS - 1))
        limit = min(len(altered), MAX_OWNERS - reserve)
        visible = altered[:limit] + retained[: MAX_OWNERS - limit]
        members = []
        for owner, state in visible:
            x, y = a.get(owner, []), b.get(owner, [])
            if method == BLOCK and (
                (owner in base.clone_omissions and not x) or (owner in head.clone_omissions and not y)
            ):
                state = "statement comparison unavailable"
            members.append(
                dict(
                    path=owner[0],
                    name=owner[1],
                    disposition=state,
                    base=_side(base, head, owner, method, x, y, tests[0]),
                    head=_side(head, base, owner, method, y, x, tests[1]),
                )
            )
        change = (
            "edited together" if together else ("formerly shared", "membership changed", "newly shared")[rank]
        )
        unresolved = any(
            (
                k not in b
                and (
                    k[0] in head.unavailable
                    or k in head.duplicates
                    or method == BLOCK
                    and k in head.clone_omissions
                )
            )
            or (
                k not in a
                and (
                    k[0] in base.unavailable
                    or k in base.duplicates
                    or method == BLOCK
                    and k in base.clone_omissions
                )
            )
            for k in keys
        )
        groups.append(
            dict(
                method=method,
                fingerprint=_fingerprint(fp),
                head_fingerprint=_fingerprint(successor[1]),
                change=change,
                coverage_uncertain=unresolved,
                owners_base=len(a),
                owners_head=len(b),
                occurrences_base=sum(map(len, a.values())),
                occurrences_head=sum(map(len, b.values())),
                members=members,
                omitted_owners=len(keys) - len(members),
            )
        )
    return dict(groups=groups, omitted_groups=max(0, len(candidates) - len(groups)), limits=limits)
