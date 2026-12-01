"""A bounded terminal summary for a human reviewing a large q change."""
from collections import Counter, defaultdict
import json

from .deployment import change_description
from .guide_changes import summary as guide_summary
from .render import safe_text
from .resq_quality import benchmark_gate_status, benchmark_runs


def map_release_summary(review, limit):
    rows = []
    if "map_delta" in review:
        summary = review["map_delta"]["summary"]
        rows.append(f'Dependency map · {summary["added"]} added · {summary["removed"]} removed · '
                    f'{summary["uncertain"]} uncertain differences · {summary["partial_scopes"]} scopes with gaps')
    if "release_impact" in review:
        roles = review["release_impact"]["processes"]
        rows.append(f'Advisory release impact · {len(roles)} declared processes')
        relevant = sorted(roles, key=lambda r: (r["status"] == "no-known-change", r["process"]))
        for role in relevant[:limit]:
            reason = next((r["message"] for r in role["reasons"] if r["kind"] == "instance-evidence"),
                          role["reasons"][0]["message"] if role["reasons"] else role["advice"])
            rows.append(f'  {role["process"]} · {role["status"]} · {reason}')
        if len(roles) > limit:
            rows.append(f'  {len(roles)-limit} more processes in the review.')
    return rows


def evidence_summary(review):
    rows = []
    for side in ("base", "head"):
        if run := review.get("mutation", {}).get(side):
            score = f' · score {run["score"]:.1f}%' if run.get("score") is not None else ""
            rows.append(f'{side.title()} mutation evidence · {run["counts"].get("survived", 0)} survivors{score}')
        for run, separate in benchmark_runs(review, side):
            bench = run["benchmark_analysis"]
            counts = Counter(row["classification"] for row in bench["comparisons"])
            findings = " · ".join(f"{n} {status}" for status, n in sorted(counts.items()))
            label = f'separate resQ benchmark run {run["run_id"]}' if separate else "resQ benchmarks"
            rows.append(f'{side.title()} {label} · {findings or "no comparisons"} · '
                        f'gate {benchmark_gate_status(bench["gate"])} · baseline {bench["baseline_path"]}')
    if model := review.get("guide_evidence"):
        count = sum(row["status"] != "match" for row in model["guides"])
        rows.append(f"Guide freshness · {count} of {len(model['guides'])} need review or verification")
    if tests := review.get("test_suggestions", {}).get("test_files"):
        rows.append(f"Early CI feedback · {len(tests)} suggested test files · retain the full suite")
    return rows


