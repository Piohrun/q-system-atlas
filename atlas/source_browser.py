"""Inspectable Git source at both reviewed revisions, including files with parser recovery."""
import base64
from contextlib import contextmanager
from contextvars import ContextVar
from difflib import SequenceMatcher
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from urllib.parse import urlencode

from .repository import AtlasError, INVALID_SOURCE, blob_reader, entries, resolve, source_skip_reason

from .script_text import prefix_message, read_q_text

ASSETS = Path(__file__).with_name("assets")
linked_sources = ContextVar("bundle_sources", default=None)


def _lines(text):
    """LF is also the parser's line delimiter. A trailing LF terminates the last line."""
    return text.removesuffix("\n").split("\n") if text else []


def _edits(left, right):
    start = 0
    while start < min(len(left), len(right)) and left[start] == right[start]:
        start += 1
    a, b = len(left), len(right)
    while start < a and start < b and left[a - 1] == right[b - 1]:
        a -= 1
        b -= 1
    if start == a == b:
        return [], False
    if (a - start) * (b - start) > 2_000_000:
        return [[start, a, start, b]], True
    matcher = SequenceMatcher(None, left[start:a], right[start:b], autojunk=False)
    return [[start + i, start + j, start + k, start + m] for op, i, j, k, m in matcher.get_opcodes()
            if op != "equal"], False


def source_model(base, head):
    paths, blobs = {}, {}
    for side, snap in (("base", base), ("head", head)):
        for path, oid in sorted(snap.blobs.items()):
            row = paths.setdefault(path, {})
            row[side] = dict(oid=oid, unavailable=snap.unreadable.get(path), analysis_withheld=path in snap.unavailable)
            if path in snap.partial_sources:
                row[side]["partial_source"] = snap.partial_sources[path]
            if path in snap.unreadable or oid in blobs:
                continue
            raw = snap.source_lines[path]
            terminated = len(raw) > 1 and raw[-1] == ""
            lines = raw[:-1] if terminated else raw
            blobs[oid] = dict(lines=[] if lines == [""] and not terminated else lines, final_lf=terminated)
            if path in snap.partial_sources:
                # The displayed prefix's trailing LF says nothing about the raw footer's last byte.
                blobs[oid].update(partial_source=snap.partial_sources[path], prefix_final_lf=terminated, final_lf=None)
    for row in paths.values():
        a, b = row.get("base"), row.get("head")
        row["change"] = ("added" if not a else "removed" if not b else
                         "unchanged" if a == b else "modified")
        row["edits"], row["coarse"] = [], False
        if row["change"] == "unchanged" or any(v and v["unavailable"] for v in (a, b)):
            continue
        old, new = [(blobs[v["oid"]]["lines"] if v else []) for v in (a, b)]
        if a and b and bool(a.get("partial_source")) != bool(b.get("partial_source")):
            row["diff_note"] = "One side has an omitted footer. The complete-file line comparison is unavailable."
            continue
        if any(v and v.get("partial_source") for v in (a, b)):
            row["diff_note"] = "Line changes cover only the displayed script prefixes."
            if a and b and old == new and a["oid"] != b["oid"]:
                row["diff_note"] = "The executable prefixes are identical. The committed bytes differ in the omitted footer."
        row["edits"], row["coarse"] = _edits(old, new)
    return dict(schema_version=1, base=base.revision, head=head.revision, paths=paths, blobs=blobs)


@contextmanager
def bundle_citations(model):
    token = linked_sources.set(model)
    try:
        yield
    finally:
        linked_sources.reset(token)


def source_target(side, path, line, column=None):
    params = dict(side=side, path=path, line=line)
    if column is not None:
        params["column"] = column
    return "source.html#" + urlencode(params)


def available_link(side, path, line, column=None):
    model = linked_sources.get()
    if model is None or type(line) is not int:
        return None
    version = model["paths"].get(path, {}).get(side)
    if version and not version["unavailable"] and 1 <= line <= len(model["blobs"][version["oid"]]["lines"]):
        return source_target(side, path, line, column)
    return None


def citation(side, path, line, label=None, *, column=None):
    from .render import safe_text
    text = escape(safe_text(f"{path}:{line}" if label is None else str(label)))
    url = available_link(side, path, line, column)
    return f'<a href="{escape(url, quote=True)}">{text}</a>' if url else text


