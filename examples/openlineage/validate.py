"""Validate Atlas JSONL using three pinned, pre-staged OpenLineage schemas."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError
from referencing import Registry, Resource

# Official OpenLineage/OpenLineage commit eeb493c36e7e65cf33843a80df1029c5f2fd5c1e.
PINNED = {
    "JobEvent": ("spec/OpenLineage.json", "69f68bee00b9beac88a87059c0102410e7bb05f3f43c46d02a0409831eceb0d2"),
    "documentation": ("spec/facets/DocumentationJobFacet.json", "b5823685c20c712d9ee1e3b310ad6ca426be7b46db60acd9f23248811af3c8d4"),
    "columnLineage": ("spec/facets/ColumnLineageDatasetFacet.json", "04d96b4985ca32470c7f9d73163da76678fb160bc8d80cbbc5abf312e9537466"),
}


def validators(checkout):
    resources, refs = [], {}
    for name, (file, digest) in PINNED.items():
        payload = (checkout / file).read_bytes()
        if sha256(payload).hexdigest() != digest:
            raise ValueError(f"schema content differs from pinned OpenLineage revision: {file}")
        doc = json.loads(payload)
        resources.append((doc["$id"], Resource.from_contents(doc)))
        refs[name] = doc["$id"] + "#/$defs/" + ("JobEvent" if name == "JobEvent" else Path(file).stem)
    # This registry's default retrieval function refuses unknown URIs, including HTTP.
    registry = Registry().with_resources(resources)
    return {key: (url, Draft202012Validator({"$ref": url}, registry=registry,
                                              format_checker=Draft202012Validator.FORMAT_CHECKER))
            for key, url in refs.items()}


def validate_file(checkout, jsonl, require_fields=False):
    checks = validators(checkout)
    counts = Counter(events=0, documentation=0, columnLineage=0, output_fields=0)

    def check(value, name):
        uri, validator = checks[name]
        uri_key = "schemaURL" if name == "JobEvent" else "_schemaURL"
        if value.get(uri_key) != uri:
            raise ValueError(f"unexpected {name} schema reference")
        validator.validate(value)

    with jsonl.open(encoding="utf-8") as rows:
        for number, row in enumerate(rows, 1):
            try:
                event = json.loads(row)
                check(event, "JobEvent")
                if "run" in event or "eventType" in event:
                    raise ValueError("run metadata in a design-time export")
                facets = event["job"].get("facets", {})
                if set(facets) != {"documentation"}:
                    raise ValueError("unexpected or missing job facets")
                check(facets["documentation"], "documentation")
                for dataset in event.get("inputs", []) + event.get("outputs", []):
                    for name, facet in dataset.get("facets", {}).items():
                        if name != "columnLineage":
                            raise ValueError(f"unexpected dataset facet {name}")
                        check(facet, name)
                        counts[name] += 1
                        counts["output_fields"] += len(facet["fields"])
                counts["documentation"] += 1
                counts["events"] += 1
            except (ValueError, TypeError, AttributeError, KeyError, ValidationError) as exc:
                raise ValueError(f"invalid event on line {number}: {exc}") from exc
    if require_fields and not counts["output_fields"]:
        raise ValueError("expected at least one named output field")
    return dict(counts)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("openlineage_checkout", type=Path)
    cli.add_argument("jsonl", type=Path)
    cli.add_argument("--require-fields", action="store_true")
    args = cli.parse_args()
    try:
        print(json.dumps(validate_file(args.openlineage_checkout, args.jsonl, args.require_fields), sort_keys=True))
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(1)
