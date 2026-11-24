"""Create a reproducible Git application, its source locations and the raw capture manifest."""
from hashlib import sha256
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]))
from atlas.demo import fixture_git

SOURCES=("business.q","recorder.q","worker.q")


def fixture(repo):
    git=fixture_git(repo)
    for name in SOURCES:
        (repo/name).write_bytes((HERE/name).read_bytes())
    git("add",".")
    git("commit","-qm","Run a synthetic booking ledger with an optional bounded q recorder")
    return git("rev-parse","HEAD")


def manifest(revision,run,runtime):
    def at(needle):
        lines=(HERE/"worker.q").read_text().splitlines()
        indexes=[n for n,s in enumerate(lines,1) if needle in s]
        index,=indexes
        return dict(source="worker.q",line=index)
    return dict(schema_version=2,revision=revision,run_id=run,scenario="Book synthetic quantities across durable checkpoints",
                runtime=runtime,producer="Synthetic bounded q recorder",sources=[dict(id=n,path=n,scope="revision",sha256=sha256((HERE/n).read_bytes()).hexdigest()) for n in SOURCES],
                sites=dict(enter=at(";`enter;"),leave=at(";`leave;"),added=at(";`added;")),streams=[])
