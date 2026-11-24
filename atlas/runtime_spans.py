"""Reconstruct explicitly paired synchronous spans within a single process instance."""
from collections import defaultdict

from .repository import AtlasError


def token(value):
    if type(value) is not int or value < 1:
        raise AtlasError("A span token must be a positive process-local sequence number")
    return value


def span_fields(event):
    """Validate only the optional fields on v1 events that use the span extension."""
    out = {}
    if event.get("within") is not None:
        if event["kind"] not in {"send", "receive"}:
            raise AtlasError("Only a message boundary can reference an enclosing call with within")
        out["within"] = token(event["within"])
    if "span" not in event:
        return out
    s = event["span"]
    if event["kind"] != "call" or not isinstance(s, dict) or set(s) - {"id", "phase", "parent", "clock", "offset_ns"}:
        raise AtlasError("Expected metadata-only span fields on a call event")
    n, phase = token(s.get("id")), s.get("phase")
    if phase not in ("enter", "return", "error"):
        raise AtlasError("Span phase must be enter, return or error")
    if phase == "enter" and n != event["seq"]:
        raise AtlasError("A span entry token must equal its event sequence")
    parent = s.get("parent")
    if parent is not None and (phase != "enter" or token(parent) >= n):
        raise AtlasError("A span parent must be an earlier process-local entry token")
    clock, offset = s.get("clock"), s.get("offset_ns")
    if clock is not None or offset is not None:
        if type(offset) is not int or not isinstance(clock, str) or not clock.strip() or not clock.isprintable():
            raise AtlasError("A span clock reading needs a clock name and an integer offset_ns")
    out["span"] = {k: s[k] for k in ("id", "phase", "parent", "clock", "offset_ns") if s.get(k) is not None}
    return out


def _pair(pid, n, endpoints, complete):
    enter = next((e for e in endpoints if e["span"]["phase"] == "enter"), None)
    exits = [e for e in endpoints if e is not enter]
    end = exits[0] if len(exits) == 1 else None
    who = enter or endpoints[0]
    row = dict(process=pid, id=n, function=who["topic"], source=who["source"], line=who["line"],
               enter_seq=enter and enter["seq"], end_seq=end and end["seq"], parent=None,
               declared_parent=enter and enter["span"].get("parent"), outcome=None, duration_ns=None,
               clock=None, messages=[], limitations=[])
    gaps = row["limitations"]
    if enter and "implementation" in enter:
        row["implementation"] = enter["implementation"]
    if enter and "dispatch_site" in enter:
        row.update(dispatch_site=enter["dispatch_site"], span_kind="dynamic-application", topic=who["topic"], function=None,
                   dispatch_result_type=end.get("dispatch_result_type") if end else None)
    if not enter:
        gaps.append("Missing span entry.")
    if not exits:
        gaps.append("Missing span exit.")
    if len(exits) > 1:
        gaps.append("More than one exit refers to this token.")
    if enter and end:
        if enter["topic"] != end["topic"] or enter["seq"] >= end["seq"]:
            gaps.append("Span endpoints disagree on the function or local sequence order.")
        else:
            row["outcome"] = end["span"]["phase"]
            a, b = enter["span"], end["span"]
            if "clock" in a or "clock" in b:
                if a.get("clock") != b.get("clock") or b["offset_ns"] < a["offset_ns"]:
                    gaps.append("Clock identity changed or time moved backwards.")
                elif complete:
                    row.update(clock=a["clock"], duration_ns=b["offset_ns"] - a["offset_ns"])
    if not complete:
        gaps.append("The process stream is incomplete. Nesting and duration are withheld.")
    return row


def reconcile_spans(events, streams, limitations):
    """Use sequence order for ancestry. Clocks only describe inclusive elapsed time."""
    grouped, messages = defaultdict(lambda: defaultdict(list)), defaultdict(list)
    last_clock, reversed_clocks = {}, set()
    for e in events:
        if "span" in e:
            grouped[e["process"]][e["span"]["id"]].append(e)
            s = e["span"]
            if "clock" in s:
                k = (e["process"], s["clock"])
                if k in last_clock and s["offset_ns"] < last_clock[k]:
                    reversed_clocks.add(k)
                last_clock[k] = s["offset_ns"]
        if "within" in e:
            messages[e["process"]].append(e)
    result = []
    for pid in sorted(grouped.keys() | messages.keys()):
        complete = streams[pid]["complete"] and not streams[pid]["missing"]
        by_id = {n: _pair(pid, n, ends, complete) for n, ends in sorted(grouped[pid].items())}
        # A crossing end contradicts synchronous nested frames in this process.
        stack = []
        crossing = False
        for row in by_id.values():
            if row["outcome"] is None:
                continue
            while stack and row["enter_seq"] > stack[-1]:
                stack.pop()
            if stack and row["end_seq"] > stack[-1]:
                crossing = True
                break
            stack.append(row["end_seq"])
        trusted = complete and not crossing
        if crossing:
            limitations.add(f"{pid} has crossing call spans. Nesting and durations were withheld.")
            for row in by_id.values():
                row["duration_ns"] = row["clock"] = None
                row["limitations"].append("Conflicting synchronous span order in this process.")
        for n, row in by_id.items():
            if (pid, row["clock"]) in reversed_clocks:
                row["duration_ns"] = row["clock"] = None
                row["limitations"].append("The process clock moved backwards between recorded boundaries.")
            parent_id = row["declared_parent"]
            if parent_id is not None and trusted:
                parent = by_id.get(parent_id)
                if (parent and parent["outcome"] and row["outcome"] and
                        parent["enter_seq"] < row["enter_seq"] < row["end_seq"] < parent["end_seq"]):
                    row["parent"] = parent_id
                else:
                    row["limitations"].append("The declared parent lacks matching enclosing endpoints.")
            for reason in row["limitations"]:
                limitations.add(f"{pid} span #{n} · {reason}")
        for e in messages[pid]:
            owner = by_id.get(e["within"])
            if trusted and owner and owner["outcome"] and owner["enter_seq"] < e["seq"] < owner["end_seq"]:
                owner["messages"].append(e["seq"])
            else:
                limitations.add(f'{pid} #{e["seq"]} has an unverified enclosing span.')
        result.extend(by_id.values())
    return result
