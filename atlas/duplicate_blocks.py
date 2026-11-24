"""Find exact runs of complete q statements across different named functions."""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations

from .analyze import Source, analyze_file, field, named_callable, syntax_bytes
from .repository import AtlasError
from .workspace import grammar

MAX_STATEMENTS = 150_000
MAX_CANONICAL_BYTES = 48 * 1024 * 1024
MAX_SEED_OCCURRENCES = 128
MAX_PAIRS = 250_000
MAX_EXTENSIONS = 2_000_000
MAX_GROUPS = 100
MAX_MEMBERS = 64
SNIPPET_CHARS = 4096


@dataclass
class Segment:
    definition: dict
    ids: list
    spans: list
    # Prefix sums make size checks independent of the length of a matching run.
    tokens: list


class StatementIndex:
    def __init__(self, minimum):
        self.minimum = minimum
        self.words = {}
        self.canonical = []
        self.canonical_bytes = 0
        self.count = 0
        self.segments = []
        self.barriers = 0
        self.limit = None

    def extract(self, data, root, definitions):
        source = Source(data)
        for expr in root.findall("./progn/func_app"):
            lhs, rhs = field(expr, "parameter1"), field(expr, "parameter2")
            if lhs is None or rhs is None:
                continue
            key = (int(lhs.get("srow")) + 1, int(lhs.get("scol")) + 1)
            definition = definitions.get(key)
            if definition is None:
                continue
            fn, _ = named_callable(source, rhs)
            body = field(fn, "body")
            if body is None:
                continue
            segment = Segment(definition, [], [], [0])
            separated = False
            for node in body:
                if node.tag in {"comment", "comment_block", "newline_extra"}:
                    continue
                if node.tag == "semicolon":
                    # An empty expression is not a source match across its neighbours.
                    if separated:
                        self.finish(segment)
                        segment = Segment(definition, [], [], [0])
                    separated = True
                    continue
                separated = False
                if any(n.tag == "func_definition" for n in node.iter()):
                    self.barriers += 1
                    self.finish(segment)
                    segment = Segment(definition, [], [], [0])
                    continue
                if self.count >= MAX_STATEMENTS:
                    self.finish(segment)
                    self.limit = "indexed statement limit reached"
                    return {}
                encoded, size = syntax_bytes(source, node, statement=True)
                word = self.words.get(encoded)
                if word is None:
                    if self.canonical_bytes + len(encoded) > MAX_CANONICAL_BYTES:
                        self.finish(segment)
                        self.limit = "canonical syntax byte limit reached"
                        return {}
                    word = len(self.canonical)
                    self.words[encoded] = word
                    self.canonical.append(encoded)
                    self.canonical_bytes += len(encoded)
                self.count += 1
                segment.ids.append(word)
                segment.spans.append(tuple(int(node.get(k)) + 1 for k in ("srow", "scol", "erow", "ecol")))
                segment.tokens.append(segment.tokens[-1] + size)
            self.finish(segment)
        return {}

    def finish(self, segment):
        if len(segment.ids) >= self.minimum:
            self.segments.append(segment)


def build_index(snap, minimum):
    result = StatementIndex(minimum)
    files = defaultdict(dict)
    for (path, _), definition in snap.definitions.items():
        files[path][definition["line"], definition["column"]] = definition
    # Normal review and snapshot caches stay compact. Only this optional mode
    # parses the selected files again to retain collision-verifiable syntax.
    with grammar() as lib:
        for path in sorted(files):
            raw = "\n".join(snap.source_lines[path]).encode()
            def extract(data, root):
                return result.extract(data, root, files[path])
            parsed = analyze_file(raw, lib, extractor=extract)
            if parsed.get("withheld"):
                # The same grammar and immutable bytes supplied the snapshot;
                # silently losing a previously indexed definition would hide a gap.
                raise AtlasError(f"Could not extract statement syntax for {path}.")
            if result.limit:
                break
    return result


