"""Compare closed segment and single-file imports of the same frozen native q events."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from examples.reconnect.native import HERE as RECONNECT, fixture


def receipt(raw):
    return {"bytes": len(raw), "sha256": sha256(raw).hexdigest()}


def save(path, document):
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_part(root, name, rows):
    payload = b"".join(json.dumps(row, sort_keys=True).encode() + b"\n" for row in rows)
    (root / name).write_bytes(payload)
    return dict(log=name, **receipt(payload))


def split_logs(root):
    """Partition two genuine complete logs every four event attempts with no new markers."""
    original = RECONNECT / "recorded-v2"
    spec = json.loads((original / "manifest.json").read_bytes())
    for stream in spec["streams"]:
        log = stream.pop("log")
        rows = [json.loads(row) for row in (original / log).read_bytes().splitlines()]
        finish = rows.pop()
        assert finish == dict(record="finish", last_seq=len(rows), dropped=0)
        assert [row["seq"] for row in rows] == list(range(1, len(rows) + 1))
        stream["segments"] = []
        for start in range(0, len(rows), 4):
            group = rows[start:start + 4]
            ordinal = len(stream["segments"]) + 1
            closing = "finish-v2" if start + len(group) == len(rows) else "checkpoint-v2"
            trailer = dict(record=closing, run_id=spec["run_id"], process=stream["id"],
                           segment=ordinal, first_seq=start + 1, last_seq=start + len(group), dropped=0)
            name = f'{stream["label"]}.{ordinal}.jsonl'
            stream["segments"].append(write_part(root, name, [*group, trailer]))
    save(root / "manifest.json", spec)
    return spec


def view_without_segments(view):
    stripped = deepcopy(view)
    del stripped["probe_manifest"]
    for process in stripped["processes"]:
        del process["segments"]
    return stripped


def browser_receipts(bundle, expected):
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run the browser qualification in a loopback-only namespace.")
    from examples.browser_scale.firefox import launch
    with launch() as browser:
        browser.command("Navigate", {"url": (bundle / "index.html").as_uri()})
        browser.click('a[href="replay-1.html"]')
        browser.wait("location.pathname.endsWith('replay-1.html') && document.querySelectorAll('details summary').length > 0")
        actual = {}
        for pid, hashes in expected.items():
            selector = "details:has(ol)"
            opened = browser.js("""
                const el = Array.from(document.querySelectorAll(arguments[0]))
                  .find(e => e.querySelector('summary')?.textContent === 'Recording segments for ' + arguments[1]);
                if (!el) return [];
                el.querySelector('summary').click();
                return el.open ? Array.from(el.querySelectorAll('li code'), c => c.innerText) : [];
            """, selector, pid)
            assert opened == hashes
            actual[pid] = len(opened)
        return actual


def qualify(atlas, browser):
    with TemporaryDirectory(prefix="qatlas-trace-segments-") as tmp:
        root = Path(tmp)
        repo, raw, store = root / "repo", root / "raw", root / "store.sqlite"
        raw.mkdir()
        revision = fixture(repo)
        spec = split_logs(raw)
        assert spec["revision"] == revision
        cache, bundle = root / "cache.sqlite", root / "review"

        def command(*args):
            return subprocess.check_output([str(atlas), *map(str, args)], text=True, cwd=root)

        def trace(spec_path, capture):
            command("import-trace", spec_path, "--repo", repo, "--output", capture)
            return json.loads(command("trace", capture, "--repo", repo, "--compare-writes",
                                      "--format", "json", "--cache", cache))

        baseline = root / "one.json"
        single = trace(RECONNECT / "recorded-v2" / "manifest.json", baseline)
        original_receipt = receipt(baseline.read_bytes())
        assert original_receipt["sha256"] == json.loads((RECONNECT / "qualified-v2.json").read_bytes())["capture_sha256"]
        capture = root / "parts.json"
        segmented = trace(raw / "manifest.json", capture)
        assert view_without_segments(segmented) == single
        assert segmented["probe_manifest"] == receipt((raw / "manifest.json").read_bytes())
        expected = {}
        for stream in spec["streams"]:
            p = next(p for p in segmented["processes"] if p["id"] == stream["id"])
            parts = p["segments"]
            expected[p["id"]] = []
            for indexed, declared in zip(parts, stream["segments"]):
                original = receipt((raw / declared["log"]).read_bytes())
                assert indexed["artifact"] == original
                assert indexed["recorded"] == indexed["last_seq"] - indexed["first_seq"] + 1
                assert indexed["missing"] == indexed["dropped"] == 0
                expected[p["id"]].append(original["sha256"])
            assert len(parts) == len(stream["segments"])

        command("bundle", "--repo", repo, "--base", revision, "--head", revision,
                "--replay", capture, "--cache", cache, "--out", bundle)
        replay = json.loads((bundle / "data/replay-1.json").read_bytes())
        assert replay["processes"] == segmented["processes"]
        assert replay["probe_manifest"] == segmented["probe_manifest"]
        command("index", "--repo", repo, "--project", "segments", "--store", store, "--cache", cache)
        for _ in range(2):
            command("attach", "--repo", repo, "--project", "segments", "--store", store,
                    "--trace", capture, "--cache", cache)
        shutil.rmtree(repo)
        shutil.rmtree(raw)
        capture.unlink()
        baseline.unlink()
        cache.unlink()
        observations = json.loads(command("evidence", "trade", "--store", store, "--project",
                                          "segments", "--revision", revision, "--format", "json"))["observations"]
        attachment, = observations["attachments"]
        assert attachment["processes"] == segmented["processes"]
        assert attachment["probe_manifest"] == segmented["probe_manifest"]
        delivered = [r for r in observations["rows"] if r["kind"] == "IPC delivery"]
        writes = [r for r in observations["rows"] if r["kind"] == "IPC subscriber write"]
        assert len(delivered) == len(writes) == len(single["deliveries"]) == 4
        result = dict(revision=revision, single_file_capture=original_receipt, manifest=segmented["probe_manifest"],
                      processes=segmented["processes"], events=len(single["events"]), deliveries=len(delivered),
                      source_matched_subscriber_writes=len(writes), detached_attachment=attachment["receipts"]["trace"],
                      detached_store_has_all_segment_receipts=True, identical_source_and_runtime_answers=True)
        if browser:
            result["offline_firefox_disclosed_segments"] = browser_receipts(bundle, expected)
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--atlas", type=Path, default=ROOT / "qatlas")
    p.add_argument("--browser", action="store_true")
    args = p.parse_args()
    print(json.dumps(qualify(args.atlas.resolve(), args.browser), indent=2, sort_keys=True))
