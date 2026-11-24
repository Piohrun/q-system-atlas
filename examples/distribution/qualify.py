"""Exercise two trusted Atlas distributions and compare two builds of the new one, offline."""
import argparse
import hashlib
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


FILES = {"source.zip", "parser.zip", "demo.zip", "manifest.json", "SHA256SUMS"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def files_at(root):
    return {p.relative_to(root).as_posix(): file_hash(p) for p in root.rglob("*") if p.is_file()}


def verify_demo(generated, packaged, source, manifest):
    expected = files_at(generated)
    # Older standalone demos had no license entry or manifest field.
    if "demo_license" in manifest:
        require(manifest["demo_license"] == "LICENSE", "Unexpected demo license path")
        expected["LICENSE"] = file_hash(source / "LICENSE")
    require(expected == files_at(packaged), "Packaged demo differs from selected source license or compiler-free rebuild")


def verify_sources(archive, repo, revision):
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_NO_LAZY_FETCH="1", GIT_ALLOW_PROTOCOL="")
    raw = subprocess.check_output(["git","--no-replace-objects","-C",repo,"ls-tree","-rz","--full-tree",revision], env=env)
    expected = {}
    for record in raw.split(b"\0"):
        if record:
            header, name = record.split(b"\t", 1)
            mode, kind, oid = header.decode("ascii").split()
            require(kind == "blob", "Unsupported Git object in source distribution")
            expected["q-system-atlas/" + name.decode("utf-8")] = (int(mode,8), oid)
    with ZipFile(archive) as z:
        require(len(z.infolist()) == len(expected) and set(z.namelist()) == set(expected), "Archive paths differ from Git")
        for item in z.infolist():
            mode, oid = expected[item.filename]
            data = z.read(item)
            obj = b"blob " + str(len(data)).encode("ascii") + b"\0" + data
            digest = hashlib.new("sha1" if len(oid)==40 else "sha256", obj).hexdigest()
            require(item.external_attr >> 16 == mode and digest == oid, f"Source mode or bytes differ at {item.filename}")
    return len(expected)


def verify_inputs(bundle):
    actual = {p.name for p in bundle.iterdir()}
    require(actual == FILES, f"Unexpected package contents in {bundle}")
    manifest = json.loads((bundle / "manifest.json").read_bytes())
    sums = {}
    for line in (bundle / "SHA256SUMS").read_text(encoding="ascii").splitlines():
        digest, name = line.split("  ")
        require(name not in sums, "Duplicate checksum entry")
        sums[name] = digest
    expected = {name: file_hash(bundle / name) for name in FILES - {"SHA256SUMS"}}
    require(sums == expected, "Package checksum list differs from the files")
    require(set(manifest["artifacts"]) == {"source.zip","demo.zip","parser.zip"}, "Unexpected manifest archives")
    for name, value in manifest["artifacts"].items():
        require(value == {"sha256": expected[name], "bytes": (bundle/name).stat().st_size}, f"Bad manifest entry for {name}")
        with ZipFile(bundle/name) as archive:
            require(archive.testzip() is None, f"CRC mismatch in {name}")
    return manifest


def invoke(installation, env, *args, check=True):
    return subprocess.run([installation / "q-system-atlas/qatlas", *args], cwd=installation, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=check, timeout=120)


