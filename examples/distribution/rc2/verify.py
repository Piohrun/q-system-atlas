"""Verify a local RC2 package and its saved qualification without a network or q process."""
import argparse
import gzip
import re
from hashlib import new as new_digest, sha256
import json
from pathlib import Path
from statistics import median
import subprocess
from zipfile import ZipFile


COMMIT = "8b5627a199e74aa9acb4ff172221be7389799d51"
RULES = "274b70f0f6fd996a6583fc035d548f7f94aabbd05845b0e0c499204c34d3f307"
VERSION = "0.5.0-rc.2"


def require(test, message):
    if not test:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def checksums(folder, name):
    checked = set()
    for line in (folder/name).read_text().splitlines():
        expected, rel = line.split("  ", 1)
        path = Path(rel)
        require(not path.is_absolute() and ".." not in path.parts and rel not in checked, "Unsafe or repeated receipt path")
        require(digest(folder/path) == expected, "SHA-256 mismatch in " + rel)
        checked.add(rel)
    return checked


def git_sources(repo, source):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo), *args])
    algo = git("rev-parse", "--show-object-format").decode().strip()
    objects = {}
    for entry in git("ls-tree", "-rz", "--full-tree", COMMIT).split(b"\0"):
        if entry:
            meta, path = entry.split(b"\t", 1)
            mode, kind, oid = meta.decode().split()
            require(kind == "blob", "Unsupported Git entry")
            objects["q-system-atlas/" + path.decode()] = (int(mode, 8), oid)
    with ZipFile(source) as archive:
        require(len(archive.infolist()) == len(objects) and set(archive.namelist()) == set(objects),
                "Source archive differs from Git directory")
        for info in archive.infolist():
            data = archive.read(info)
            actual = new_digest(algo, b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
            require(objects[info.filename] == (info.external_attr >> 16, actual), "Git mode or bytes differ in " + info.filename)
    return len(objects)


def check_budget(receipts, folder):
    measured = read(receipts/folder/"measurements.json")
    assessment = read(receipts/folder/"assessment.json")
    budget = read(receipts/folder/"budget.json")
    require(assessment["passed"] and not assessment["failures"], folder + " reported failures")
    require(all(measured[k] == budget[k] for k in ("base","head")), folder + " subject revisions differ")
    require(measured["environment"]["non_loopback_interfaces"] == 0 and
            measured["counts"]["analyzer"]["rules_sha256"] == RULES, folder + " environment or analyzer mismatch")
    cells = {(c["task"],c["cache"]):c for c in assessment["cells"]}
    keys = {(task,phase) for task,limits in budget["median_seconds"].items() for phase in limits}
    require(len(cells) == len(assessment["cells"]) and set(cells) == keys, folder + " lacks required cells")
    for task,limits in budget["median_seconds"].items():
        pairs = {}
        for phase,limit in limits.items():
            runs = [v for v in measured["measurements"][task] if v["cache"] == phase]
            identities = {v["repetition"] for v in runs}
            require(len(runs) == len(identities) and len(runs) >= budget["minimum_pairs"], folder + " lacks distinct repetitions")
            pairs[phase] = identities
            times, peaks = [v["seconds"] for v in runs], [v["peak_rss_kib"] for v in runs]
            require(all(x > 0 for x in times+peaks), "Non-positive measurement")
            cell = cells[task,phase]
            require(median(times) == cell["median_seconds"] <= limit and max(peaks) == cell["peak_rss_kib"] <= budget["peak_rss_kib"],
                    folder + " timing or resident memory failed")
        require(pairs["cold"] == pairs["warm"], folder + " unpaired phases")
    if folder == "many":
        require(measured["tested_atlas_commit"] == COMMIT and measured["budget_sha256"] == digest(receipts/folder/"budget.json"),
                "Many-module release or budget mismatch")
        for key in ("q_files","definitions","function_changes","changed_q_files"):
            require(measured["counts"][key] == budget[key], "Many-module input inventory differs")
        require(len(assessment["search"]) == 2, "Missing scale search")
        for item in assessment["search"]:
            vals = [v for v in measured["search"] if v["needle"] == item["needle"]]
            require(len(vals) == budget["minimum_pairs"] and median(v["seconds"] for v in vals) == item["median_seconds"] <= budget["search_median_seconds"],
                    "Search median differs or exceeds budget")
    else:
        require(assessment["measurements_sha256"] == digest(receipts/folder/"measurements.json")
                and assessment["budget_sha256"] == digest(receipts/folder/"budget.json"), "Public workload receipt mismatch")


def check_large(receipts):
    raw = read(receipts/"large/measurements.json")
    budget = read(receipts/"large/budget.json")
    require(raw["atlas"] == COMMIT and raw["passed"] and raw["protocol"]["sha256"] == digest(receipts/"large/budget.json"),
            "Large-module release or budget differs")
    pairs = {}
    for phase in ("cold", "warm"):
        rows = [r for r in raw["samples"] if r["cache"] == phase]
        pairs[phase] = {r["repetition"] for r in rows}
        require(len(rows) == len(pairs[phase]) and len(rows) >= budget["minimum_pairs"], "Large-module sample count wrong")
        require(0 < median(r["seconds"] for r in rows) == raw["median_seconds"][phase] <= budget[f"{phase}_bundle_median_seconds"],
                "Large-module median differs or exceeds threshold")
    require(pairs["cold"] == pairs["warm"] and 0 < max(r["peak_rss_kib"] for r in raw["samples"]) == raw["peak_rss_kib"] <= 1024*budget["peak_rss_mib"],
            "Large-module memory limit or sample pairing failed")
    require({(r["side"],r["line"]) for r in raw["citations"]} ==
            {(side,line) for side in ("base","head") for line in budget["edits_at_lines"]}, "Large-module citations missing")


def check_suites(receipts, source):
    summary = read(receipts/"qualification.json")
    methods = None
    expected_versions = {"39":"3.9.25","310":"3.10.20","311":"3.11.13","315":"3.15.2"}
    require(set(summary["suites"]) == set(expected_versions), "Incomplete platform matrix")
    for key, version in expected_versions.items():
        log = gzip.decompress((receipts/"suites"/("python"+key+".log.gz")).read_bytes())
        out = log.decode()
        suite = summary["suites"][key]
        require(suite["python"] == version and sha256(log).hexdigest() == suite["log_sha256"] and
                re.search(r"Ran 354 tests in [0-9.]+s\s+OK(?:\n|$)", out), "Unit matrix result differs")
        found = re.findall(r"^(test_\w+) \(([^)]+)\) \.\.\.", out, re.M)
        names = sorted({qual if qual.endswith("."+method) else qual+"."+method for method,qual in found})
        require(len(names) == len(found) == suite["tests"] == 354 and
                sha256("\n".join(names).encode()).hexdigest() == suite["distinct_test_names_sha256"], "Test set differs")
        require(methods is None or methods == names, "Platforms ran different methods")
        methods = names
    native = read(receipts/"checks/native.json")["runs"][0]
    require(native["passed"] and native["verified_checks"] == sum(c["checks"] for c in native["cases"]) == 88
            and len(native["cases"]) == 11, "Native q checks incomplete")
    with ZipFile(source) as archive:
        for case in native["cases"]:
            require(case["passed"] and case["exit_code"] == 0 and
                    case["source_sha256"] == sha256(archive.read("q-system-atlas/"+case["fixture"])).hexdigest(),
                    "Native pass or fixture hash differs")
        for folder, rel in (("torq","examples/ci-budget.json"),("many","examples/scale_corpus/budget.json"),
                            ("large","examples/large_module/protocol.json")):
            require(archive.read("q-system-atlas/"+rel) == (receipts/folder/"budget.json").read_bytes(),
                    "Budget differs from frozen source")
    jobs = read(receipts/"jenkins/jobs.json")
    expected_jobs = {"atlas-junit-pass":"SUCCESS","atlas-junit-fail":"FAILURE","atlas-resq-pass":"SUCCESS"}
    require(set(jobs) == set(expected_jobs), "Missing CI job")
    archive_files = set()
    with ZipFile(receipts/"jenkins/reviews.zip") as archived:
        for name, job in jobs.items():
            require(job["result"] == expected_jobs[name] and job["analyzer"]["rules_sha256"] == RULES
                    and set(job["archives"]) == {"review.json","review.txt","review.html"}, "CI status or reports differ")
            for file, expected in job["archives"].items():
                key = name+"/"+file
                require(sha256(archived.read(key)).hexdigest() == expected, "Jenkins artifact does not match its receipt")
                archive_files.add(key)
        require(len(archived.namelist()) == 9 and set(archived.namelist()) == archive_files, "Unexpected CI archives")
    upgrade = read(receipts/"upgrade.json")
    require(upgrade["releases"][-1]["revision"] == COMMIT and upgrade["prior_report_and_inputs_preserved"] and
            upgrade["rollback_review_byte_identical"] and upgrade["build_files"] == summary["build_hashes"],
            "Rollback or deployment identity differs")


def verify(package, receipts, repo):
    archive_checks = checksums(package, "SHA256SUMS")
    require(archive_checks == {"demo.zip","source.zip","parser.zip","manifest.json"}, "Incomplete package checksums")
    listed = checksums(receipts, "RECEIPT-SHA256SUMS")
    actual = {p.relative_to(receipts).as_posix() for p in receipts.rglob("*") if p.is_file() and p.name != "RECEIPT-SHA256SUMS"}
    require(listed == actual, "Unexpected or missing qualification file")
    manifest, summary = read(package/"manifest.json"), read(receipts/"qualification.json")
    require(manifest["revision"] == COMMIT == summary["revision"] and manifest["analyzer"]["rules_sha256"] == RULES, "Wrong frozen release")
    require(manifest["analyzer"]["atlas_version"] == VERSION and summary["build_hashes"]["manifest.json"] == digest(package/"manifest.json"),
            "Distribution manifest differs from qualified builds")
    for rel, expected in summary["build_hashes"].items():
        require(expected == digest(package/rel), "Artifact differs from qualified builds: " + rel)
    with ZipFile(package/"parser.zip") as arc:
        parser = json.loads(arc.read("manifest.json"))
        require(parser["library_sha256"] == sha256(arc.read("q.so")).hexdigest(), "Grammar library differs")
    for name in ("source","demo","parser"):
        require(digest(package/(name+".zip")) == manifest["artifacts"][name+".zip"]["sha256"], name + " manifest checksum differs")
        with ZipFile(package/(name+".zip")) as arc:
            require(arc.testzip() is None and len(arc.namelist()) == len(set(arc.namelist())), "Unreadable archive " + name)
    with ZipFile(package/"demo.zip") as arc:
        require(set(arc.namelist()) == {p.relative_to(package/"demo").as_posix() for p in (package/"demo").rglob("*") if p.is_file()}, "Extracted demo set differs")
        for name in arc.namelist():
            require((package/"demo"/name).read_bytes() == arc.read(name), "Extracted demo differs: " + name)
    semantic = read(receipts/"semantics/summary.json")
    require(semantic["passed"] and semantic["rules_sha256"] == [RULES] and len(semantic["checks"]) == 8, "Semantic qualification failed")
    for case in semantic["checks"]:
        require(case["passed"] and case["exit_code"] == 0 and case["stdout_sha256"] == digest(receipts/"semantics"/(case["name"]+".json")), "Semantic case failed: "+case["name"])
    for folder in ("torq","many"):
        check_budget(receipts, folder)
    check_large(receipts)
    check_suites(receipts, package/"source.zip")
    verified_sources = git_sources(repo, package/"source.zip") if repo else None
    if repo:
        require(verified_sources == manifest["source_entries"], "Git entry count differs")
    return dict(release=VERSION, commit=COMMIT, source_entries_compared_to_git=verified_sources,
                verified_qualification_files=len(listed), distribution_files=len(summary["build_hashes"]), performance_workloads=3)


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--package",required=True,type=Path)
    cli.add_argument("--receipts",type=Path,default=Path(__file__).resolve().parent)
    cli.add_argument("--repo",type=Path,help="Local Atlas Git repository containing the exact release commit")
    args=cli.parse_args()
    print(json.dumps(verify(args.package,args.receipts,args.repo),indent=2,sort_keys=True))
