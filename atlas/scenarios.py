"""Pair state observations by source anchor, scenario and optional input identity."""
import json


class CapturedReadings(dict):
    """Values keyed by (path, function, scenario), with optional producer input identities."""
    def __init__(self):
        super().__init__()
        self.input_digests = {}


def pair_scenarios(states):
    before, after = states
    metadata = [getattr(readings, "input_digests", {}) for readings in states]
    pairs = []
    for key in sorted(before.keys() | after.keys()):
        path, name, scenario = key
        base, head = before.get(key), after.get(key)
        identities = {side: info.get(key) for side, info in zip(("base", "head"), metadata)}
        if base is None or head is None:
            basis = "one side observed"
        elif not any(identities.values()):
            basis = "matched by scenario name"
        elif identities["base"] != identities["head"]:
            basis = "input identity mismatch"
        else:
            basis = "matching input digests"
        row = dict(path=path, name=name, scenario=scenario, base=base, head=head, pairing=basis)
        if any(identities.values()):
            row["input_sha256"] = identities
        pairs.append(row)
    return pairs


def scenario_support(rows):
    counts = dict(total=len(rows), matching=0, different=0, incomplete=0, unpaired=0, digest_matched=0, name_matched=0)
    for row in rows:
        if row["pairing"] in {"input identity mismatch", "one side observed"}:
            counts["unpaired"] += 1
            continue
        counts["digest_matched" if row["pairing"] == "matching input digests" else "name_matched"] += 1
        base, head = row["base"], row["head"]
        if base.keys() != head.keys():
            counts["incomplete"] += 1
        elif json.dumps(base, sort_keys=True) == json.dumps(head, sort_keys=True):
            counts["matching"] += 1
        else:
            counts["different"] += 1
    return counts


def support_line(counts):
    return (f'{counts["total"]} captured scenarios · {counts["matching"]} with matching measurements · '
            f'{counts["different"]} with different measurements · {counts["incomplete"]} with different measurement sets · '
            f'{counts["unpaired"]} unpaired. Matched by input digest: {counts["digest_matched"]}. '
            f'Matched by scenario name alone: {counts["name_matched"]}.')
