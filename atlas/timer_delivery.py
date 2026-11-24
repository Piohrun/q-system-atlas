"""Summarize explicit timer observations within one run and one process instance."""

from collections import defaultdict
from functools import cache
from statistics import median

from .repository import AtlasError

MAX_BOUNDARIES = 50_000


def boundary(row, event, sources, location):
    """Validate the optional runtime timer extension, retaining only supported evidence."""
    raw = row.get("timer")
    if not isinstance(raw, dict):
        raise AtlasError("A timer observation needs boundary metadata.")
    phase = raw.get("boundary")
    if phase not in ("setting", "delivery", "window-end"):
        raise AtlasError("Unknown timer boundary.")
    result = {"boundary": phase}
    if phase == "delivery":
        if event.get("span", {}).get("phase") != "enter" or event["kind"] != "call":
            raise AtlasError("A timer delivery must mark a call span entry.")
    else:
        if event["kind"] != "timer":
            raise AtlasError("A timer setting or window end must be a timer event.")
        clock = raw.get("clock")
        if (
            not isinstance(clock, str)
            or not clock.strip()
            or not clock.isprintable()
            or type(raw.get("offset_ns")) is not int
            or not -(2**63) <= raw["offset_ns"] < 2**63
        ):
            raise AtlasError("A timer boundary requires a named clock and integer offset_ns.")
        result.update(clock=clock, offset_ns=raw["offset_ns"])
    if phase != "window-end":
        val = raw.get("requested_ms")
        if type(val) is not int or not 0 <= val < 2**31 - 1:
            raise AtlasError("Timer requested_ms must be a finite nonnegative q integer.")
        result["requested_ms"] = val
    key = {"setting": "declaration", "delivery": "registration"}.get(phase)
    if key is not None and key in raw:
        site = raw[key]
        if not isinstance(site, dict) or set(site) != {"source", "line", "column"}:
            raise AtlasError("A timer source citation requires source, line and UTF-8 byte column.")
        loc = location(site, sources)
        if (
            sources[loc["source"]]["scope"] != "revision"
            or type(site["column"]) is not int
            or site["column"] < 1
        ):
            raise AtlasError(
                "A timer declaration must cite a revision-scoped source and positive byte column."
            )
        result[key] = dict(loc, column=site["column"])
    if set(raw) != set(result):
        raise AtlasError("Unsupported timer boundary metadata.")
    return result


def _distribution(values):
    if not values:
        return dict(count=0, minimum_ns=None, median_ns=None, maximum_ns=None)
    return dict(count=len(values), minimum_ns=min(values), median_ns=median(values), maximum_ns=max(values))


