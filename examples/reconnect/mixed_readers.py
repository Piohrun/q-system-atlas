"""Exercise the actual tagged RC1 and current CLI against original and protected reconnect evidence."""
import argparse
import gzip
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from native import HERE, fixture
from upgrade import upgrade
from atlas.demo import create_demo

RC1 = "29e5b244a88a3b8eb024c696fad53d5d9ab02afa"


def run(cli,*args):
    return subprocess.run([cli,*args],capture_output=True,text=True,timeout=90)


def success(cli,*args):
    p = run(cli,*args)
    if p.returncode:
        raise ValueError(p.stderr)
    return p.stdout


def rejected(cli, phrase, *args):
    p = run(cli,*args)
    if not p.returncode or phrase not in p.stderr:
        raise ValueError(f"Expected refusal containing {phrase!r}, got {p.returncode}: {p.stderr}")
    return dict(exit=p.returncode,reason=phrase)


def pairs(view):
    return [[p.get("connection"),p["correlation"],p["send_seq"],p["receive_seq"]] for p in view["deliveries"]]


def load(path):
    return json.loads(path.read_bytes())


def wire_check(old, new):
    source = old.parent
    sha = subprocess.check_output(["git","-C",source,"rev-parse","HEAD"],text=True).strip()
    dirty = subprocess.check_output(["git","-C",source,"status","--porcelain","--untracked-files=all","--","qatlas","atlas","vendor"])
    if sha != RC1 or dirty:
        raise ValueError("The reference executable must come from a clean v0.5.0-rc.1 source checkout.")
    report = dict(rc1_commit=sha,rc1_entrypoint_sha256=sha256(old.read_bytes()).hexdigest())
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        repo = work/"app"
        rev = fixture(repo,legacy=True)
        original = work/"original.json"
        original.write_bytes(gzip.decompress((HERE/"legacy/unprotected-v1-trace.json.gz").read_bytes()))
        receipt = upgrade(original,work/"normalized",repo)
        raw = upgrade(HERE/"recorded/manifest.json",work/"raw",repo)
        protected = work/"normalized/trace.json"
        assert (work/"raw/trace.json").read_bytes() == protected.read_bytes()
        assert receipt["original"]["sha256"] == load(HERE/"qualified.json")["capture_sha256"]
        report.update(original=receipt["original"],protected=receipt["trace"],raw_upgrade=raw)
        current = lambda *args: success(new,*args)
        prior = lambda *args: success(old,*args)
        def evidence(cli,store,token="orphan",rules=None):
            opts=["--rules",rules] if rules is not None else []
            return json.loads(success(cli,"evidence",token,"--store",store,"--project","reconnect","--revision",rev,"--format","json",*opts))
        def index(cli,store):
            success(cli,"index","--repo",repo,"--project","reconnect","--store",store)
        def attach(cli,store,capture):
            success(cli,"attach","--repo",repo,"--project","reconnect","--store",store,"--trace",capture)
        def bundle(cli,trace,output):
            success(cli,"bundle","--repo",repo,"--base","HEAD","--head-trace",trace,"--out",output)
            return load(output/"data/trace.json")
        down = work/"stripped.json"
        prior("import-trace",HERE/"recorded/manifest.json","--repo",repo,"--output",down)
        report["rc1_old_input"] = dict(
            raw_import_generations=sum("connection" in e for e in load(down)["events"]),
            original_generations=sum("connection" in e for e in load(original)["events"]),
            trace=pairs(json.loads(prior("trace",original,"--repo",repo,"--format","json"))),
            bundle=pairs(bundle(old,original,work/"old-bundle")))
        db=work/"old.sqlite"
        index(old,db)
        attach(old,db,original)
        bad=evidence(old,db)
        report["rc1_old_input"].update(orphan_rows=sorted(r["kind"] for r in bad["observations"]["rows"]),
                                       rules=bad["rules"],attachment_receipt=bad["observations"]["attachments"][0]["receipts"]["trace"])
        prior_answer=report["rc1_old_input"]
        assert prior_answer["original_generations"]==24 and prior_answer["raw_import_generations"]==0
        assert prior_answer["trace"]==prior_answer["bundle"] and [None,"orphan",3,7] in prior_answer["trace"]
        assert "IPC delivery" in prior_answer["orphan_rows"]
        try:
            upgrade(down,work/"refused-empty-upgrade",repo)
        except ValueError as exc:
            assert "No recorded transport generation" in str(exc) and not (work/"refused-empty-upgrade").exists()
        else:
            raise ValueError("Already-stripped evidence was promoted.")
        safe_store=work/"refuse.sqlite"
        index(old,safe_store)
        spec=work/"raw/manifest.json"
        overlaid=work/"raw/legacy-envelope.json"
        overlaid.write_text(json.dumps(dict(load(spec),schema_version=1)))
        checks={}
        checks["normalized_trace"]=rejected(old,"schema_version 1","trace",protected,"--repo",repo)
        checks["manifest"]=rejected(old,"schema_version 1","import-trace",spec,"--repo",repo,"--output",work/"no-trace")
        checks["manifest_v1_over_v2_raw"]=rejected(old,"Unrecognized probe record 'event-v2'","import-trace",overlaid,
                                                   "--repo",repo,"--output",work/"no-trace")
        for option in ("--head-trace","--replay"):
            checks["bundle_"+option[2:]]=rejected(old,"schema_version 1","bundle","--repo",repo,"--base","HEAD",
                                                   option,protected,"--out",work/"no-bundle")
        checks["sqlite_attach"]=rejected(old,"schema_version 1","attach","--repo",repo,"--project","reconnect",
                                         "--store",safe_store,"--trace",protected)
        assert not (work/"no-trace").exists() and not (work/"no-bundle").exists()
        assert evidence(old,safe_store)["observations"]["total"]==0
        report["rc1_protected"]=dict(rejections=checks,sqlite_orphan_rows=0,bundle_written=False,trace_written=False)
        report["current_rejects_v1_generation"]=dict(normalized=rejected(new,"requires atlas-trace schema_version 2","trace",original,"--repo",repo),
            raw=rejected(new,"requires a v2 manifest","import-trace",HERE/"recorded/manifest.json","--repo",repo),
            downgraded_manifest=rejected(new,"requires raw event records","import-trace",overlaid,"--repo",repo))
        expected=[["epoch-1","repeat",1,1],["epoch-2","repeat",2,4],["epoch-3","repeat",6,12],["epoch-3","single",8,16]]
        decoded=pairs(json.loads(current("trace",protected,"--repo",repo,"--format","json")))
        bundled=pairs(bundle(new,protected,work/"new-bundle"))
        assert decoded==bundled==expected
        store=work/"new.sqlite"
        index(new,store)
        attach(new,store,protected)
        good=evidence(new,store)
        attachment=good["observations"]["attachments"][0]
        types=sorted(r["kind"] for r in good["observations"]["rows"])
        assert types==["event insert","event insert","event receive","event send"]
        assert attachment["trace_schema_version"]==2 and attachment["receipts"]["trace"]==receipt["trace"]
        report["current_protected"]=dict(trace=decoded,bundle=bundled,orphan_rows=types,rules=good["rules"],
                                         attachment_receipt=attachment["receipts"]["trace"],schema_version=attachment["trace_schema_version"])
        # Upgrade one existing store while keeping the unsafe historic conclusion reproducible under its old rules.
        index(new,db)
        current("attach","--repo",repo,"--project","reconnect","--store",db,"--trace",protected,"--rules",good["rules"])
        ambiguous=rejected(new,"Multiple analyzers indexed this revision","evidence","orphan","--store",db,"--project",
                           "reconnect","--revision",rev,"--format","json")
        historical=evidence(new,db,rules=bad["rules"])
        corrected=evidence(new,db,rules=good["rules"])
        assert historical["observations"]==bad["observations"] and corrected["observations"]==good["observations"]
        report["upgraded_store"]=dict(unselected=ambiguous,unchanged_historical_receipt=prior_answer["attachment_receipt"],
                protected_receipt=attachment["receipts"]["trace"],historic_orphan_edges=sum(
                    r["kind"]=="IPC delivery" for r in historical["observations"]["rows"]),current_orphan_edges=sum(
                    r["kind"]=="IPC delivery" for r in corrected["observations"]["rows"]))
        native_repo=work/"native-v2-repo"
        native_revision=fixture(native_repo)
        native_spec=HERE/"recorded-v2/manifest.json"
        assert load(native_spec)["revision"] == native_revision
        emitted=work/"fresh-native-v2.json"
        current("import-trace",native_spec,"--repo",native_repo,"--output",emitted)
        report["native_v2"]=dict(revision=native_revision,trace_sha256=sha256(emitted.read_bytes()).hexdigest(),
                original_control_identical=(HERE/"recorded/application.json").read_bytes()==(HERE/"recorded-v2/application.json").read_bytes(),
                current=pairs(json.loads(current("trace",emitted,"--repo",native_repo,"--format","json"))),
                rc1_raw=rejected(old,"schema_version 1","import-trace",native_spec,"--repo",native_repo),
                rc1_normalized=rejected(old,"schema_version 1","trace",emitted,"--repo",native_repo))
        assert report["native_v2"]["current"]==expected and report["native_v2"]["original_control_identical"]
        legacy_repo=work/"unscoped-app"
        _,legacy_rev=create_demo(legacy_repo,system=True)
        manifest=HERE.parent/"replay/import/manifest.json"
        old_response=json.loads(prior("import-trace",manifest,"--repo",legacy_repo))
        new_response=json.loads(current("import-trace",manifest,"--repo",legacy_repo))
        assert old_response==new_response
        raw=work/"ordinary-v1.json"
        raw.write_text(json.dumps(old_response))
        old_trace=pairs(json.loads(prior("trace",raw,"--repo",legacy_repo,"--format","json")))
        new_trace=pairs(json.loads(current("trace",raw,"--repo",legacy_repo,"--format","json")))
        assert old_trace==new_trace and len(new_trace)==1
        report["genuine_legacy_v1"]=dict(revision=legacy_rev,identical_raw_import=True,deliveries=new_trace)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rc1",required=True,type=Path)
    p.add_argument("--atlas",default=HERE.parents[1]/"qatlas",type=Path)
    args=p.parse_args()
    print(json.dumps(wire_check(args.rc1.resolve(),args.atlas.resolve()),indent=2,sort_keys=True))
