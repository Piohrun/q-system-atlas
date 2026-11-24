"""Regenerate portable system-demo captures from the synthetic suite and a supplied resQ executable."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import create_demo
from atlas.evidence import artifact_receipt, load_evidence


def select(row, keys):
    return {key: row[key] for key in keys if key in row}


def collect(runner, out):
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp, "project")
        commits = create_demo(repo, system=True)
        for side, revision in zip(("base", "head"), commits):
            checkout = Path(tmp, side)
            subprocess.run(["git", "clone", "--quiet", "--local", repo, checkout], check=True)
            subprocess.run(["git", "-C", checkout, "checkout", "--quiet", "--detach", revision], check=True)
            subprocess.run([runner, "cover", "tests", "--source", "src", "-cov-contexts", "-cov-statements",
                           "-json", "-junit", "-outDir", "artifacts"], cwd=checkout, check=True, timeout=90)
            report_path, coverage_path = (checkout / "artifacts" / f for f in ("test-results.json", "coverage.json"))
            raw = load_evidence(report_path, coverage_path, revision)
            rpt, cov, state = (json.loads(p.read_bytes()) for p in [report_path, coverage_path, checkout / "state.json"])
            if rpt["run"]["vcs"]["sha"] != revision or rpt["run"]["vcs"]["dirty"]:
                raise ValueError("Expected a capture with a clean measured Git revision")
            meta = select(rpt, ["schemaVersion", "framework", "frameworkVersion"])
            join_id = "system-demo-" + side
            report = dict(meta, run={"id": join_id, "vcs":select(rpt["run"]["vcs"], ["sha","dirty"]),
                                     "completion":rpt["run"]["completion"]},
                          tests=[select(t, ["testId","caseId","suite","description","status","file","line","kind","assertsRun"]) for t in rpt["tests"]],
                          diagnostics=[select(d,["type","severity","phase","message"]) for d in rpt["diagnostics"]])
            coverage = dict(meta, kind=cov["kind"], runId=join_id,
                            summary=select(cov["summary"],["statementMode","statementSiteInstrumentationComplete"]),
                            files=[select(f, ["path","statementSites","branches"]) for f in cov["files"]],
                            contextMeasurement=cov["contextMeasurement"])
            obs = dict(scenario="Repricing two trades", path="src/pricing.q", function=".desk.reprice",
                       source_sha256=hashlib.sha256((checkout / "src/pricing.q").read_bytes()).hexdigest(),
                       values={"Returned rows":state["returnedRows"], "Stored trade.px":state["storedPrices"]})
            dest = out / side
            dest.mkdir(parents=True, exist_ok=True)
            portable_receipts = {}
            receipt_names = {"test-results.json": "resq_report", "coverage.json": "resq_coverage"}
            for file, data in [("test-results.json",report), ("coverage.json",coverage),
                               ("state.json",{"schema_version":1,"observations":[obs]})]:
                payload = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")
                (dest / file).write_bytes(payload)
                if file in receipt_names:
                    portable_receipts[receipt_names[file]] = artifact_receipt(payload)
            # Portable artifacts have new bytes and a stable replacement run ID.
            expected = dict(raw, run_id=join_id, artifacts=portable_receipts)
            if load_evidence(dest / "test-results.json", dest / "coverage.json", revision) != expected:
                raise ValueError("Portable capture differs from the measured test evidence")


if __name__ == "__main__":
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument("--resq", required=True, type=Path)
    cmd.add_argument("--out", required=True, type=Path)
    args = cmd.parse_args()
    collect(args.resq.resolve(), args.out.resolve())
