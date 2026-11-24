"""Associate a source-matched subscriber marker with an independently validated IPC delivery."""

GROUP_FIELDS = {"send": "sends", "receive": "receives", "filter": "filters", "reject": "rejections",
                "insert": "writes", "update": "writes"}


def message_paths(trace, comparison):
    """Group markers by directed peers, propagated message ID and any reported connection generation."""
    from .runtime import connection_pairs
    scoped = connection_pairs(trace["events"])
    processes = {p["id"] for p in trace["processes"]}
    verified = {(d["sender"], d["recipient"], d["correlation"], d.get("connection", "")): d for d in trace["deliveries"]}
    markers = {(w["process"], w["seq"]): w for w in comparison["markers"]}
    groups = {}
    for event in trace["events"]:
        pid, seq, kind = event["process"], event["seq"], event["kind"]
        if kind not in GROUP_FIELDS:
            continue
        peer, token = event["peer"], event["correlation"]
        if kind in {"insert", "update"} and not (peer or token):
            continue
        sender, recipient = (pid, peer) if kind in {"send", "filter"} else (peer, pid)
        # Missing identities get a private row. Topic and event adjacency cannot merge these records.
        connection = event.get("connection", "")
        identity = (sender or "", recipient or "", token or "", connection)
        key = (*identity, "", 0) if peer in processes and token else (*identity, pid, seq)
        if key not in groups:
            groups[key] = dict(publisher=sender, subscriber=recipient, correlation=token,
                               **({"connection": connection} if connection else {}),
                               **{name: [] for name in sorted(set(GROUP_FIELDS.values()))})
        group = groups[key]
        item = dict(process=pid, seq=seq, topic=event["topic"], kind=kind)
        if kind in {"insert", "update"}:
            marker = markers[pid, seq]
            item.update(site=marker["site"], statement_match=marker["status"], phase=marker["phase"])
        group[GROUP_FIELDS[kind]].append(item)

    paths = []
    for key, group in sorted(groups.items()):
        pair = verified.get(key[:4]) if not key[4] else None
        send, receive, filters = group["sends"], group["receives"], group["filters"]
        if key[4]:
            transport = "unknown peer instance or missing propagated ID"
        elif not key[3] and key[:2] in scoped:
            transport = "missing connection generation on this peer pair"
        elif len(send) > 1 or len(receive) > 1:
            transport = "reused ID with multiple endpoints on this peer pair"
        elif pair:
            transport = "verified send and receive"
        elif send and receive:
            transport = "send and receive failed trace validation"
        elif send:
            transport = "send without a verified receive"
        elif receive:
            transport = "receive without a verified send"
        elif filters:
            transport = "publisher filter marker"
        else:
            transport = "no captured send or receive"
        group.update(transport=transport, delivery=pair, shared_filter_identity=bool(filters and (send or receive)))
        for item in [*group["writes"], *group["rejections"]]:
            if not pair:
                status = transport
            elif group["shared_filter_identity"]:
                status = "filter and transport markers reuse the identity"
            elif item["topic"] != pair["topic"]:
                status = "topic differs from the verified delivery"
            elif item["seq"] <= pair["receive_seq"]:
                status = "marker does not follow the receipt in subscriber sequence"
            elif item["kind"] == "reject":
                status = "subscriber reported rejection for this delivery"
            elif item["statement_match"] != "declared statement matches source" or item["site"] is None:
                status = "write statement is unverified"
            elif item["phase"] != "after-success":
                status = "write completion is unverified"
            else:
                status = "source-matched postmark for this delivery"
            item["status"] = status
            item["delivery_match"] = status in {"source-matched postmark for this delivery", "subscriber reported rejection for this delivery"}
        paths.append(group)
    return dict(run_id=trace["run_id"], revision=trace["revision"], paths=paths)


def text_summary(path):
    if pair := path["delivery"]:
        actors = f'{pair["sender"]} #{pair["send_seq"]} → {pair["recipient"]} #{pair["receive_seq"]}'
    else:
        actors = f'Reported publisher {path["publisher"] or "(unknown)"} · subscriber {path["subscriber"] or "(unknown)"}'
    key = f'{actors} · ID {path["correlation"] or "(missing)"}'
    if path.get("connection"):
        key += " · connection " + path["connection"]
    outcomes = [f'{item["kind"]} #{item["seq"]} · {item["status"]}' for item in [*path["writes"], *path["rejections"]]]
    if path["delivery"] and not outcomes:
        outcomes.append("no write or rejection marker for this delivery")
    if path["filters"]:
        outcomes.append("publisher reported a filter")
    return " · ".join([key, path["transport"], *outcomes])


def event_links(path):
    """Group references for navigation only. A transport edge exists only in path['delivery']."""
    return [(e["kind"], e["process"], e["seq"]) for field in ("sends", "receives", "filters", "writes", "rejections")
            for e in path[field]]


def related_to_write(path, item):
    if not item["delivery_match"]:
        return item["status"]
    delivery = path["delivery"]
    return (f'{delivery["sender"]} #{delivery["send_seq"]} → {delivery["recipient"]} #{delivery["receive_seq"]}'
            f' · propagated ID {delivery["correlation"]}')