def _windows(pid, events, spans, stream):
    windows = []
    window = None
    last_clocks, reversed_clocks = {}, set()
    for event in events:
        reading = event.get("span", {}) if event["kind"] == "call" else event.get("timer", {})
        clock = reading.get("clock")
        if clock:
            offset = reading["offset_ns"]
            if not -(2**63) <= offset < 2**63:
                raise AtlasError("Timer capture offsets must fit a signed 64-bit nanosecond value.")
            if clock in last_clocks and offset < last_clocks[clock]:
                reversed_clocks.add(clock)
            last_clocks[clock] = offset
    intact = stream["complete"] and not stream["missing"]

    def start(setting, seq):
        result = dict(
            process=pid,
            begin_seq=seq,
            end_seq=None,
            declaration=setting.get("declaration"),
            requested_ms=setting.get("requested_ms"),
            clock=setting.get("clock"),
            begin_ns=setting.get("offset_ns"),
            elapsed_ns=None,
            entries=[],
            limitations=[],
        )
        if not intact:
            result["limitations"].append("Process stream incomplete; elapsed measurements withheld.")
        if setting.get("clock") in reversed_clocks:
            result["limitations"].append(
                "Clock moved backwards inside this process; elapsed measurements withheld."
            )
        windows.append(result)
        return result

    def close(event, timer):
        if window is None:
            return
        window["end_seq"] = event["seq"]
        if window["begin_ns"] is None:
            return
        if window["clock"] != timer["clock"]:
            window["limitations"].append("Clock identity changed between observation boundaries.")
        elif intact and window["clock"] not in reversed_clocks:
            window["elapsed_ns"] = timer["offset_ns"] - window["begin_ns"]

    for event in events:
        timer = event.get("timer")
        if timer is None:
            continue
        phase = timer["boundary"]
        if phase != "delivery":
            if phase == "window-end" and window is None:
                window = start({}, None)
                window["limitations"].append("Window end recorded without a preceding setting or callback.")
            close(event, timer)
            window = start(timer, event["seq"]) if phase == "setting" else None
            continue
        if window is None:
            window = start({}, None)
            window["limitations"].append("No preceding setting boundary in the recorded window.")
        span = spans[pid, event["seq"]]
        marker = event["span"]
        clock = marker.get("clock")
        entry = dict(
            seq=event["seq"],
            end_seq=span["end_seq"],
            outcome=span["outcome"],
            handler=event["topic"],
            requested_ms=timer["requested_ms"],
            clock=clock,
            offset_ns=marker.get("offset_ns"),
            span_duration_ns=span["duration_ns"] if clock not in reversed_clocks else None,
            adjacent_gap_ns=None,
            registration=timer.get("registration"),
            implementation=event.get("implementation"),
        )
        prev = window["entries"][-1] if window["entries"] else None
        if timer["requested_ms"] != window["requested_ms"]:
            window["limitations"].append(
                "Entry setting differs from the recorded setting or has no setting boundary."
            )
        if timer["requested_ms"] == 0:
            window["limitations"].append("A callback entry reported a disabled timer.")
        if not clock or clock != window["clock"]:
            window["limitations"].append("Entry and setting lack a common clock for delivery gaps.")
        elif (
            prev
            and intact
            and clock not in reversed_clocks
            and prev["clock"] == clock
            and prev["requested_ms"] == timer["requested_ms"] == window["requested_ms"]
        ):
            entry["adjacent_gap_ns"] = entry["offset_ns"] - prev["offset_ns"]
        window["entries"].append(entry)
    for w in windows:
        entries = w["entries"]
        if w["end_seq"] is None:
            w["limitations"].append("Window end unobserved.")
        w["limitations"] = sorted(set(w["limitations"]))
        w["deliveries_seen"] = len(entries)
        if w["requested_ms"] and w["requested_ms"] > 0:
            durations = [
                e["span_duration_ns"]
                for e in entries
                if e["span_duration_ns"] is not None and e["requested_ms"] == w["requested_ms"]
            ]
            w["longer_than_interval"] = dict(
                measured=len(durations), count=sum(d > w["requested_ms"] * 1_000_000 for d in durations)
            )
        w["adjacent_gaps"] = _distribution(
            [v["adjacent_gap_ns"] for v in entries if v["adjacent_gap_ns"] is not None]
        )
        w["handler_durations"] = _distribution(
            [v["span_duration_ns"] for v in entries if v["span_duration_ns"] is not None]
        )
    return windows


def summarize(events, spans, streams):
    if not any("timer" in event for event in events):
        return None
    if sum("timer" in event for event in events) > MAX_BOUNDARIES:
        raise AtlasError(f"Timer analysis supports at most {MAX_BOUNDARIES:,} timer boundaries per capture.")
    processes = {e["process"] for e in events if "timer" in e}
    by_process = defaultdict(list)
    for event in events:
        if event["process"] in processes:
            by_process[event["process"]].append(event)
    span_map = {(s["process"], s["id"]): s for s in spans}
    windows = [w for pid in sorted(processes) for w in _windows(pid, by_process[pid], span_map, streams[pid])]
    return dict(
        windows=windows,
        missed_ticks=None,
        coverage="The recorder counts callback entries. The scheduler's due, skipped and coalesced ticks are unobserved.",
    )


