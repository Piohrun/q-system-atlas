"""Rebuild the synthetic Git revision and compare trace, write and SQLite answers with recorded endpoints."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from native import HERE, LEGACY_REVISION, fixture, prove

PLAN = json.loads((HERE / "protocol.json").read_bytes())


def score(atlas, inputs):
    raw = {}
    for role in ("publisher","subscriber"):
        rows = [json.loads(line) for line in (inputs / (role+".jsonl")).read_text().splitlines()]
        raw[role] = {r["seq"]:r for r in rows if r["record"] in ("event", "event-v2")}
        assert rows[-1] == dict(record="finish",last_seq=len(raw[role]),dropped=0)
    app = json.loads((inputs/"application.json").read_bytes())
    for state in app.values():
        prove(state,PLAN)
    spec = inputs/"manifest.json"
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        repo = work / "repo"
        declared = json.loads(spec.read_bytes())
        revision = fixture(repo,legacy=declared["revision"] == LEGACY_REVISION)
        assert revision == declared["revision"]
        store = work/"evidence.sqlite"
        capture = work/"capture.json"
        cache = work/"cache.sqlite"
        def run(*args):
            return subprocess.check_output([str(atlas),*args],text=True)
        run("import-trace",spec,"--repo",repo,"--output",capture)
        trace = json.loads(run("trace",capture,"--repo",repo,"--compare-writes","--format","json","--cache",cache))
        run("index","--repo",repo,"--project","reconnect","--store",store,"--cache",cache)
        for _ in range(2):
            run("attach","--repo",repo,"--project","reconnect","--store",store,"--trace",capture,"--cache",cache)
        def lookup(term):
            return json.loads(run("evidence",term,"--project","reconnect","--store",store,"--revision",revision,"--format","json"))
        stored = lookup("trade")
        by_epoch = {ep:len(lookup(ep)["observations"]["rows"]) for ep in ("epoch-1","epoch-2","epoch-3")}
        orphan = lookup("orphan")["observations"]["rows"]
        orphan_kinds = sorted(r["kind"] for r in orphan)
        capture_sha = sha256(capture.read_bytes()).hexdigest()
        attachments = stored["observations"]["attachments"]
        assert len(attachments) == 1 and attachments[0]["receipts"]["trace"]["sha256"] == capture_sha
    def epochs(pair):
        sent = raw["publisher"][pair["send_seq"]]
        recv = raw["subscriber"][pair["receive_seq"]]
        assert sent["correlation"] == recv["correlation"] == pair["correlation"]
        return dict(correlation=pair["correlation"],declared=pair.get("connection"),
                    send_seq=pair["send_seq"],receive_seq=pair["receive_seq"],
                    sender_generation=sent.get("connection"),receiver_generation=recv.get("connection"))
    deliveries = [epochs(p) for p in trace["deliveries"]]
    stored_deliveries = [epochs(r["details"]) for r in stored["observations"]["rows"] if r["kind"] == "IPC delivery"]
    stored_markers = [r for r in stored["observations"]["rows"] if r["kind"].startswith("event ")]
    paths = trace["write_comparison"]["message_paths"]["paths"]
    linked = [dict(correlation=p["correlation"],generation=p.get("connection"),seq=m["seq"])
              for p in paths for m in p["writes"] if m["delivery_match"]]
    sqlite_writes = [dict(correlation=r["details"]["correlation"],generation=r["details"].get("connection"),
                          seq=r["details"]["write_seq"]) for r in stored["observations"]["rows"]
                     if r["kind"]=="IPC subscriber write" and r["site"]["verified"] and r["site"]["path"]=="subscriber.q"
                     and r["details"]["phase"]=="after-success" and r["details"]["function"]==".rx.take"]
    expected = {tuple(pair) for pair in PLAN["expected"]["paired"]}
    def correct(pairs):
        return (len(pairs) == len(expected) and {(p["declared"],p["correlation"]) for p in pairs} == expected
                and all(p["declared"] == p["sender_generation"] == p["receiver_generation"] for p in pairs))
    checks = dict(trace=correct(deliveries),sqlite=correct(stored_deliveries),
                  all_producer_markers=len(stored_markers)==sum(map(len,raw.values())),
                  source_matched_writes=sum(m["status"]=="declared statement matches source" for m in trace["write_comparison"]["markers"])==9,
                  write_deliveries=len(linked)==len(expected) and {(m["generation"],m["correlation"]) for m in linked}==expected,
                  sqlite_write_deliveries=sorted(sqlite_writes,key=lambda r:r["seq"])==sorted(linked,key=lambda r:r["seq"]) and len(sqlite_writes)==4,
                  searchable_generations=by_epoch=={"epoch-1":7,"epoch-2":13,"epoch-3":12},
                  orphan_lookup=orphan_kinds==["event insert","event insert","event receive","event send"])
    return dict(workload_sha256=sha256((HERE/"protocol.json").read_bytes()).hexdigest(),fixture_revision=revision,
                rules_sha256=stored["rules"],capture_sha256=capture_sha,sqlite_attachment_id=attachments[0]["attachment_id"],orphan_lookup_kinds=orphan_kinds,
                trace=deliveries,stored=stored_deliveries,limits=trace["limitations"],sqlite_marker_count=len(stored_markers),
                source_statuses=[m["status"] for m in trace["write_comparison"]["markers"]],linked_writes=linked,sqlite_linked_writes=sqlite_writes,
                sqlite_matches_per_generation=by_epoch,checks=checks)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--atlas",type=Path,default=HERE.parents[1]/"qatlas")
    parser.add_argument("--inputs",type=Path,default=HERE/"recorded-v2")
    parser.add_argument("--require-correct",action="store_true")
    args=parser.parse_args()
    result=score(args.atlas.resolve(),args.inputs.resolve())
    print(json.dumps(result,indent=2,sort_keys=True))
    if args.require_correct and not all(result["checks"].values()):
        raise SystemExit(1)
