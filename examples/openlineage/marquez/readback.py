"""Exercise the local Marquez HTTP API inside a fresh loopback-only container network."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import build_opener, ProxyHandler, Request

HERE = Path(__file__).resolve().parent
API = "http://127.0.0.1:5000/api/v1"
SCHEMA = "https://openlineage.io/spec/facets/1-2-0/SchemaDatasetFacet.json#/$defs/SchemaDatasetFacet"


def write(path, value):
    path.write_text(json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def check(events_file, directory, *, schema_control):
    if [n for _, n in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Run inside the disposable server network with loopback only")
    records = {}
    opener = build_opener(ProxyHandler({}))

    def request(key, path, payload=None):
        req = Request(
            API + path,
            data=payload,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
        )
        try:
            response = opener.open(req, timeout=12)
        except HTTPError as e:
            response = e
        with response:
            raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("Unexpectedly large response from synthetic fixture")
            body = json.loads(raw) if raw else None
            records[key] = dict(path=path, status=response.status, body=body)
            if payload is not None:
                records[key]["submitted_sha256"] = sha256(payload).hexdigest()
            return response.status, body

    sources = events_file.read_bytes().splitlines()
    events = [json.loads(s) for s in sources]
    if len(events) != 3 or any("run" in e or "eventType" in e for e in events):
        raise ValueError("Use the three synthetic Atlas design-time JobEvents")
    ns = events[0]["job"]["namespace"]
    if not ns.startswith("https://atlas.example.invalid/market/git/") or not ns.endswith("/file/flows.q"):
        raise ValueError("Unexpected synthetic namespace")
    baseline = request("empty-jobs", "/jobs")
    if baseline[0] != 200 or baseline[1]["totalCount"] != 0:
        raise ValueError("A fresh disposable Marquez database is required")
    if schema_control:
        events = events[:1]
        obs = json.loads((HERE / "observed-schema.json").read_bytes())
        if (
            obs["input_sha256"] != sha256((HERE.parent / "flows.q").read_bytes()).hexdigest()
            or obs["probe_sha256"] != sha256((HERE / "schema.q").read_bytes()).hexdigest()
        ):
            raise ValueError("Control schema does not match the measured q sources")
        for d in events[0]["inputs"] + events[0]["outputs"]:
            fields = [
                {"name": f["field"], "type": {"j": "q long", "s": "q symbol", "b": "q boolean"}[f["qtype"]]}
                for f in obs["tables"][d["name"]]
            ]
            d.setdefault("facets", {})["schema"] = {
                "_producer": "urn:atlas-marquez-experiment:native-q-meta",
                "_schemaURL": SCHEMA,
                "fields": fields,
            }
        sources = [json.dumps(events[0], sort_keys=True, separators=(",", ":")).encode()]
    (directory / "submitted.jsonl").write_bytes(b"\n".join(sources) + b"\n")
    outcomes = []
    for i, source in enumerate(sources):
        status, _ = request(f"submit-{i}", "/lineage", source)
        outcomes.append(status)
    ns_path = "/namespaces/" + quote(ns, safe="")
    _, jobs = request("jobs", ns_path + "/jobs")
    _, datasets = request("datasets", ns_path + "/datasets")
    _, graph = request(
        "dataset-graph", "/lineage?" + urlencode(dict(nodeId="dataset:" + ns + ":.risk.exposures", depth=3))
    )
    _, raw_events = request("raw-event-list", "/events/lineage")
    source_jobs = {}
    outputs = {}
    for e in events:
        name = e["job"]["name"]
        status, job = request("job-" + name, ns_path + "/jobs/" + quote(name, safe=""))
        source_jobs[name] = dict(
            status=status,
            input_names=sorted(d["name"] for d in job["inputs"]),
            output_names=sorted(d["name"] for d in job["outputs"]),
            matched_citations=job.get("facets", {}).get("documentation")
            == e["job"]["facets"]["documentation"],
            latest_run=job["latestRun"],
        )
        for o in e["outputs"]:
            label = o["name"]
            path = ns_path + "/datasets/" + quote(label, safe="")
            status, current = request("dataset-" + label, path)
            vstatus, versions = request("versions-" + label, path + "/versions")
            expected = o["facets"]["columnLineage"]
            matches = [
                v for v in versions["versions"] if v.get("facets", {}).get("columnLineage") == expected
            ]
            if len(matches) == 1:
                s, one = request("one-version-" + label, path + "/versions/" + matches[0]["version"])
            else:
                s, one = None, {}
            outputs[label] = dict(
                current_status=status,
                current_facet_matches=current.get("facets", {}).get("columnLineage") == expected,
                current_fields=[f["name"] for f in current["fields"]],
                version_list_status=vstatus,
                matching_listed_facets=len(matches),
                named_field_mappings=len(expected["fields"]),
                version_detail_status=s,
                version_detail_facet_matches=one.get("facets", {}).get("columnLineage") == expected,
            )
    field_paths = {}
    for label, node in (
        ("dataset", "dataset:" + ns + ":.risk.exposures"),
        ("field", "datasetField:" + ns + ":.risk.exposures:gross"),
    ):
        status, result = request(
            "column-graph-" + label, "/column-lineage?" + urlencode(dict(nodeId=node, depth=3))
        )
        nodes = result.get("graph", [])
        field_paths[label] = dict(
            status=status,
            nodes=len(nodes),
            in_edges=sum(len(n["inEdges"]) for n in nodes),
            message=result.get("message"),
        )
    write(directory / "http.json", records)
    summary = dict(
        mode="native schema control" if schema_control else "ordinary Atlas JobEvents",
        submit_statuses=outcomes,
        submitted_sha256=[sha256(s).hexdigest() for s in sources],
        namespace=ns,
        jobs=jobs["totalCount"],
        datasets=datasets["totalCount"],
        job_readback=source_jobs,
        dataset_graph_nodes=sorted(n["id"] for n in graph["graph"]),
        output_datasets=outputs,
        column_graphs=field_paths,
        event_list=dict(total=raw_events["totalCount"], rows=len(raw_events["events"])),
    )
    write(directory / "readback.json", summary)
    if outcomes != [201] * len(events) or not all(d["matching_listed_facets"] == 1 for d in outputs.values()):
        raise ValueError("Unexpected ingestion or facet readback. Inspect http.json")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--schema-control", action="store_true")
    args = parser.parse_args()
    check(args.events, args.out, schema_control=args.schema_control)