def match_source(trace, snap):
    """Compare reported sites to immutable source. Never infer an active callback from a setting."""
    model = trace.get("timer_delivery")
    if model is None:
        return
    if trace["revision"] != snap.revision:
        raise AtlasError("Timer capture and source must share a revision.")
    from .dispatch import _binding_status
    from .index import labels
    from .timers import source_sites

    sources = {s["id"]: s for s in trace["sources"]}
    processes = {p["id"]: p["label"] for p in trace["processes"]}

    @cache
    def sites(path):
        by_position = defaultdict(list)
        for site in source_sites(snap, path):
            by_position[site["line"], site["column"]].append(site)
        return by_position

    @cache
    def status(kind, value, label, source, line, column):
        desc = sources[source]
        path = desc["path"]
        result = dict(
            path=path,
            line=line,
            column=column,
            sha256=desc["sha256"],
            blob=snap.blobs.get(path),
            matched=False,
            status="source unavailable or digest differs",
        )
        if desc["scope"] != "revision" or snap.hashes.get(path) != desc["sha256"] or path in snap.unavailable:
            return result
        scope = labels(path, snap.config.get("processes", {}))
        if scope and label not in scope:
            return dict(result, status="capture process label differs from source scope")
        if kind == "body":
            found = snap.definitions.get((path, value))
            if not found or found["line"] != line or column is not None and found["column"] != column:
                return dict(result, status="no matching named definition entry")
            issue = _binding_status(snap, path, value, label)
            return dict(result, matched=issue is None, status=issue or "named definition entry matches")
        candidates = sites(path).get((line, column), [])
        if kind == "setting":
            candidates = [
                s for s in candidates if s["kind"] == "timer-interval" and s["milliseconds"] == value
            ]
        else:
            candidates = [
                s
                for s in candidates
                if s["kind"] == "timer-handler-reference"
                and s["target"] == value
                or s["kind"] == "timer-handler-lambda"
                and value == ".z.ts"
            ]
        # The rendering describes only agreement with the specific setting/registration.
        if len(candidates) != 1:
            return dict(result, status="no unique matching timer declaration at the cited byte position")
        return dict(
            result,
            matched=True,
            status="guarded source declaration matches"
            if candidates[0].get("guards")
            else "source declaration matches",
            guards=candidates[0].get("guards", []),
        )

    for w in model["windows"]:
        label = processes[w["process"]]

        def look(kind, value, site):
            return status(kind, value, label, site["source"], site["line"], site.get("column"))

        if w["declaration"]:
            w["source_setting"] = look("setting", w["requested_ms"], w["declaration"])
        for entry in w["entries"]:
            if reg := entry["registration"]:
                entry["source_registration"] = look("registration", entry["handler"], reg)
            if impl := entry["implementation"]:
                match = look("body", entry["handler"], impl)
                if impl.get("name", entry["handler"]) != entry["handler"]:
                    match = dict(
                        match, matched=False, status="reported implementation name differs from span"
                    )
                entry["source_body"] = match


def connect_changes(changes, pages):
    """Link changed head-side declarations to matching observations in packaged run pages."""
    import re

    index = defaultdict(list)
    for page, trace in pages:
        if not re.fullmatch(r"(?:trace|replay-[1-9][0-9]*)\.html", page):
            continue
        for i, w in enumerate(trace.get("timer_delivery", {}).get("windows", [])):
            sites = set()
            setting = w.get("source_setting")
            if setting and setting["matched"]:
                sites.add(
                    (setting["path"], setting["line"], setting["column"], "timer-interval", w["requested_ms"])
                )
            for e in w["entries"]:
                reg = e.get("source_registration")
                if reg and reg["matched"]:
                    sites.add((reg["path"], reg["line"], reg["column"], "handler", e["handler"]))
            for key in sites:
                index[key].append(
                    dict(
                        href=f"{page}#at-timer-window-{i}",
                        process=w["process"],
                        run_id=trace["run_id"],
                        requested_ms=w["requested_ms"],
                        deliveries_seen=w["deliveries_seen"],
                        gap_median_ns=w["adjacent_gaps"]["median_ns"],
                        handler_median_ns=w["handler_durations"]["median_ns"],
                    )
                )
    for change in changes:
        for fact in change["head"]:
            if fact["kind"] == "timer-interval":
                kind, value = fact["kind"], fact["milliseconds"]
            elif fact["kind"] in ("timer-handler-reference", "timer-handler-lambda"):
                kind, value = "handler", fact["target"]
            else:
                continue
            key = (change["path"], fact["line"], fact["column"], kind, value)
            if key in index:
                fact["observed_windows"] = index[key]
