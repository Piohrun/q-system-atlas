"""Read two coordinator-curated case directories and their matching offline Atlas bundles."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

PRIVATE_NAMES = {"facilitator", "rubric", "rubrics", "grade", "grades", "grading", "answer", "answers", "answer-key",
                 "answer_key", "marks", "plan", "returned", ".git"}


def text_map(value, keys, what):
    if (not isinstance(value, dict) or set(value) != set(keys)
            or not all(isinstance(v, str) and v.strip() for v in value.values())):
        raise ValueError(f"{what} needs nonblank text for each of {', '.join(keys)}.")
    return value


def read_directory(path, out, *, baseline):
    if path.is_symlink() or not path.is_dir():
        raise ValueError(f"Expected a regular materials directory: {path}")
    if path.resolve() == out or path.resolve() in out.parents:
        raise ValueError("Generate the study outside the supplied material directories.")
    result = {}
    for item in sorted(path.rglob("*")):
        rel = item.relative_to(path).as_posix()
        parts = PurePosixPath(rel).parts
        if item.is_symlink() or any(part == ".git" or Path(part).stem.casefold() in PRIVATE_NAMES for part in parts):
            raise ValueError(f"Private coordinator file, Git metadata, or symlink in reviewer materials: {rel}")
        if baseline and (parts[0].casefold() in {"atlas", "start.md"} or parts[0].casefold().startswith("response-")):
            raise ValueError(f"Reviewer control or Atlas file in source materials: {rel}")
        if item.is_dir():
            continue
        if not item.is_file():
            raise ValueError(f"Expected regular reviewer file: {rel}")
        data = item.read_bytes()
        if baseline and item.suffix.casefold() in {".html", ".htm"} and b"q system atlas" in data.lower():
            raise ValueError(f"An Atlas report appears in the source-only condition: {rel}")
        if baseline and item.suffix.casefold() == ".json":
            try:
                doc = json.loads(data)
            except (ValueError, UnicodeError):
                doc = None
            if isinstance(doc, dict) and isinstance(doc.get("analyzer"), dict) and "atlas_version" in doc["analyzer"]:
                raise ValueError(f"An Atlas analysis appears in the source-only condition: {rel}")
        result[rel] = data
    return result


def as_json(data, name):
    if name not in data:
        raise ValueError(f"Missing reviewer artifact {name}.")
    try:
        result = json.loads(data[name])
    except (ValueError, UnicodeError) as exc:
        raise ValueError(f"Invalid JSON in reviewer artifact {name}.") from exc
    if not isinstance(result, dict):
        raise ValueError(f"Expected JSON object in {name}.")
    return result


def check_states(raw, review):
    for side in ("base", "head"):
        expected = {}
        observations = review.get("observations", [])
        if not isinstance(observations, list):
            raise ValueError("The Atlas report contains an invalid observations array.")
        for observation in observations:
            if not isinstance(observation, dict) or not all(isinstance(observation.get(k), str) for k in ("path", "name", "scenario")):
                raise ValueError("The Atlas report contains an invalid observation.")
            if observation.get(side) is not None:
                expected[observation["path"], observation["name"], observation["scenario"]] = observation[side]
        filename = f"evidence/{side}-state.json"
        if filename not in raw and not expected:
            continue
        capture = as_json(raw, filename)
        rows = capture.get("observations")
        if capture.get("schema_version") != 1 or not isinstance(rows, list):
            raise ValueError(f"Invalid state capture {filename}.")
        found = {}
        for row in rows:
            if not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in ("path", "function", "scenario", "source_sha256")):
                raise ValueError(f"Invalid observation in {filename}.")
            key = row["path"], row["function"], row["scenario"]
            if key in found:
                raise ValueError(f"Repeated observation in {filename}.")
            found[key] = row.get("values")
            source = raw.get(f"{side}/" + row["path"])
            if source is not None and hashlib.sha256(source).hexdigest() != row["source_sha256"]:
                raise ValueError(f"Raw source differs from its {side} state digest for {row['path']}.")
        # JSON serialization distinguishes booleans from numeric values in comparisons.
        def canonical(rows):
            return json.dumps(sorted(rows.items()), sort_keys=True, separators=(",", ":"), allow_nan=False)
        if canonical(expected) != canonical(found):
            raise ValueError(f"The raw {side} states differ from the Atlas review.")


def load_local(path, out, default_questions):
    manifest = json.loads(path.read_bytes())
    if (not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != 1 or set(manifest) - {"schema_version", "questions", "cases"}):
        raise ValueError("The pilot materials manifest requires schema_version 1.")
    cases = manifest.get("cases")
    if not isinstance(cases, list) or len(cases) != 2:
        raise ValueError("A counterbalanced pilot requires two independent cases.")
    questions = text_map(manifest.get("questions", default_questions), default_questions, "Questions")
    assets, rubrics, revision_pairs = {}, {}, set()
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"name", "raw_dir", "atlas_dir", "rubric"}:
            raise ValueError("Each case requires name, raw_dir, atlas_dir and rubric.")
        name = case["name"]
        if not isinstance(name, str) or not re.fullmatch(r"[\w -]{1,60}", name) or name in assets:
            raise ValueError("Use distinct short case names containing letters, digits, spaces, underscores or hyphens.")
        rubrics[name] = text_map(case["rubric"], default_questions, f"{name} rubric")
        dirs = []
        for key in ("raw_dir", "atlas_dir"):
            if not isinstance(case[key], str) or not case[key].strip():
                raise ValueError(f"Provide a directory for {key}.")
            dirs.append(path.parent / case[key])
        raw_dir, atlas_dir = dirs
        raw_path, atlas_path = (d.resolve() for d in dirs)
        if raw_path == atlas_path or raw_path in atlas_path.parents or atlas_path in raw_path.parents:
            raise ValueError("The baseline materials and the generated Atlas bundle require separate directories.")
        if any(d in path.resolve().parents for d in (raw_path, atlas_path)):
            raise ValueError("Keep the facilitator's materials manifest outside both participant directories.")
        raw = read_directory(raw_dir, out, baseline=True)
        atlas = read_directory(atlas_dir, out, baseline=False)
        refs = as_json(raw, "revisions.json")
        review = as_json(atlas, "data/review.json")
        system = as_json(atlas, "data/system.json")
        if not raw.get("MATERIALS.md", b"").strip() or not {"index.html", "review.html"} <= atlas.keys():
            raise ValueError("Provide raw MATERIALS.md instructions and the complete generated Atlas bundle.")
        for side in ("base", "head"):
            rev = refs.get(side)
            if not isinstance(rev, str) or not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", rev) or review.get(side) != rev:
                raise ValueError(f"{name}: {side} revision differs between revisions.json and the Atlas review.")
        if refs["base"] == refs["head"] or system.get("revision") != refs["head"]:
            raise ValueError("Expected a change between distinct revisions and an explorer for the head revision.")
        related = system.get("related", [])
        if (not isinstance(related, list) or
                any(not isinstance(link, dict) or not isinstance(link.get("href"), str) or link["href"] not in atlas
                    for link in related)):
            raise ValueError("A related artifact in the Atlas explorer is missing from the supplied bundle.")
        check_states(raw, review)
        pair = (refs["base"], refs["head"])
        if pair in revision_pairs:
            raise ValueError("Choose two distinct changes for the two cases.")
        revision_pairs.add(pair)
        assets[name] = (raw, {"atlas/" + key: value for key, value in atlas.items()})
    for raw, atlas in assets.values():
        for filename, data in {**raw, **atlas}.items():
            if any(all(text.encode() in data for text in rubric.values()) for rubric in rubrics.values()):
                raise ValueError(f"Reviewer artifact {filename} contains the complete facilitator rubric.")
    return assets, rubrics, questions