def render_brief(review, limit=8):
    def clip(text, width):
        return text if len(text) <= width else text[:width - 1] + "…"

    def section(title, entries):
        rows = list(entries)
        if not rows:
            return
        lines.extend(["", f"{title} ({len(rows)})"])
        lines.extend("  " + clip(row.replace("\r", " ").replace("\n", " "), 350) for row in rows[:limit])
        if len(rows) > limit:
            lines.append(f"  … {len(rows) - limit} more in the full review.")

    def reading(value, present):
        if not present:
            return "unobserved"
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        return clip(text, 100)

    def query_label(row):
        site = (row["head"] or row["base"])[0]
        title = f'{row["function"]} · {row["operation"]} · {row["status"]} · {row["path"]}:{site["line"]}'
        excerpts = []
        for side in ("base", "head"):
            ops = row[side]
            if ops:
                excerpts.append(f'{side} {clip(ops[0]["source_excerpt"], 82)}' +
                                (f' (+{len(ops) - 1} more)' if len(ops) > 1 else ""))
        return title + " · " + " → ".join(excerpts)

    def count(items, noun):
        return f"{len(items)} {noun}" + ("" if len(items) == 1 else "s")

    lines = ["Q System Atlas · Review brief", f'{review["base"][:12]} → {review["head"][:12]} · '
             f'{count(review["changed_files"], "changed q file")} · {count(review["changes"], "changed function record")}']
    lines.extend(map_release_summary(review, limit))
    lines.extend(evidence_summary(review))
    for side in ("base", "head"):
        run = review["evidence"].get(side)
        if run is None:
            lines.append(side.title() + " tests · no run attached")
        else:
            counts = Counter(test["status"] for test in run["tests"])
            outcomes = ", ".join(f"{n} {status}" for status, n in sorted(counts.items()))
            lines.append(f'{side.title()} tests · {outcomes or "no cases"} · {run["binding"]}')
    if review.get("scenario_support", {}).get("total"):
        from .scenarios import support_line
        lines.append(support_line(review["scenario_support"]))
    section("Scenario measurements", (
        f'{row["scenario"]} · {row["measurement"]} · {reading(row["base"], row["base_present"])} → '
        f'{reading(row["head"], row["head_present"])} · {row["name"]}'
        for row in review["measurement_changes"]))
    section("Capabilities and walkthroughs to review", map(guide_summary, review.get("guide_changes", [])))
    section("Deployment declaration changes", (change_description(row) for row in review.get("deployment_changes", [])))
    from .test_plan_view import test_detail_summary
    head_tests = {t["id"]: t for t in (review["evidence"].get("head") or {}).get("tests", ())}
    def verdict_line(r):
        detail = test_detail_summary(head_tests[r["id"]], max_len=100) if r["id"] in head_tests else ""
        return f'{r["label"]} · {r["base"] or "unobserved"} → {r["head"] or "unobserved"}' + (f' · {detail}' if detail else "")
    section("Changed test outcomes", (verdict_line(r) for r in review["verdict_changes"]))
    from .change_explanation import source_detail
    queries = defaultdict(list)
    for query in review["query_changes"]:
        queries[query["path"], query["function"]].append(query)
    source = []
    for change in review["changes"]:
        d = change.get("head") or change["base"]
        explanation = source_detail(change, queries[(change["path"], change["name"])]) or change["basis"]
        source.append(f'{change["name"]} · {explanation} · {change["path"]}:{d["line"]}')
        for side, statements in change.get("runtime_bindings", {}).items():
            source[-1] += f' · {side} assignment at line {statements[0]["line"]}'
    section("Changed functions", source)
    if review.get("test_plan"):
        from .test_plan_view import test_plan_brief
        section("Tests to review", test_plan_brief(review["test_plan"]))
    section("Changed q queries", (query_label(row) for row in review["query_changes"]))
    from .timers import entries as timer_entries
    section("Timer configuration source", timer_entries(review.get("timer_changes", [])))
    section("Top-level source", (
        f'{r["path"]} · ' + ", ".join(f'{side} line {r[side][0]["line"]}' for side in ("base", "head") if r[side])
        for r in review["startup_changes"] if r["base"] or r["head"]))
    section("Changed resolution in unchanged callers", (
        f'{r["caller"]} · {r["target"]} · {r["path"]}' for r in review["resolution_changes"]))
    consumers = []
    for g in review["impact"]["groups"]:
        for r in g["consumers"]:
            w = r["write"]
            dataset = w["dataset"] + ("." + w["field"] if w["field"] else "")
            uncertainty = " · namespace-dependent" if r["invocation_namespace"] else ""
            consumers.append(f'{g["side"]} · {dataset} → {r["name"]} · {r["role"]} · {r["path"]}:{r["line"]}{uncertainty}')
    section("Possible downstream consumers", dict.fromkeys(consumers))
    limits = list(review["impact"]["limitations"])
    limits.extend(f'{g["name"]} · {message}' for g in review["impact"]["groups"] for message in g["limitations"])
    section("Impact limits", dict.fromkeys(limits))
    lines.append(f'\n{len(review["diagnostics"])} source diagnostics · {len(review["unresolved_sites"])} unresolved head sites. '
                 'Full source and evidence are available in HTML and JSON.')
    return safe_text("\n".join(lines)) + "\n"
