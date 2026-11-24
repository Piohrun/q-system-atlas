"""Run the private Marquez 0.51.1/PostgreSQL experiment from already staged container images."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
from atlas.demo import fixture_git
from readback import write

MARQUEZ = "0721c976cff17d8b14f7949d85d6dac9c7ea37cb9fe857caa19833730fcb1a50"
POSTGRES = "33aaef7032af664d3570377b9f73877a55caca56661da7297516287f238b6354"
JAR_HASH = "984daa308ab4a71686838b2d9b5b896124e119bbefcd45c4dc3bdf871465863b"
SQL = """SELECT json_build_object(
 'jobs',(SELECT count(*) FROM jobs), 'datasets',(SELECT count(*) FROM datasets),
 'fields',(SELECT count(*) FROM dataset_fields), 'column_lineage_rows',(SELECT count(*) FROM column_lineage),
 'runs',(SELECT count(*) FROM runs), 'job_events_with_field_facet',
 (SELECT count(*) FROM lineage_events WHERE _event_type='JOB_EVENT' AND event->'outputs'->0->'facets'->'columnLineage' IS NOT NULL),
 'dataset_facets_with_columns',(SELECT count(*) FROM dataset_facets WHERE name='columnLineage' AND facet ? 'columnLineage'))"""


def check_outcomes(mode, http, db):
    """Assert the observed behavior of the pinned release, including negative readbacks."""
    fields = ("jobs", "datasets", "fields", "runs", "column_lineage_rows", "dataset_facets_with_columns")
    expected_counts = {
        "ordinary": (3, 4, 0, 0, 0, 3),
        "schema": (1, 2, 7, 0, 0, 1),
        "percent": (2, 2, 0, 0, 0, 1),
        "base64url": (2, 4, 0, 0, 0, 2),
    }
    if tuple(db[f] for f in fields) != expected_counts[mode]:
        raise ValueError(f"Unexpected database readback for {mode}. Inspect postgres.json.")
    if mode in ("ordinary", "schema"):
        graph_status = 404 if mode == "ordinary" else 200
        if any(
            g["status"] != graph_status or g["nodes"] or g["in_edges"] for g in http["column_graphs"].values()
        ):
            raise ValueError(f"Unexpected column graph for {mode}. Inspect http.json.")
        if not all(j["matched_citations"] and j["latest_run"] is None for j in http["job_readback"].values()):
            raise ValueError(f"Expected source citations and absent runs for {mode}.")
    elif mode == "percent" and (
        http["submit_statuses"] != [400, 500]
        or http["namespace_list_status"] != 500
        or len(http["stored_job_scopes"]) != 1
    ):
        raise ValueError("The pinned negative control no longer matches the recorded namespace collision.")


def run(images, state, output):
    images, state, output = (p.resolve() for p in (images, state, output))
    if state.exists() or output.exists() or state in output.parents or output in state.parents:
        raise ValueError("Choose separate fresh output and private Podman storage directories")
    for label, expected in (("app-image", MARQUEZ), ("db-image", POSTGRES)):
        if sha256((images / label / "manifest.json").read_bytes()).hexdigest() != expected:
            raise ValueError(f"Staged {label} differs from the pinned linux/amd64 manifest")
    output.mkdir(parents=True)
    state.mkdir(parents=True)
    podman = [
        "podman",
        "--root",
        str(state / "storage"),
        "--runroot",
        str(state / "run"),
        "--tmpdir",
        str(state / "tmp"),
        "--storage-driver",
        "vfs",
        "--cgroup-manager",
        "cgroupfs",
    ]

    def pod(*args, timeout=40, check=True):
        return subprocess.run(
            podman + list(args), capture_output=True, text=True, timeout=timeout, check=check
        )

    pg = pod("pull", "--quiet", "dir:" + str(images / "db-image"), timeout=120).stdout.strip()
    app = pod("pull", "--quiet", "dir:" + str(images / "app-image"), timeout=120).stdout.strip()
    repo = state / "fixture"
    git = fixture_git(repo)
    shutil.copyfile(HERE.parent / "flows.q", repo / "flows.q")
    git("add", ".")
    git("commit", "-qm", "Synthetic design-time job metadata")
    events = output / "events.jsonl"
    subprocess.run(
        [
            ROOT / "qatlas",
            "openlineage",
            "--repo",
            repo,
            "--ref",
            "HEAD",
            "--path",
            "flows.q",
            "--namespace",
            "https://atlas.example.invalid/market",
            "--event-time",
            "2000-01-01T00:00:00Z",
            "--output",
            events,
            "--report",
            output / "coverage.json",
        ],
        check=True,
    )
    receipt = dict(
        marquez_release="0.51.1",
        marquez_source="27a4a1357d9078bc4e6738524dfe5ba9d77aa2df",
        marquez_manifest=MARQUEZ,
        postgres_manifest=POSTGRES,
        fixture_commit=git("rev-parse", "HEAD"),
        events_sha256=sha256(events.read_bytes()).hexdigest(),
        trials={},
    )
    scopes = state / "scope-fixture"
    scope_git = fixture_git(scopes)
    for name, field in (("src/flows.q", "price"), ("src_2Fflows.q", "size")):
        path = scopes / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f".risk.output:select gross:{field} from .feed.trade\n")
    scope_git("add", ".")
    scope_git("commit", "-qm", "Synthetic file-scope identity test")
    receipt["scope_fixture_commit"] = scope_git("rev-parse", "HEAD")
    for encoding in ("percent", "base64url"):
        subprocess.run(
            [
                ROOT / "qatlas",
                "openlineage",
                "--repo",
                scopes,
                "--ref",
                "HEAD",
                "--namespace",
                "urn:example:q-atlas:risk",
                "--event-time",
                "2000-01-01T00:00:00Z",
                "--scope-encoding",
                encoding,
                "--output",
                output / f"events-{encoding}.jsonl",
                "--report",
                output / f"coverage-{encoding}.json",
            ],
            check=True,
        )
    signatures = {}
    for mode in ("ordinary", "schema", "percent", "base64url"):
        for repeat in (1, 2):
            label = f"{mode}-{repeat}"
            directory = output / label
            directory.mkdir()
            db_name, app_name = "pg-" + label, "app-" + label
            created = []
            try:
                pod(
                    "run",
                    "--detach",
                    "--pull=never",
                    "--network=none",
                    "--name",
                    db_name,
                    "--env",
                    "POSTGRES_USER=marquez",
                    "--env",
                    "POSTGRES_PASSWORD=marquez",
                    "--env",
                    "POSTGRES_DB=marquez",
                    "--tmpfs",
                    "/var/lib/postgresql/data:rw",
                    pg,
                )
                created.append(db_name)
                for attempt in range(120):
                    res = pod(
                        "exec",
                        db_name,
                        "pg_isready",
                        "-h",
                        "127.0.0.1",
                        "-U",
                        "marquez",
                        "-d",
                        "marquez",
                        check=False,
                    )
                    if res.returncode == 0:
                        break
                    time.sleep(0.25)
                else:
                    raise ValueError("Private database failed to initialize")
                pod(
                    "run",
                    "--detach",
                    "--pull=never",
                    "--network=container:" + db_name,
                    "--name",
                    app_name,
                    "--env",
                    "POSTGRES_HOST=127.0.0.1",
                    "--env",
                    "SEARCH_ENABLED=false",
                    "--env",
                    "STATS_ENABLED=false",
                    "--env",
                    "JAVA_OPTS=-Xms96m -Xmx384m -XX:ActiveProcessorCount=2",
                    app,
                )
                created.append(app_name)
                pid = pod("inspect", db_name, "--format", "{{.State.Pid}}").stdout.strip()
                prefix = ("unshare", "nsenter", "-t", pid, "-n", "--", sys.executable)
                for attempt in range(120):
                    res = pod(
                        *prefix,
                        "-c",
                        "from urllib.request import urlopen; urlopen('http://127.0.0.1:5001/healthcheck',timeout=2).read()",
                        check=False,
                    )
                    if res.returncode == 0:
                        break
                    time.sleep(0.25)
                else:
                    raise ValueError("Marquez failed its private HTTP health check")
                jar = pod(
                    "exec", app_name, "sha256sum", "/usr/src/app/marquez-api-0.51.1.jar"
                ).stdout.split()[0]
                if jar != JAR_HASH:
                    raise ValueError("Unexpected application JAR")
                receipt["marquez_jar_sha256"] = jar
                receipt["postgres_version"] = pod("exec", db_name, "postgres", "--version").stdout.strip()
                if mode in ("ordinary", "schema"):
                    args = ["--schema-control"] if mode == "schema" else []
                    pod(
                        *prefix,
                        str(HERE / "readback.py"),
                        "--events",
                        str(events),
                        "--out",
                        str(directory),
                        *args,
                    )
                else:
                    pod(
                        *prefix,
                        str(HERE / "scopes.py"),
                        "--events",
                        str(output / f"events-{mode}.jsonl"),
                        "--out",
                        str(directory),
                        "--encoding",
                        mode,
                    )
                db = json.loads(
                    pod(
                        "exec",
                        db_name,
                        "psql",
                        "-X",
                        "-q",
                        "-tA",
                        "-U",
                        "marquez",
                        "-d",
                        "marquez",
                        "-c",
                        SQL,
                    ).stdout
                )
                write(directory / "postgres.json", db)
                trial = json.loads((directory / "readback.json").read_bytes())
                check_outcomes(mode, trial, db)
                signature = dict(http=trial, postgres=db)
                if signatures.setdefault(mode, signature) != signature:
                    raise ValueError(
                        f"Independent {mode} databases produced different normalized observations"
                    )
                receipt["trials"][label] = {
                    name: sha256((directory / name).read_bytes()).hexdigest()
                    for name in ("submitted.jsonl", "http.json", "readback.json", "postgres.json")
                }
            finally:
                if app_name in created:
                    logs = pod("logs", app_name, check=False)
                    (directory / "server.log").write_text(logs.stdout + logs.stderr, encoding="utf-8")
                for container in reversed(created):
                    pod("rm", "--force", "--time", "3", container)
    write(output / "observed.json", dict(receipt=receipt, observations=signatures))
    pod("image", "rm", app, pg, timeout=120)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    run(args.images, args.state, args.out)
