"""Attach native lookup captures, remove the Git checkout and recover the source and observation in SQLite."""
import argparse
from concurrent.futures import ThreadPoolExecutor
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
from examples.foreign_keys import replay


def check(atlas):
    cmd = [sys.executable, str((atlas / "qatlas").resolve())]
    def call(*args, env=None, success=True):
        proc = subprocess.run([*cmd,*args], capture_output=True,text=True,env=env)
        if success and proc.returncode:
            raise ValueError(proc.stderr)
        return json.loads(proc.stdout) if success else proc

    with TemporaryDirectory(prefix="atlas-detached-lookups-") as d:
        root = Path(d)
        repo, store = root / "app", root / "evidence.sqlite"
        rev = replay.project(repo)
        group = ["--repo",repo,"--project","risk","--ref",rev,"--store",store]
        call("index",*group)
        captures = [HERE / "recorded" / (s+".json") for s in ("synthetic-intraday","synthetic-restart")]
        def attach(path):
            return call("attach", *group, "--lookup-observation",path)
        with ThreadPoolExecutor(max_workers=4) as pool:
            result = list(pool.map(attach, [*captures,*captures]))
        assert sum(r["created"] for r in result) == 2
        assert len({r["attachment_id"] for r in result}) == 2
        original = json.loads(captures[0].read_bytes())
        bad = root / "changed.json"
        original["windows"][0]["query"]["comparison"]["matching"] = 0
        bad.write_text(json.dumps(original))
        mismatch = call("attach",*group,"--lookup-observation",bad,success=False)
        assert mismatch.returncode != 0 and "Conflicting foreign-key observations" in mismatch.stderr
        shutil.rmtree(repo)
        before = sha256(store.read_bytes()).hexdigest()
        detached = ["evidence","--format","json","--project","risk","--revision",rev,"--store",store]
        empty_path = dict(os.environ,PATH="")
        for target in ("fkPeopleA.desk","fkPeopleB.desk",".fk.desk","trader.desk"):
            report = call(*detached,target,env=empty_path)
            assert report["observations"]["total"] > 0
            for row in report["observations"]["rows"]:
                assert row["site"]["blob"] and row["site"]["path"] == "src/app.q"
                if target.startswith("fkPeople"):
                    assert row["basis"] == "observed agreement"
        no_match = call(*detached,".fk.desk","--process","absent-instance",env=empty_path)
        assert no_match["observations"]["total"] == 0
        after = sha256(store.read_bytes()).hexdigest()
        assert before == after
        return dict(revision=rev, artifact_sha256=[sha256(p.read_bytes()).hexdigest() for p in captures],
                    concurrent_attempts=4, unique_attachments=2, conflicting_update_rejected=True,
                    detached_positive_queries=4, detached_wrong_instance_queries=1,
                    store_hash_unchanged=True, executable_path_during_queries="empty")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--atlas", type=Path, default=HERE.parents[1])
    print(json.dumps(check(p.parse_args().atlas), indent=2, sort_keys=True))