def verify_rollout(previous, first, rebuilt, repo):
    require([name for _, name in socket.if_nameindex()] == ["lo"], "Run qualification in an isolated Linux network namespace")
    manifests = [verify_inputs(d) for d in (previous, first, rebuilt)]
    require(files_at(first) == files_at(rebuilt), "Two builds of the candidate differ")
    old, new = manifests[:2]
    require(old["revision"] != new["revision"], "The upgrade requires different source commits")
    with TemporaryDirectory(prefix="qatlas-qualify-") as td:
        work = Path(td)
        tools = work / "analyst-tools"
        tools.mkdir()
        for name in ("git", "python3", "tree-sitter"):
            (tools/name).symlink_to(Path(shutil.which(name)).resolve())
        env = {k:v for k,v in os.environ.items() if not k.startswith(("GIT_", "QATLAS_", "PYTHON"))}
        env.update(PATH=str(tools), PYTHONDONTWRITEBYTECODE="1", LC_ALL="C", TZ="UTC")
        require(shutil.which("cc", path=env["PATH"]) is None, "Analyst PATH unexpectedly has a compiler")
        app, cache, store = (work/n for n in ("application","shared-parse-cache.sqlite","evidence.sqlite"))
        raw = work/"retained-inputs"
        old_outputs = {}
        installs = []
        reports = []
        prior_observations = None
        for number, (bundle, manifest) in enumerate(zip((previous,first),(old,new))):
            install = work / manifest["revision"]
            for archive, target in [("source.zip",install),("parser.zip",install/"parser"),("demo.zip",install/"example")]:
                # The ZIP supplies Unix executable mode on the real analyst entry point.
                subprocess.run(["unzip","-q",bundle/archive,"-d",target], check=True)
            nfiles = verify_sources(bundle / "source.zip", repo, manifest["revision"])
            require(nfiles == manifest["source_entries"], "Source count differs from manifest")
            installs.append(install)
            source = install / "q-system-atlas"
            local = dict(env, QATLAS_PARSER_DIR=str(install/"parser"))
            version = invoke(install,local,"--version").stdout.decode().strip()
            require(version == "Q System Atlas " + manifest["analyzer"]["atlas_version"], "CLI version differs from archive manifest")
            fresh = work / f"rebuilt-demo-{number}"
            keep = ["--keep-repo",app] if number == 0 else []
            invoke(install,local,"system-demo","--out",fresh,*keep)
            verify_demo(fresh, install/"example", source, manifest)
            sample = json.loads((fresh/"data/review.json").read_bytes())
            require(sample["analyzer"] == manifest["analyzer"], "Packaged analyzer provenance differs")
            if number == 0:
                shutil.copytree(source/"examples/system/evidence",raw)
                for side,name in (("base","base-trace.json"),("head","trace.json")):
                    shutil.copyfile(source/"examples/replay"/name,raw/side/"trace.json")
                old_outputs = files_at(fresh)
                input_hashes = files_at(raw)
            base, head = sample["base"], sample["head"]
            args = ["review","--repo",app,"--base",base,"--head",head,"--format","json"]
            for side in ("base","head"):
                for flag,file in (("report","test-results.json"),("coverage","coverage.json"),("state","state.json"),("trace","trace.json")):
                    args.extend(["--"+side+"-"+flag,raw/side/file])
            uncached = invoke(install,local,*args).stdout
            for _ in range(2):
                require(invoke(install,local,*args,"--cache",cache).stdout == uncached, "Shared-cache and fresh review differ")
            review = json.loads(uncached)
            require(review["analyzer"] == manifest["analyzer"], "Review unexpectedly used another analyzer")
            for side in ("base","head"):
                test, = review["evidence"][side]["tests"]
                require(test["status"]=="pass" and test["locations"][".desk.reprice"]==["src/pricing.q"],"Lost the recorded test hit")
                for role,file in (("resq_report","test-results.json"),("resq_coverage","coverage.json"),("state","state.json"),("trace","trace.json")):
                    require(review["artifacts"][side][role]["sha256"] == input_hashes[side+"/"+file], "Raw evidence receipt changed")
            with sqlite3.connect(cache) as db:
                keys = sorted(row[0] for row in db.execute("SELECT DISTINCT rules FROM qatlas_parse"))
            require(manifest["analyzer"]["rules_sha256"] in keys, "Expected rules namespace missing from cache")
            entry = dict(revision=manifest["revision"], analyzer=review["analyzer"], version=version, cache_rules=keys,
                         review_sha256=sha256(uncached).hexdigest(), verified_git_entries=nfiles, demo_file_count=len(files_at(fresh)),
                         standalone_demo_license=manifest.get("demo_license"))
            reports.append(entry)
            if (source/"atlas/store_observed.py").exists():
                fixed = ["--project","desk","--store",store]
                invoke(install,local,"index",*fixed,"--repo",app,"--ref",head)
                rules = entry["analyzer"]["rules_sha256"]
                cmd = ["attach",*fixed,"--rules",rules,"--repo",app,"--ref",head,"--report",raw/"head/test-results.json","--coverage",raw/"head/coverage.json"]
                first_attach = json.loads(invoke(install,local,*cmd).stdout)
                require(first_attach["created"], "Missing new per-rules attachment")
                second = json.loads(invoke(install,local,*cmd).stdout)
                require(not second["created"] and second["attachment_id"] == first_attach["attachment_id"], "Re-attaching changed evidence identity")
                query = ["evidence",".desk.reprice",*fixed,"--revision",head,"--format","json"]
                document = json.loads(invoke(install,local,*query,"--rules",entry["analyzer"]["rules_sha256"]).stdout)
                entry.update(attachment_id=first_attach["attachment_id"], receipts=first_attach["receipts"],
                             observations=document["observations"]["total"])
                require(document["rules"]==rules and document["revision"]==head, "Evidence query returned the wrong snapshot")
                require(entry["observations"]>0, "Attached hits absent from offline lookup")
                if prior_observations is not None:
                    prior_rules=old["analyzer"]["rules_sha256"]
                    error=invoke(install,local,*query,check=False)
                    require(error.returncode and all(r.encode() in error.stderr for r in (rules,prior_rules)),
                            "Ambiguous evidence lookup did not name both rule keys")
                    wrong=invoke(install,local,*query,"--rules","0"*64,check=False)
                    require(wrong.returncode and b"No indexed snapshot" in wrong.stderr, "Unknown rules were accepted")
                    wrong=invoke(install,local,*cmd[:cmd.index("--rules")],"--rules",prior_rules,*cmd[cmd.index("--rules")+2:],check=False)
                    require(wrong.returncode and b"installed analysis rules differ" in wrong.stderr,
                            "A new analyzer was allowed to attach to the old rules")
                    # Keep a byte-distinct new observation exclusively under the new rules.
                    state=raw/"head/state.json"
                    newer_attach=json.loads(invoke(install,local,"attach",*fixed,"--rules",rules,"--repo",app,
                                                   "--ref",head,"--state",state).stdout)
                    after=json.loads(invoke(install,local,*query,"--rules",rules).stdout)
                    expected={first_attach["attachment_id"],newer_attach["attachment_id"]}
                    got={a["attachment_id"] for a in after["observations"]["attachments"]}
                    require(got==expected and newer_attach["receipts"]["state"]["sha256"]==file_hash(state),
                            "The new rules snapshot did not preserve independent raw receipts")
                    entry.update(new_only_state_attachment=newer_attach["attachment_id"],new_only_state_receipts=newer_attach["receipts"],
                                 ambiguous_rules_rejected=True, unknown_rules_rejected=True, wrong_writer_rules_rejected=True,
                                 observations_after_state=after["observations"]["total"])
                    older = json.loads(invoke(install,local,*query,"--rules",prior_rules).stdout)
                    require(older["observations"] == prior_observations, "New release changed previously attached evidence")
                    entry["prior_observations_preserved"] = True
                prior_observations = document["observations"]
        require(files_at(raw)==input_hashes and files_at(work/"rebuilt-demo-0")==old_outputs, "Upgrade modified preserved inputs or report")
        require(set(reports[0]["cache_rules"]) <= set(reports[1]["cache_rules"]), "Prior cache namespace disappeared")
        # An older installation must still be usable after a reader switches to the new one.
        restored = invoke(installs[0],dict(env,QATLAS_PARSER_DIR=str(installs[0]/"parser")),*args,"--cache",cache).stdout
        require(sha256(restored).hexdigest()==reports[0]["review_sha256"], "Rollback changed the original review")
        old_parser = json.loads((installs[0]/"parser/manifest.json").read_bytes())
        new_parser = json.loads((installs[1]/"parser/manifest.json").read_bytes())
        different = old_parser["grammar_sources"] != new_parser["grammar_sources"]
        mixed = invoke(installs[1],dict(env,QATLAS_PARSER_DIR=str(installs[0]/"parser")),*args,"--cache",cache,check=False)
        if different:
            require(mixed.returncode and b"grammar_sources" in mixed.stderr, "A stale grammar passed verification on a warm cache")
        else:
            require(mixed.returncode==0 and sha256(mixed.stdout).hexdigest()==reports[1]["review_sha256"], "Matching grammar produced differing results")
        return dict(kind="atlas-distribution-qualification", schema_version=1, build_files=files_at(first), base=base,
                    head=head, input_sha256=input_hashes, releases=reports, network_interfaces=["lo"], analyst_tools=sorted(p.name for p in tools.iterdir()),
                    compiler_on_path=False, old_parser_against_new="rejected changed grammar" if different else "accepted matching grammar",
                    rollback_review_byte_identical=True, prior_report_and_inputs_preserved=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--previous", type=Path, required=True)
    parser.add_argument("--first", type=Path, required=True)
    parser.add_argument("--rebuilt", type=Path, required=True)
    parser.add_argument("--atlas-repo", type=Path, default=Path(__file__).resolve().parents[2], help="Local Git objects for both releases")
    args = parser.parse_args()
    print(json.dumps(verify_rollout(*(p.resolve() for p in (args.previous, args.first, args.rebuilt, args.atlas_repo))), indent=2, sort_keys=True))
