"""Publisher-local subscription observations and optional source checks for q write markers."""
from collections import defaultdict

from .repository import AtlasError
from .write_messages import message_paths


def subscription_activity(events, streams):
    """Pair exact publisher/recipient/topic boundaries in publisher sequence order only."""
    groups = defaultdict(list)
    for event in events:
        if event["kind"] in {"subscribe", "unsubscribe", "send", "filter"}:
            groups[event["process"], event["peer"], event["topic"]].append(event)
    result = []
    for (publisher, subscriber, topic), traffic in sorted(groups.items(), key=lambda pair:
                                                         (pair[0][0], pair[0][1] or "", pair[0][2])):
        intervals, outside, reasons = [], [], []
        current = None
        for e in sorted(traffic, key=lambda row: row["seq"]):
            kind, seq = e["kind"], e["seq"]
            # Unknown peer instances cannot tie even adjacent subscribe/unsubscribe
            # markers to the same recipient. Retain individual boundaries.
            if subscriber not in streams:
                current = None
            if kind == "subscribe":
                if current is None:
                    current = dict(subscribes=[], unsubscribe=None, sends=[], filters=[])
                    intervals.append(current)
                current["subscribes"].append(seq)
            elif kind == "unsubscribe":
                if current is None:
                    intervals.append(dict(subscribes=[], unsubscribe=seq, sends=[], filters=[]))
                else:
                    current["unsubscribe"] = seq
                    current = None
            elif current is None:
                outside.append(dict(seq=seq, kind=kind))
            else:
                current["sends" if kind == "send" else "filters"].append(seq)
        for row in intervals:
            row["status"] = ("unsubscribe without captured subscribe" if not row["subscribes"] else
                             "repeated subscribe markers" if len(row["subscribes"]) > 1 else
                             "subscribe without captured unsubscribe" if row["unsubscribe"] is None else
                             "markers in incomplete publisher stream" if (streams[publisher]["missing"] or
                                                                         not streams[publisher]["complete"]) else
                             "both markers recorded")
        if subscriber not in streams:
            reasons.append("Peer instance is unknown in this capture.")
        if not streams[publisher]["complete"] or streams[publisher]["missing"]:
            reasons.append("Publisher coverage is incomplete. Intervening transitions may be missing.")
        result.append(dict(publisher=publisher, subscriber=subscriber, topic=topic, intervals=intervals,
                           outside_markers=outside, limitations=reasons))
    return result


def write_observations(events):
    return [dict(process=e["process"], seq=e["seq"], kind=e["kind"], topic=e["topic"],
                 marker=dict(source=e["source"], line=e["line"]), rows=e.get("rows"),
                 phase=e.get("write", {}).get("phase"), statement=e.get("write", {}).get("statement"))
            for e in events if e["kind"] in {"insert", "update"}]


def _matching_kind(op, kind):
    if kind == "insert":
        return op["operation"] == "insert"
    return op["operation"] == "update" or (op["operation"] == "functional !" and
            any(c["role"] == "value" for c in op["columns"]) and not any(c["role"] == "drop" for c in op["columns"]))


def compare_writes(data, snapshot):
    """Compare producer-declared source anchors with recognized writes in cited Git sources."""
    from .lineage import collect_lineage
    if data["revision"] != snapshot.revision:
        raise AtlasError("Write comparison needs the same capture and source revision.")
    sources = {s["id"]: s for s in data["sources"]}
    paths = {s["path"] for s in sources.values() if s["scope"] == "revision" and
             snapshot.hashes.get(s["path"]) == s["sha256"]}
    sites, index = [], defaultdict(list)
    for op in collect_lineage(snapshot)["operations"]:
        if op["path"] not in paths or (op["operation"] not in {"insert", "upsert", "update", "delete", "functional !"}
                                      and op["effect"] != "version-dependent-write"):
            continue
        source = {k:op[k] for k in ("path","function","operation","effect","line","column","end_line","end_column")}
        source.update(input=op["inputs"][0], destination=op["destination"], markers=[])
        index[op["path"], op["line"], op["column"]].append((len(sites),op))
        sites.append(source)
    markers = []
    for observed in data.get("write_observations", []):
        anchor = observed["statement"]
        matches = []
        if anchor is None:
            status = "marker only"
        else:
            src = sources[anchor["source"]]
            if src["path"] not in paths or src["scope"] != "revision" or snapshot.hashes.get(src["path"]) != src["sha256"]:
                status = "statement source unavailable or digest differs"
            else:
                matches = [i for i, op in index[src["path"],anchor["line"],anchor["column"]]
                           if _matching_kind(op, observed["kind"])]
                status = "declared statement matches source" if len(matches) == 1 else "no unique matching statement"
        row = dict(observed, status=status, site=matches[0] if len(matches) == 1 else None)
        if row["site"] is not None:
            sites[row["site"]]["markers"].append(dict(process=row["process"], seq=row["seq"]))
        markers.append(row)
    result = dict(scope="recognized write syntax in digest-matched, revision-scoped capture sources",
                  paths=sorted(paths), markers=markers, sites=sites,
                  diagnostics=[d for d in snapshot.diagnostics if d["path"] in paths])
    result["message_paths"] = message_paths(data, result)
    return result
