"""Import ordered native q call stacks and count per-snapshot self/inclusive appearances."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
import json
from pathlib import Path, PurePosixPath
import re

from .repository import AtlasError
from .stack_positions import locate as locate_positions

HEX = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = 32 * 1024 * 1024
MAX_SAMPLES = 50000
MAX_DEPTH = 256
MAX_FRAMES = 250000


def _text(value, name, empty=False):
    if not isinstance(value, str) or (not empty and not value.strip()) or (value and not value.isprintable()):
        raise AtlasError(f"Expected printable {name}.")
    return value


def _integer(value, name, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise AtlasError(f"Invalid integer {name}.")
    return value


def _digest(value):
    if not isinstance(value, str) or not HEX.fullmatch(value):
        raise AtlasError("Source and workload digests must be lowercase SHA-256.")
    return value


def _source_maps(raw, snapshot):
    result = {}
    for source in raw:
        if not isinstance(source, dict):
            raise AtlasError("Each stack source mapping must be an object.")
        file = _text(source.get("file"), "native source filename")
        path = _text(source.get("path"), "revision-relative source path")
        p = PurePosixPath(path)
        if file in result or p.is_absolute() or p.as_posix() != path or not p.parts or ".." in p.parts or "\\" in path:
            raise AtlasError("Source mappings require unique native filenames and canonical repository-relative paths.")
        digest = _digest(source.get("sha256"))
        result[file] = dict(file=file, path=path, sha256=digest, verified=snapshot.hashes.get(path) == digest)
    return result


def _frame(frame):
    if not isinstance(frame, dict):
        raise AtlasError("Each native frame requires name, file, line and col.")
    name = _text(frame.get("name"), "frame name", empty=True)
    file = _text(frame.get("file"), "frame file", empty=True)
    if "line" not in frame or "col" not in frame:
        raise AtlasError("Each native frame requires a line and zero-based col, or null for unavailable locations.")
    line = -1 if frame["line"] is None else _integer(frame["line"], "frame line", -1)
    col = -1 if frame["col"] is None else _integer(frame["col"], "zero-based frame column", -1)
    digest = _digest(frame["text_sha256"]) if "text_sha256" in frame else None
    if "text" in frame:
        if not isinstance(frame["text"], str):
            raise AtlasError("Expected the native frame text as a string.")
        actual = sha256(frame["text"].encode()).hexdigest()
        if digest is not None and actual != digest:
            raise AtlasError("Frame text and its supplied digest differ.")
        digest = actual
    return name, file, line, col, digest or ""


def _binding(key, sources, snapshot):
    name, file, line, col, digest = key
    result = dict(name=name, file=file, line=line, col=col, text_sha256=digest or None)
    # .Q.prf0 spells a root-namespace variable such as f as ..f.
    symbol = name[2:] if name.startswith("..") else name
    src = sources.get(file)
    definition = snapshot.definitions.get((src["path"], symbol)) if src and symbol else None
    if not src:
        status = "unmapped filename"
    elif not src["verified"]:
        status = "source digest unverified"
    elif not name:
        status = "unnamed frame"
    elif not definition:
        status = "no indexed named definition in mapped file"
    elif definition.get("lambda_location") != dict(line=line, column=col + 1):
        status = "lambda position differs or is unavailable"
    elif not digest or definition["digest"] != digest:
        status = "function text unverified"
    else:
        status = "matched literal q function"
        result.update(function=symbol, path=src["path"], definition_line=definition["line"],
                      source_excerpt=definition["source"][:650], source_truncated=len(definition["source"]) > 650)
    return dict(result, status=status)


def build_stack_report(doc, snapshot):
    """Summarize one fixed capture. Distinct frame identity retains file, location and text digest."""
    if (not isinstance(doc, dict) or doc.get("kind") != "atlas-q-stacks" or
            type(doc.get("schema_version")) is not int or doc["schema_version"] != 1):
        raise AtlasError("Expected atlas-q-stacks schema_version 1.")
    if doc.get("revision") != snapshot.revision:
        raise AtlasError("Native stack capture revision differs from the selected Git revision.")
    meta = {k: _text(doc.get(k), k) for k in ("run_id", "scenario", "producer", "runtime", "process", "label")}
    if "workload_sha256" in doc:
        meta["workload_sha256"] = _digest(doc["workload_sha256"])
    interval = _integer(doc.get("interval_ns"), "requested sampling interval", 1)
    requested = _integer(doc.get("requested"), "requested sample count", 1)
    if not isinstance(doc.get("sources"), list) or not isinstance(doc.get("samples"), list):
        raise AtlasError("The stack capture requires sources and samples arrays.")
    if requested > MAX_SAMPLES or len(doc["samples"]) > requested:
        raise AtlasError(f"At most {MAX_SAMPLES} sample attempts per capture.")
    sources = _source_maps(doc["sources"], snapshot)
    observed, failures, paths, inclusive, own = set(), [], Counter(), Counter(), Counter()
    positions = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    nframes = 0
    for sample in doc["samples"]:
        if not isinstance(sample, dict) or ("frames" in sample) == ("error" in sample):
            raise AtlasError("Each attempt requires a sequence number and either frames or an error.")
        seq = _integer(sample.get("seq"), "sample sequence", 1)
        if seq > requested or seq in observed:
            raise AtlasError("Sample sequence beyond requested range or repeated in the same capture.")
        observed.add(seq)
        if "error" in sample:
            failures.append(dict(seq=seq, reason=_text(sample["error"], "sample failure")))
            continue
        frames = sample["frames"]
        if not isinstance(frames, list) or len(frames) > MAX_DEPTH:
            raise AtlasError(f"Frames must be an array of at most {MAX_DEPTH} outermost-to-leaf frames.")
        nframes += len(frames)
        if nframes > MAX_FRAMES:
            raise AtlasError(f"Capture exceeds {MAX_FRAMES} total frames.")
        path = tuple(_frame(f) for f in frames)
        carets = [(key, _integer(f["pos"], "native execution position", -1) if f.get("pos") is not None else -1)
                  for key, f in zip(path, frames)]
        for key, caret in set(carets):
            positions[key][caret][0] += 1
        if carets:
            key, caret = carets[-1]
            positions[key][caret][1] += 1
        paths[path] += 1
        inclusive.update(set(path))
        if path:
            own[path[-1]] += 1
    frames, ids = [], {}
    for key in sorted(inclusive):
        ids[key] = len(frames)
        binding = _binding(key, sources, snapshot)
        frames.append(dict(binding, id=ids[key], inclusive=inclusive[key], self=own[key],
                           positions=locate_positions(binding, positions[key], snapshot)))
    sampled = sum(paths.values())
    return dict(schema_version=1, kind="atlas-stack-report", revision=snapshot.revision, **meta,
                interval_ns=interval, requested=requested, observed=sampled, empty=paths[()], failed=sorted(failures, key=lambda r: r["seq"]),
                missing=requested - len(observed), sources=[sources[k] for k in sorted(sources)], frames=frames,
                paths=[dict(frames=[ids[k] for k in path], count=count) for path, count in sorted(paths.items(), key=lambda p: (-p[1], p[0]))])


def as_profile_capture(report):
    """Feed matched inclusive frame appearances into the existing stack-samples comparison."""
    sources = {s["path"]: s["sha256"] for s in report["sources"] if s["verified"]}
    inclusive = Counter()
    for stack in report["paths"]:
        sites = set()
        for frame_id in stack["frames"]:
            frame = report["frames"][frame_id]
            if frame["status"] == "matched literal q function":
                sites.add((frame["path"], frame["definition_line"], frame["function"]))
        for site in sites:
            inclusive[site] += stack["count"]
    profiles = [dict(method="stack-samples", process=report["process"], source=path,
                     line=line, function=name, count=count, interval_ns=report["interval_ns"],
                     samples_taken=report["observed"]) for (path, line, name), count in sorted(inclusive.items())]
    return dict(kind="atlas-trace", schema_version=1, **{k: report[k] for k in
                ("revision", "run_id", "scenario", "runtime", "producer", "workload_sha256") if k in report},
                sources=[dict(id=path, path=path, scope="revision", sha256=digest) for path,digest in sorted(sources.items())],
                processes=[dict(id=report["process"], label=report["label"], complete=not report["missing"] and not report["failed"],
                                last_seq=0, dropped=0)], events=[], profiles=profiles)


def _label(frame):
    return f'{frame["name"] or "(unnamed)"} · {frame["file"]}:{frame["line"]}:{frame["col"]}'


def render_report(report, html, *, side="head"):
    from .render import safe_text
    from .source_browser import citation
    head = (f'{report["scenario"]} · {report["process"]} · {report["run_id"]} · {report["revision"][:12]}')
    coverage = (f'{report["observed"]} of {report["requested"]} snapshots · {report["empty"]} empty · '
                f'{len(report["failed"])} failed · {report["missing"]} missing · requested interval {report["interval_ns"]:,} ns')
    frames = sorted(report["frames"], key=lambda f: (-f["self"], -f["inclusive"], f["id"]))
    paths = report["paths"]
    if not html:
        lines = ["Native q stack samples", head, coverage, "Self / inclusive snapshots"]
        lines.extend(f'{f["self"]} / {f["inclusive"]}  {_label(f)} · {f["status"]}' for f in frames[:40])
        lines.append("Recorded execution carets · self / inclusive snapshots")
        for f in frames[:40]:
            if f.get("function"):
                for pos in f["positions"][:40]:
                    where = (f'{f["path"]}:{pos["line"]}:{pos["column"]}' if "line" in pos else pos["status"])
                    lines.append(f'{pos["self"]} / {pos["inclusive"]}  {f["function"]} · {where}')
                if len(f["positions"]) > 40:
                    lines.append("Additional carets in JSON and HTML.")
        lines.append("Sampled paths · outermost to leaf")
        lines.extend(f'{p["count"]} × ' + (" → ".join(_label(report["frames"][i]) for i in p["frames"]) or "(empty)") for p in paths[:40])
        if len(frames) > 40 or len(paths) > 40:
            lines.append("The JSON and HTML reports contain all frame and path groups.")
        for item in report["failed"]:
            lines.append(f'Attempt #{item["seq"]} · {item["reason"]}')
        return safe_text("\n".join(lines)) + "\n"
    def e(value):
        return escape(safe_text(value), quote=True)
    output = ['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">',
              '<title>Native q stack samples · Q System Atlas</title><style>'
              'body{background:#fffefa;color:#18352e;max-width:72rem;margin:2rem auto;padding:0 1rem;font:1rem/1.5 system-ui}'
              'h1,h2{font:500 2.4rem/1.2 Georgia,serif}h2{font-size:1.65rem;margin:1.65rem 0 .6rem}a{color:#116651}summary{cursor:pointer}'
              '.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:.45rem .65rem;border-bottom:1px solid #cad5ce;vertical-align:top}'
              'th{background:#eef3ef}code{overflow-wrap:anywhere}pre{white-space:pre-wrap;background:#f3f4ee;padding:.6rem}td:target,tr:target{background:#e7f1e8}'
              'progress{display:block;width:3.2rem;height:.4rem;accent-color:#438264}li{margin:.5rem 0}.paths{padding-left:1.4rem}</style><main>',
              f'<h1>Native q stack samples</h1><p>{e(head)}</p><p>{e(coverage)}</p>',
              '<h2>Frame counts</h2><p>Self counts the innermost captured frame. Inclusive counts a frame at most once per snapshot.</p>',
              '<div class="scroll"><table><thead><tr><th>Frame</th><th>Self</th><th>Inclusive</th><th>Source match</th></tr></thead><tbody>']
    for f in frames:
        note = e(f["status"])
        if f.get("path"):
            source = e(f["source_excerpt"]) + (" …" if f["source_truncated"] else "")
            location = citation(side, f["path"], f["definition_line"])
            note += f'<details><summary>{location}</summary><pre>{source}</pre></details>'
            entries = []
            for point in f["positions"]:
                text = e(point["status"])
                if "line" in point:
                    text = citation(side, f["path"], point["line"], f'{f["path"]}:{point["line"]}:{point["column"]}', column=point["column"])
                    text += f' <code>{e(point["before"])}<mark>{e(point["at"])}</mark>{e(point["after"])}</code>'
                entries.append(f'<li>{point["self"]} self / {point["inclusive"]} inclusive · {text}</li>')
            note += '<details><summary>Recorded execution carets</summary><ul>' + "".join(entries) + '</ul></details>'
        counts = "".join(f'<td>{f[k]}<progress aria-label="{k} snapshots" value="{f[k]}" max="{report["observed"]}"></progress></td>'
                         for k in ("self", "inclusive"))
        output.append(f'<tr id="f{f["id"]}"><td><code>{e(_label(f))}</code></td>{counts}<td>{note}</td></tr>')
    output.append('</tbody></table></div><h2>Sampled paths</h2><p>Frames run from the outermost caller to the leaf.</p><ul class="paths">')
    for path in paths:
        nodes = [f'<a href="#f{i}">{e(report["frames"][i]["name"] or "(unnamed)")}</a>' for i in path["frames"]]
        output.append(f'<li>{path["count"]} × ' + (" → ".join(nodes) or "(empty)") + '</li>')
    output.append('</ul>')
    if report["failed"]:
        output.append('<h2>Failed attempts</h2><ul>')
        output.extend(f'<li>#{f["seq"]} · {e(f["reason"])}</li>' for f in report["failed"])
        output.append('</ul>')
    return "".join(output) + "</main></html>\n"


def read_stack_input(path, *, with_receipt=False):
    with Path(path).open("rb") as stream:
        blob = stream.read(MAX_BYTES + 1)
    if len(blob) > MAX_BYTES:
        raise AtlasError("Native stack input exceeds 32 MiB.")
    doc = json.loads(blob)
    if with_receipt:
        from .evidence import artifact_receipt
        return doc, artifact_receipt(blob)
    return doc


def load_stack_report(path, snapshot):
    doc, receipt = read_stack_input(path, with_receipt=True)
    return dict(build_stack_report(doc, snapshot), artifact=receipt)


def command(args):
    from .cli import canonical, write_file
    from .workspace import snapshot
    paths = [p.resolve() for p in (args.file, args.cache, args.trace_output) if p]
    if len(set(paths)) != len(paths):
        raise AtlasError("Use distinct paths for raw samples, trace output and parse cache.")
    report = load_stack_report(args.file, snapshot(args.repo, args.ref, args.cache))
    if args.trace_output:
        write_file(args.trace_output, canonical(as_profile_capture(report)))
    print(canonical(report) if args.format == "json" else render_report(report, args.format == "html"), end="")


def add_commands(sub):
    cmd = sub.add_parser("stack-samples", help="Inspect native q stacks, self/inclusive sample counts and source matches.")
    cmd.add_argument("file", type=Path)
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--format", choices=("text", "html", "json"), default="text")
    cmd.add_argument("--trace-output", type=Path, help="Write verified inclusive measurements for profile-runs.")
    cmd.set_defaults(action=command)
