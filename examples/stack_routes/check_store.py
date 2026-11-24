"""Verify that both native call routes survive transferring the store and deleting the Git repository."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from examples.stack_routes.capture import fixture


def check(atlas):
    cmd = [sys.executable, (atlas/"qatlas").resolve()]
    with TemporaryDirectory(prefix="qatlas-transferred-routes-") as temp:
        repo, db = Path(temp,"app"), Path(temp,"builder.sqlite")
        revs = fixture(repo)
        common = ["--project","routes","--store",db]
        subprocess.run([*cmd,"index",*common,"--repo",repo,"--ref",revs["base"],"--ref",revs["head"]],
                       check=True,stdout=subprocess.DEVNULL)
        for side in revs:
            for path in sorted((HERE/"recorded").glob(f"route-{side}-*.json")):
                response = json.loads(subprocess.check_output([*cmd,"attach",*common,"--repo",repo,"--ref",revs[side],
                                                              "--stack-samples",path]))
                assert response["receipts"]["stack_samples"]["sha256"] == sha256(path.read_bytes()).hexdigest()
        transferred = Path(temp,"analyst.sqlite")
        shutil.copyfile(db,transferred)
        db.unlink()
        shutil.rmtree(repo)
        original = sha256(transferred.read_bytes()).hexdigest()
        empty = dict(os.environ,PATH="")
        results = {}
        for side,expected in (("base",".route.a"),("head",".route.b")):
            query = [*cmd,"evidence","--project","routes","--store",transferred,"--revision",revs[side]]
            records = json.loads(subprocess.check_output([*query,".route.left","--format","json"],env=empty))
            rows = [r for r in records["observations"]["rows"] if r["kind"]=="sampled call"]
            assert len(rows)==5
            for r in rows:
                d = r["details"]
                assert (d["caller"],d["callee"],d["adjacent"],d["observed"])==(".route.left",expected,5,10)
                assert all(d[k]["blob"]==r["site"]["blob"] and d[k]["path"]=="worker.q" for k in ("caller_site","callee_site"))
            instance = rows[0]["process"]
            text = subprocess.check_output([*query,expected,"--process",instance],env=empty,text=True)
            assert f"→ {expected} · 5/10 observed snapshots" in text
            results[side] = dict(revision=revs[side], distinct_processes=len({r["process"] for r in rows}),
                                 callee=expected, numerator_per_run=5, observed_per_run=10)
        assert sha256(transferred.read_bytes()).hexdigest() == original
        return dict(routes=results, raw_capture_receipts=10, checkout_removed=True, executable_path="empty", store_unchanged=True)


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--atlas",type=Path,default=HERE.parents[1])
    print(json.dumps(check(cli.parse_args().atlas),sort_keys=True,indent=2))