def render_source(model):
    script = "\n".join((ASSETS / name).read_text(encoding="utf-8") for name in ("source_position.js", "source.js"))
    style = (ASSETS / "source.css").read_text(encoding="utf-8")
    digest = base64.b64encode(sha256(script.encode()).digest()).decode()
    data = json.dumps(model, ensure_ascii=True, sort_keys=True, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-{digest}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Source browser · Q System Atlas</title><style>{style}</style></head><body><header><div class="wrap"><a href="index.html">Q System Atlas</a><a href="review.html">Change review</a></div></header>
<main><h1>Source browser</h1>
<div class="controls"><label>Revision<select id="side"><option value="head">Head · {model["head"][:12]}</option><option value="base">Base · {model["base"][:12]}</option></select></label>
<label>File<select id="file"></select></label><form id="jump"><label>Line<input id="line" type="number" min="1" required></label><button>Go</button></form></div>
<form id="find"><label for="needle">Find literal text in this revision</label><div><input id="needle" type="search" required><select id="scope" aria-label="Search scope"><option value="all">All files</option><option value="file">Selected file</option></select><button>Search</button></div></form>
<p role="status" id="message"></p><section id="results"></section><section id="view"></section>
<noscript>Enable JavaScript to browse these files or run qatlas search on the local repository.</noscript></main>
<script type="application/json" id="sources">{data}</script><script>{script}</script></body></html>'''


def search(repo, ref, needle, path=None, limit=50):
    if not needle or any(c in needle for c in "\r\n\x00") or not 1 <= limit <= 1000:
        raise AtlasError("Use a nonempty single-line search string and a limit from 1 to 1000.")
    revision = resolve(repo, ref)
    rows = [e for e in entries(repo, revision) if e.path.endswith(".q") and (path is None or e.path == path)]
    if path is not None and not rows:
        raise AtlasError(f"No tracked q file at {path!r} in {revision[:12]}")
    matches, skipped, partial_sources, total = [], [], [], 0
    with blob_reader(repo) as read:
        for e in rows:
            reason = source_skip_reason(e)
            text, partial = (None, None) if reason else read_q_text(read(e.oid))
            if partial:
                partial_sources.append(dict(path=e.path, oid=e.oid, **partial))
            if text is None:
                skipped.append(dict(path=e.path, reason=reason or INVALID_SOURCE))
                continue
            for line, value in enumerate(_lines(text), 1):
                pos = value.find(needle)
                if pos < 0:
                    continue
                total += 1
                if len(matches) < limit:
                    matches.append(dict(path=e.path, line=line, column=len(value[:pos].encode("utf-8")) + 1,
                                        oid=e.oid, text=value))
    return dict(schema_version=1, revision=revision, needle=needle, matching_lines=total, matches=matches,
                omitted=total - len(matches), skipped=skipped, partial_sources=partial_sources)


def command(args):
    from .cli import canonical
    from .render import safe_text
    result = search(args.repo, args.ref, args.text, args.path, args.limit)
    if args.format == "json":
        print(canonical(result), end="")
        return
    print(f'{result["matching_lines"]} matching lines at {result["revision"][:12]}')
    for row in result["matches"]:
        print(safe_text(f'{row["path"]}:{row["line"]}:{row["column"]}  {row["text"]}'))
    if result["omitted"]:
        print(f'{result["omitted"]} additional lines omitted.')
    for row in result["partial_sources"]:
        print(safe_text(f'{row["path"]} · {prefix_message(row)}'))
    for row in result["skipped"]:
        print(safe_text(f'Skipped {row["path"]} · {row["reason"]}'))


def add_commands(sub):
    cmd = sub.add_parser("search", help="Find exact, case-sensitive text in a committed q tree, including comments and strings.")
    cmd.add_argument("text")
    cmd.add_argument("--repo", type=Path, default=Path("."))
    cmd.add_argument("--ref", default="HEAD")
    cmd.add_argument("--path", help="Restrict the search to this exact repository-relative q file.")
    cmd.add_argument("--limit", type=int, default=50)
    cmd.add_argument("--format", choices=("text", "json"), default="text")
    cmd.set_defaults(action=command)
