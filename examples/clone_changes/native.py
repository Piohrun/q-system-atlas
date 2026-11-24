"""Run independent synthetic fee assertions and emit ordinary JUnit verdicts for a two-revision review."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree as ET

CASES = {
    "base": ("bf7146222a4bb6568831efcb21391eb9d622529f", 51),
    "head": ("5cc0258d6403b038cd83b08f8091a7f67c853d96", 53),
}


def measure(repo, binary, destination):
    if destination.exists():
        raise ValueError("Choose a fresh output directory")
    destination.mkdir(parents=True)
    outcomes = {}
    for side, (sha, front_expected) in CASES.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for script in ("front.q", "back.q"):
                raw = subprocess.check_output(["git", "-C", repo, "cat-file", "blob", f"{sha}:{script}"])
                (root / script).write_bytes(raw)
            (root / "check.q").write_text(
                '\\l front.q\n\\l back.q\n-1 "CHECK ",.j.j (string .z.K;string .z.k;.front.fee 2;.back.fee 2);\nexit 0\n'
            )
            run = subprocess.run(
                [binary, "check.q", "-q"], cwd=root, capture_output=True, timeout=8, check=True
            )
            if run.stderr.strip() or not run.stdout.startswith(b"CHECK "):
                raise ValueError("Unexpected native q output")
            version, build, front, back = json.loads(run.stdout[6:])
            cases = (("front", front, front_expected), ("back", back, 51))
            suite = ET.Element(
                "testsuite",
                name="synthetic fee checks",
                tests="2",
                failures=str(sum(a != b for _, a, b in cases)),
            )
            for scope, actual, expected in cases:
                case = ET.SubElement(suite, "testcase", classname="fees", name=scope + " fee for amount 2")
                if actual != expected:
                    ET.SubElement(case, "failure").text = f"Actual {actual}; expected {expected}."
            ET.ElementTree(suite).write(destination / (side + ".xml"), encoding="utf-8", xml_declaration=True)
            outcomes[side] = dict(
                revision=sha,
                runtime=version + " " + build,
                amount=2,
                front=front,
                back=back,
                expected_front=front_expected,
                expected_back=51,
            )
            if front != front_expected or back != 51:
                raise ValueError("A native business assertion failed")
    (destination / "readings.json").write_text(json.dumps(outcomes, sort_keys=True, indent=2) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--repo", type=Path, required=True)
    p.add_argument("--q", default="q")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    binary = shutil.which(args.q)
    if not binary:
        p.error("A locally licensed q executable is required")
    measure(args.repo, binary, args.out)
