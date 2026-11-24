"""Exercise the ordinary detached evidence search before adding checkpoint-aware run lookup."""
from argparse import ArgumentParser
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from examples.recording_segments.fixture import HERE, fixture


def call(atlas, *args, cwd=None):
    return subprocess.check_output([str(atlas), *map(str, args)], text=True, cwd=cwd)


def counted(root, spec, run, attempted, *, process="no-events", close="checkpoint-v2"):
    """A single synthetic raw interval whose reported drop count is independently known."""
    folder = root / run
    folder.mkdir()
    trailer = dict(record=close, run_id=run, process=process, segment=1, first_seq=1,
                   last_seq=attempted, dropped=attempted)
    payload = json.dumps(trailer, sort_keys=True).encode() + b"\n"
    (folder / "part.jsonl").write_bytes(payload)
    manifest = dict(spec, run_id=run, streams=[dict(id=process, label="quiet worker", segments=[
        dict(log="part.jsonl", bytes=len(payload), sha256=sha256(payload).hexdigest())])])
    path = folder / "manifest.json"
    path.write_text(json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8")
    return path


def inputs(source):
    repo = source / "app"
    revision = fixture(repo)
    raw = HERE / "recorded" / "crashed"
    real = [raw / "at-crash.json", raw / "manifest.json"]
    spec = json.loads(real[0].read_bytes())
    for name, count in (("lost-markers", 3), ("empty-checkpoint", 0)):
        real.append(counted(source, spec, name, count))
    return repo, revision, real


def populate(atlas, inputs_root, db):
    repo, revision, manifests = inputs(inputs_root)
    cache = inputs_root / "cache.sqlite"
    call(atlas, "index", "--repo", repo, "--ref", revision, "--store", db, "--project", "booking", "--cache", cache)
    captures = []
    for i, manifest in enumerate(manifests):
        capture = inputs_root / f"trace-{i}.json"
        call(atlas, "import-trace", manifest, "--repo", repo, "--output", capture)
        captures.append(capture)
        call(atlas, "attach", "--repo", repo, "--ref", revision, "--project", "booking", "--store", db,
             "--trace", capture, "--cache", cache)
    return revision, captures


def lookup(atlas, store, revision, term):
    return json.loads(call(atlas, "evidence", term, "--project", "booking", "--store", store, "--revision", revision,
                           "--format", "json", cwd=store.parent))["observations"]


def check(atlas):
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        src = root / "producer"
        src.mkdir()
        db = root / "store.sqlite"
        revision, _ = populate(atlas, src, db)
        shutil.rmtree(src)
        probe = {}
        for term in ("bounded-crash", "lost-markers", "empty-checkpoint", "orders"):
            rows = lookup(atlas, db, revision, term)
            probe[term] = dict(total=rows["total"], attachments=len(rows["attachments"]),
                               marker_positions=[[r["process"], r["details"]["seq"]] for r in rows["rows"] if "seq" in r["details"]])
        assert all(probe[term]["total"] == 0 for term in ("bounded-crash", "lost-markers", "empty-checkpoint"))
        assert sorted(probe["orders"]["marker_positions"]) == [["book@1",2], ["book@1",2], ["book@2",2]]
        return dict(revision=revision, evidence=probe)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--atlas", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(check(args.atlas.resolve()), sort_keys=True, indent=2))
