"""Build two source snapshots, then query the SQLite copy after removing the fixture checkout."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from atlas.demo import create_demo


def main(destination):
    destination.mkdir()
    store = destination.resolve() / "evidence.sqlite"
    cli = [sys.executable, str(ROOT / "qatlas")]
    with TemporaryDirectory() as tmp:
        repo = Path(tmp) / "app"
        base, head = create_demo(repo,system=True)
        original = Path(tmp) / "original.sqlite"
        subprocess.run([*cli,"index","--project","synthetic/desk","--repo",str(repo),"--ref",base,
                        "--ref",head,"--store",str(original)],check=True,capture_output=True)
        shutil.copyfile(original,store)
    cmd = [*cli,"evidence","price update","--project","synthetic/desk","--revision",head,"--store",str(store),"--format","json"]
    offline = dict(os.environ,PATH="")
    first = subprocess.check_output(cmd,cwd=destination,env=offline)
    if first != subprocess.check_output(cmd,cwd=destination,env=offline):
        raise ValueError("Repeated portable queries differed")
    report = json.loads(first)
    if ".desk.reprice" not in {r["target"] for r in report["relationships"]["rows"]}:
        raise ValueError("Expected the capability's link to the q pricing function")
    (destination / "capability.json").write_bytes(first)
    print(f"Stored two revisions and verified a portable authored-capability lookup. Head {head}")


if __name__ == "__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--out",type=Path,required=True,help="New directory for evidence.sqlite and capability.json.")
    main(cli.parse_args().out)