def match_runs(index, minimum, min_tokens):
    seeds = defaultdict(list)
    capped = set()
    for seq, segment in enumerate(index.segments):
        for i in range(len(segment.ids) - minimum + 1):
            seed = tuple(segment.ids[i:i+minimum])
            if seed in capped:
                continue
            if len(seeds[seed]) == MAX_SEED_OCCURRENCES:
                del seeds[seed]
                capped.add(seed)
            else:
                seeds[seed].append((seq, i))
    groups = defaultdict(set)
    pairs = extensions = 0
    limit = None
    for sites in seeds.values():
        for (a, i), (b, j) in combinations(sites, 2):
            if pairs >= MAX_PAIRS:
                limit = "candidate pair limit reached"
                break
            pairs += 1
            left, right = index.segments[a], index.segments[b]
            if left.definition["name"] == right.definition["name"]:
                continue
            if i and j and left.ids[i-1] == right.ids[j-1]:
                # The common sequence begins earlier. Its earlier seed owns the match.
                continue
            n = minimum
            while i+n < len(left.ids) and j+n < len(right.ids):
                if extensions >= MAX_EXTENSIONS:
                    limit = "statement extension limit reached"
                    break
                extensions += 1
                if left.ids[i+n] != right.ids[j+n]:
                    break
                n += 1
            if limit:
                break
            if left.tokens[i+n] - left.tokens[i] < min_tokens:
                continue
            sig = tuple(left.ids[i:i+n])
            if len(set(sig)) > 1:
                groups[sig].update(((a, i), (b, j)))
        if limit:
            break
    return groups, len(capped), limit


def nonoverlapping(sites, length):
    available, result = {}, []
    for seq, start in sorted(sites):
        if start >= available.get(seq, 0):
            result.append((seq, start))
            available[seq] = start + length
    return result


def member(snap, segment, start, count):
    d = segment.definition
    line, col = segment.spans[start][:2]
    end, end_col = segment.spans[start+count-1][2:]
    lines = snap.source_lines[d["path"]][line-1:end]
    encoded = [s.encode() for s in lines]
    encoded[-1] = encoded[-1][:end_col-1]
    encoded[0] = encoded[0][col-1:]
    text = b"\n".join(encoded).decode()
    return dict(name=d["name"], path=d["path"], line=line, column=col, end_line=end, end_column=end_col,
                processes=d["processes"], capabilities=d["capabilities"], ambiguous=d["ambiguous"],
                source=text[:SNIPPET_CHARS], source_truncated=len(text) > SNIPPET_CHARS)


def find_duplicate_blocks(snap, min_statements=3, min_tokens=16):
    if not 2 <= min_statements <= 32 or min_tokens < 1:
        raise AtlasError("Use 2 to 32 complete statements and a positive minimum token count.")
    index = build_index(snap, min_statements)
    raw, popular, limit = match_runs(index, min_statements, min_tokens)
    ranked = []
    for sig, points in raw.items():
        sites = nonoverlapping(points, len(sig))
        seq, start = sites[0]
        segment = index.segments[seq]
        tokens = segment.tokens[start+len(sig)] - segment.tokens[start]
        ranked.append((tokens, sig, sites, len(points) - len(sites)))
    ranked.sort(key=lambda r: (-r[0], -len(r[1]), r[2][0]))
    groups = []
    for tokens, sig, sites, overlap in ranked[:MAX_GROUPS]:
        fingerprint = sha256()
        for word in sig:
            canonical = index.canonical[word]
            fingerprint.update(len(canonical).to_bytes(8, "big"))
            fingerprint.update(canonical)
        # In a very common group, retain one member per definition before
        # repeated occurrences so the visible evidence always spans functions.
        seen, first, rest = set(), [], []
        for site in sites:
            d = index.segments[site[0]].definition
            (rest if d["name"] in seen else first).append(site)
            seen.add(d["name"])
        visible = (first + rest)[:MAX_MEMBERS]
        groups.append(dict(method="exact statement syntax", fingerprint=fingerprint.hexdigest(), tokens=tokens,
                           statements=len(sig), occurrences=len(sites), overlapping_omitted=overlap,
                           omitted_members=len(sites)-len(visible),
                           members=[member(snap, index.segments[s], i, len(sig)) for s, i in visible]))
    reasons = [x for x in (index.limit, limit) if x]
    if popular:
        reasons.append(f"{popular} seed patterns exceeded {MAX_SEED_OCCURRENCES} occurrences.")
    return dict(schema_version=1, mode="blocks", revision=snap.revision, analyzer=snap.analyzer,
                min_tokens=min_tokens, min_statements=min_statements, indexed=len(snap.definitions),
                eligible=len({(s.definition["path"], s.definition["name"]) for s in index.segments}),
                indexed_statements=index.count, nested_scope_barriers=index.barriers, groups=groups,
                omitted_groups=max(0, len(ranked)-len(groups)), search_limits=reasons, diagnostics=snap.diagnostics)
