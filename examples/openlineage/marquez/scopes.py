"""Check two synthetic source scopes through the same fresh Marquez API and the database's public lookups."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import socket
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import build_opener, ProxyHandler, Request

from readback import API, write


def check(file, output, encoding):
    if [n for _, n in socket.if_nameindex()] != ["lo"]:
        raise ValueError("Use the private loopback-only network")
    recorded = {}
    http = build_opener(ProxyHandler({}))

    def fetch(key, path, raw=None):
        try:
            response = http.open(
                Request(
                    API + path,
                    data=raw,
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                ),
                timeout=8,
            )
        except HTTPError as exc:
            response = exc
        with response:
            data = response.read(2_000_001)
            if len(data) > 2_000_000:
                raise ValueError("Unexpected response size")
            body = json.loads(data) if data else {}
            recorded[key] = dict(status=response.status, path=path, body=body)
            return response.status, body

    events = file.read_bytes().splitlines()
    if len(events) != 2 or fetch("empty", "/jobs")[1]["totalCount"] != 0:
        raise ValueError("Expected two synthetic events and an empty Marquez database")
    parsed = [json.loads(row) for row in events]
    docs = [json.loads(e["job"]["facets"]["documentation"]["description"]) for e in parsed]
    if {doc["path"] for doc in docs} != {"src/flows.q", "src_2Fflows.q"} or any("run" in e for e in parsed):
        raise ValueError("Use only the registered design-time scope identity fixture")
    codes = [fetch(f"post-{i}", "/lineage", row)[0] for i, row in enumerate(events)]
    ns_status, listed = fetch("namespaces", "/namespaces")
    _, jobs = fetch("jobs", "/jobs")
    observations = []
    for i, e in enumerate(parsed):
        ns = e["job"]["namespace"]
        path = "/namespaces/" + quote(ns, safe="")
        job_status, scope_jobs = fetch(f"jobs-{i}", path + "/jobs")
        dataset_status, ds = fetch(f"datasets-{i}", path + "/datasets")
        version_status, vs = fetch(f"versions-{i}", path + "/datasets/.risk.output/versions")
        graph_status, graph = fetch(
            f"graph-{i}", "/lineage?" + urlencode(dict(nodeId="dataset:" + ns + ":.risk.output", depth=3))
        )
        if encoding == "base64url":
            descriptions = [j.get("description") for j in scope_jobs.get("jobs", [])]
            if descriptions != [e["job"]["facets"]["documentation"]["description"]]:
                raise ValueError("The scoped job listing lost its exact source citation")
        expected = e["outputs"][0]["facets"]["columnLineage"]
        matches = [v for v in vs.get("versions", []) if v.get("facets", {}).get("columnLineage") == expected]
        observations.append(
            dict(
                path=docs[i]["path"],
                submitted_namespace=ns,
                jobs_status=job_status,
                jobs=scope_jobs.get("totalCount"),
                datasets_status=dataset_status,
                datasets=ds.get("totalCount"),
                versions_status=version_status,
                exact_facet_readbacks=len(matches),
                requested_input=expected["fields"]["gross"]["inputFields"][0]["field"],
                dataset_graph_status=graph_status,
                dataset_graph_nodes=len(graph.get("graph", [])),
            )
        )
    answer = dict(
        encoding=encoding,
        submitted_sha256=[sha256(row).hexdigest() for row in events],
        submit_statuses=codes,
        namespace_list_status=ns_status,
        listed_scopes=sorted(n["name"] for n in listed.get("namespaces", []) if n["name"] != "default"),
        stored_job_scopes=sorted({j["namespace"] for j in jobs["jobs"]}),
        observations=observations,
    )
    write(output / "http.json", recorded)
    write(output / "readback.json", answer)
    (output / "submitted.jsonl").write_bytes(file.read_bytes())
    fixed = (
        codes == [201, 201]
        and ns_status == 200
        and len(answer["stored_job_scopes"]) == 2
        and all(
            o["jobs"] == 1 and o["datasets"] == 2 and o["exact_facet_readbacks"] == 1 for o in observations
        )
    )
    if fixed != (encoding == "base64url"):
        raise ValueError("Unexpected namespace isolation result. Inspect captured API responses.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--events", type=Path, required=True)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--encoding", choices=("percent", "base64url"), required=True)
    args = cli.parse_args()
    check(args.events, args.out, args.encoding)
