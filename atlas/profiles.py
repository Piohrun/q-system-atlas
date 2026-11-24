"""Place measurements from comparable trace sites beside each other."""
from collections import defaultdict
from html import escape


def _group_sites(trace):
    groups = defaultdict(list)
    sources = {s["id"]: s for s in trace["sources"]}
    roles = {p["id"]: p["label"] for p in trace["processes"]}
    for row in trace["profiles"]:
        src = sources[row["source"]]
        key = (row["process"], row["function"], src["scope"], src["path"], row["method"],
               row.get("clock", ""), row.get("interval_ns", 0), roles[row["process"]],
               src["sha256"] if src["scope"] == "harness" else "")
        groups[key].append(row)
    return groups


def profile_comparison(traces):
    runs = {}
    for side, trace in traces.items():
        runs[side] = None
        if trace:
            sources = {s["id"]: s for s in trace["sources"]}
            roles = {p["id"]: p["label"] for p in trace["processes"]}
            profiles = []
            for profile in trace["profiles"]:
                site = sources[profile["source"]]
                profiles.append(dict(profile, process_label=roles[profile["process"]], path=site["path"], scope=site["scope"],
                                     source_sha256=site["sha256"], source_verified=site["verified"]))
            runs[side] = {k: trace[k] for k in ("scenario", "producer", "runtime", "run_id", "revision", "limitations")}
            runs[side]["profiles"] = profiles
            runs[side]["workload_sha256"] = trace.get("workload_sha256")
    result = dict(runs=runs, pairs=[], limitations=[])
    a, b = traces["base"], traces["head"]
    if not a or not b:
        result["limitations"].append("Only one revision has a runtime capture.")
        return result
    if any(a[k] != b[k] for k in ("scenario", "runtime", "producer")):
        result["limitations"].append("Scenario, runtime or producer differs between the two captures.")
        return result
    if a.get("workload_sha256") != b.get("workload_sha256"):
        result["limitations"].append("The workload digest differs or is supplied for only one capture. Readings are shown separately.")
        return result
    if a.get("workload_sha256") is None:
        result["limitations"].append("Both captures describe the workload by scenario name alone. The exact inputs are unknown.")
    left, right = _group_sites(a), _group_sites(b)
    for key in sorted(left.keys() & right.keys()):
        if len(left[key]) != 1 or len(right[key]) != 1:
            result["limitations"].append(f"Multiple profile sites match {key[1]} in {key[3]}.")
            continue
        process, function, _, path, method, clock, interval, label, _ = key
        base, head = left[key][0], right[key][0]
        result["pairs"].append(dict(process=process, process_label=label, function=function, path=path, method=method,
                                    clock=clock, interval_ns=interval, base=base, head=head))
    if left.keys() ^ right.keys():
        result["limitations"].append("Some site, process ID and label, harness digest, or measurement method occurs on just one side.")
    result["limitations"].append("Duration varies between executions. A timing difference in one pair of runs is insufficient to establish a performance regression.")
    return result


def _process(profile):
    label = profile.get("process_label")
    return f'{profile["process"]} ({label})' if label else profile["process"]


def profile_lines(summary):
    lines = []
    paired = {side: {(p[side]["process"], p[side]["function"], p[side]["method"], p[side]["source"], p[side]["line"])
                     for p in summary["pairs"]} for side in ("base", "head")}
    for side, run in summary["runs"].items():
        if run is None:
            continue
        lines.append(f'{side.title()} · {run["scenario"]} · {run["runtime"]} · {run["producer"]} · {run["run_id"]}')
        if run.get("workload_sha256"):
            lines.append(f'{side.title()} workload SHA-256 · {run["workload_sha256"]}')
        for p in run["profiles"]:
            key = (p["process"], p["function"], p["method"], p["source"], p["line"])
            if key in paired[side]:
                continue
            value = f'{p["count"]} calls'
            if p["method"] == "stack-samples":
                value = f'{p["count"]} of {p["samples_taken"]} snapshots at {p["interval_ns"]:,} ns intervals'
            elif p["method"] == "timed-calls":
                value += f' · total {p["duration_ns"]:,} ns ({p["clock"]})'
            lines.append(f'{side.title()} · {_process(p)} · {p["function"]} · {p["scope"]} '
                         f'{p["path"]}:{p["line"]} · {value}')
        lines.extend(f'{side.title()} capture · {note}' for note in run["limitations"])
    for pair in summary["pairs"]:
        a, b = pair["base"], pair["head"]
        values = f'{a["count"]} → {b["count"]}'
        if pair["method"] == "timed-calls":
            values += f' calls · total {a["duration_ns"]:,} → {b["duration_ns"]:,} ns ({pair["clock"]})'
        elif pair["method"] == "stack-samples":
            values += f' frame appearances in {a["samples_taken"]} → {b["samples_taken"]} snapshots'
        else:
            values += " calls"
        lines.append(f'{_process(pair)} · {pair["function"]} · {pair["path"]} · {values}')
    return lines + summary["limitations"]


def profile_html(summary):
    return '<section><h2>Measured profiles</h2><ul>' + ''.join(
        f'<li>{escape(line)}</li>' for line in profile_lines(summary)) + '</ul></section>'
