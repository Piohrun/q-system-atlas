"""A bounded-display index into the full review, retaining both revisions' source and scope."""
from collections import Counter, defaultdict

from .index import labels
from .text_edits import token_jump

SIDES = ("base", "head")


def source_side(snap, path, point, reason, definition=None):
    if path not in snap.blobs:
        return None
    result = dict(blob=snap.blobs[path], source_sha256=snap.hashes.get(path), coverage="indexed",
                  processes=definition["processes"] if definition else labels(path,snap.config["processes"]),
                  capabilities=definition["capabilities"] if definition else [])
    if path in snap.unavailable:
        result["coverage"] = "analysis withheld"
    elif path in snap.partial_sources:
        result["coverage"] = "indexed through script terminator"
    if point and path not in snap.unreadable:
        lines = snap.source_lines.get(path, ())
        line = point["line"]
        if 1 <= line <= len(lines) and not (line==len(lines) and lines[-1]==""):
            result.update(line=line, anchor=reason)
            text = lines[line-1]
            raw = text.encode("utf-8")
            column = point.get("column")
            start = 0
            if column and 0 < column <= len(raw):
                result["column"] = column
                # Slice by characters only after locating the UTF-8 byte anchor.
                if len(text) > 180:
                    start = max(0, len(raw[:column-1].decode("utf-8")) - 64)
            result.update(excerpt=text[start:start+180], excerpt_start_column=len(text[:start].encode())+1,
                          excerpt_truncated=start>0 or len(text)>start+180, excerpt_continues=len(text)>start+180)
    return result


def change_kind(change):
    if change["status"] != "modified":
        return "definition"
    if change["basis"] == "Layout or comments changed":
        return "layout"
    before, after = change["base"], change["head"]
    if before["shape_digest"] == after["shape_digest"] or before["digest"] == after["digest"]:
        return "context"
    return "syntax"


def definition_row(change, index, snapshots):
    path = change["path"]
    row = dict(kind=change_kind(change), status=change["status"], path=path, symbol=change["name"],
               description=change["basis"], review=f"investigate-{index}")
    edits = change.get("source_edits", {})
    for side, snap in zip(SIDES, snapshots):
        definition = change.get(side)
        if not definition:
            row[side] = None
            continue
        jump = token_jump(edits.get("executable", {}), side)
        if jump:
            reason, point = jump
        else:
            point = next((pair[side] for pair in edits.get("regions", ()) if side in pair), None)
            if point:
                if "column" not in point and point["line"] == definition["line"]:
                    point = dict(point, column=definition.get("column",1))
                reason = "changed source text"
            else:
                point, reason = definition, "function declaration"
        row[side] = source_side(snap,path,point,reason,definition)
    return row


def first_columns(left, right):
    if left == right:
        return {}
    prefix = next((i for i,(a,b) in enumerate(zip(left,right)) if a!=b),min(len(left),len(right)))
    return {side:len(text[:prefix].encode("utf-8"))+1 for side,text in zip(SIDES,(left,right)) if prefix<len(text)}


def script_row(path, entry, timer, review_anchor, snapshots, source_path):
    points = {}
    for side in SIDES:
        rows = entry.get(side, ()) if entry else ()
        if rows:
            points[side] = dict(line=rows[0]["line"])
        elif entry and entry.get(side + "_omitted_start_line"):
            points[side] = dict(line=entry[side + "_omitted_start_line"])
        elif not entry and timer and timer.get(side):
            points[side] = {k:timer[side][0][k] for k in ("line","column")}
    if len(points) == 2:
        texts = [snap.source_lines[path][points[side]["line"]-1] for side,snap in zip(SIDES,snapshots)]
        for side,col in first_columns(*texts).items():
            points[side]["column"] = col
    row = dict(path=path,kind="top-level",symbol=None,status=source_path["change"],
               description="Timer configuration or callback changed" if timer else "Top-level q statements changed",
               review=review_anchor)
    if entry:
        row["statements"] = {side:dict(total=len(entry[side])+entry[side+"_omitted"], omitted=entry[side+"_omitted"])
                             for side in SIDES}
    for side,snap in zip(SIDES,snapshots):
        point = points.get(side)
        row[side] = source_side(snap,path,point,"changed top-level source")
    return row


def file_row(path, snapshots, source_path):
    withheld = any(path in snap.unavailable for snap in snapshots)
    row = dict(path=path,kind="file",symbol=None,git_status=source_path["change"],
               status="uncertain" if withheld else source_path["change"],
               description="Semantic analysis withheld on a revision" if withheld else "File bytes changed",
               review="gaps" if withheld else None)
    ranges = source_path["edits"]
    for side,idx,snap in zip(SIDES,(0,2),snapshots):
        point, reason = None, "file start"
        if ranges:
            edit = ranges[0]
            if edit[idx] < edit[idx+1]:
                point, reason = dict(line=edit[idx]+1), "first changed region"
        elif snap.source_lines.get(path) and path not in snap.unreadable:
            point = dict(line=1)
        row[side] = source_side(snap,path,point,reason)
    return row


def inventory(review, snapshots, source):
    rows = [definition_row(change,i,snapshots) for i,change in enumerate(review["changes"])]
    by_binding = {(row["path"],row["symbol"]):row for row in rows}
    for move in review.get("source_moves", ()):
        name = move["name"]
        for side,other in (("base","head"),("head","base")):
            here = by_binding.get((move[side+"_path"],name))
            there = by_binding.get((move[other+"_path"],name))
            if here is not None and there is not None and there[other]:
                point = there[other]
                here["possible_move"] = dict(side=other,path=there["path"],symbol=name,blob=point["blob"],
                                             line=point.get("line"),column=point.get("column"),
                                             shape_digest=move["shape_digest"])
    represented = {r["path"] for r in rows}
    hunks = defaultdict(list)
    for i,entry in enumerate(review["startup_changes"]):
        hunks[entry["path"]].append((i,entry))
    timer_anchors = {row["path"]:f"timer-change-{i}" for i,row in enumerate(review.get("timer_changes",()))}
    timers = {row["path"]:row for row in review.get("timer_changes",())}
    for path in sorted(hunks.keys() | timers.keys()):
        remaining = {side:list(timers.get(path,{}).get(side,())) for side in SIDES}
        for i,hunk in hunks[path]:
            matched = False
            for side in SIDES:
                spans = [(r["line"],r["line"]+r["text"].count("\n")) for r in hunk[side]]
                rest = [timer for timer in remaining[side] if not any(lo<=timer["line"]<=hi for lo,hi in spans)]
                matched |= len(rest) != len(remaining[side])
                remaining[side] = rest
            anchor = timer_anchors[path] if matched else f"startup-change-{i}"
            rows.append(script_row(path,hunk,matched,anchor,snapshots,source["paths"][path]))
        if any(remaining.values()):
            rows.append(script_row(path,None,remaining,timer_anchors[path],snapshots,source["paths"][path]))
        represented.add(path)
    for changed in review["changed_files"]:
        path = changed["path"]
        if path not in represented or any(path in snap.unavailable for snap in snapshots):
            rows.append(file_row(path,snapshots,source["paths"][path]))
    rows.sort(key=lambda r:(r["path"],(r["head"] or r["base"] or {}).get("line",0),r["symbol"] or "",r["kind"]))
    for index,row in enumerate(rows):
        row["id"] = str(index + 1)
    return dict(schema_version=1,base=review["base"],head=review["head"],changed_q_files=len(review["changed_files"]),
                function_records=len(review["changes"]),counts=dict(Counter(r["kind"] for r in rows)),rows=rows)
