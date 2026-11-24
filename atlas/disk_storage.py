"""Cite q file operands without assigning a filesystem, table layout or shared dataset identity."""
from html import escape
import re

from .analyze import field, literal_file_path

READS = frozenset({'get', 'value', 'read0', 'read1'})
WRITES = frozenset({'set', 'upsert', 'insert', '0:', '1:'})
RAW = {'read0':'text lines', 'read1':'bytes', '0:':'text output', '1:':'binary output'}
QUERY_WRITES = frozenset({'update', 'delete', 'functional !'})


def handle_fact(scan, op, call, args):
    from .lineage import position, unparen

    if len(args) != (2 if op in WRITES else 1) or any(a is None for a in args):
        return None
    target = unparen(args[0])
    path = literal_file_path(target)
    if path is None and (scan.text(field(target, 'function')) != 'hsym' or 'hsym' in scan.bound):
        return None
    kind, access = 'file-read', 'read'
    if op in QUERY_WRITES:
        kind, access = 'unresolved-file-query-write', 'unverified query write'
    elif op in WRITES:
        kind, access = 'file-write', 'write'
    # The source syntax can prove a file spelling or a computed handle expression only.
    fact = dict(kind=kind if path is not None else 'unresolved-file-handle', target=path or scan.text(target), **position(target))
    address = 'computed' if path is None else 'absolute' if path.startswith('/') else 'relative'
    details = dict(operation=op, access=access, expression=scan.text(target),
                   literal_path=path, address=address,
                   object_kind='raw I/O' if op in RAW else 'q object', statement=position(call))
    if op in RAW:
        details['raw_form'] = RAW[op]
    if op in WRITES:
        rhs = unparen(args[1])
        payload = scan.text(rhs)
        details['input_form'] = 'table literal' if rhs.tag == 'table_definition' else 'other expression'
        details['input_expression'] = payload[:256]
        details['input_truncated'] = len(payload) > 256
        if path is not None and op == 'set' and rhs.tag == 'table_definition':
            details['layout_hint'] = ('Trailing slash requests a directory-form write. Compatible tables can be splayed.'
                                      if path.endswith('/') else
                                      'This form can serialize a table into a regular file. The filesystem target is unverified.')
    fact['file_operand'] = details
    return fact


def file_sites(snapshot, target=None):
    from .index import labels

    sites = []
    def append(path, owner, processes, facts, phase):
        for fact in facts:
            handle = fact.get('file_operand')
            if not handle or (target is not None and target not in (owner, handle['expression'])):
                continue
            line = fact['line']
            lines = snapshot.source_lines.get(path, ())
            src = lines[line-1] if 0 < line <= len(lines) else ''
            site = dict(handle, path=path, blob=snapshot.blobs[path], source_sha256=snapshot.hashes[path],
                        function=owner, processes=processes, phase=phase,
                        line=line, column=fact['column'], end_line=fact['end_line'], end_column=fact['end_column'],
                        source=src[:600], truncated=len(src)>600)
            for key in ('guards','iterator_path','timing'):
                if key in fact:
                    site[key] = fact[key]
            sites.append(site)

    for d in snapshot.definitions.values():
        append(d['path'], d['name'], d['processes'], d['facts'], 'function body')
        for part in d.get('construction_inputs', []):
            append(d['path'], d['name'], d['processes'], part['facts'], 'projection construction')
    for path, statements in snapshot.top_level.items():
        scopes = labels(path, snapshot.config['processes'])
        for stmt in statements:
            append(path, '<top level>', scopes, stmt.get('startup_facts', ()), 'script load')
            append(path, '<top level>', scopes, stmt.get('timed_file_facts', ()), 'timed script expression')
            if 'lazy_view' in stmt:
                append(path, stmt['lazy_view'], scopes, stmt.get('view_facts', ()), 'view evaluation')
    return sorted(sites, key=lambda x:(x['path'],x['line'],x['column'],x['function'],x['phase']))


def timing_spec(source, statement):

    text = source.text(statement)
    match = re.match(r'\\(?:ts|t):([0-9]+i?|[A-Za-z][A-Za-z0-9_]*)\s', text)
    repeat = match[1] if match else None
    if repeat is not None and re.fullmatch(r'0+i?', repeat):
        return None
    return dict(command=source.text(field(statement, 'command')), repetition_expression=repeat)


def timed_file_facts(source, namespace, statement):
    from .startup_facts import collect
    timing = timing_spec(source, statement)
    if timing is None:
        return []
    return [dict(fact, timing=timing) for child in statement if child.tag in {'func_app','sql_expression','parenthesis_exp'}
            for fact in collect(source, namespace, child) if 'file_operand' in fact]


def summary(s):
    kind = s.get('raw_form', 'q object')
    if s.get('input_form') == 'table literal':
        kind += ', table literal supplied'
    if s['access'] == 'unverified query write':
        kind += ', persistence unverified'
    scope = ', '.join(s['processes']) or 'process undeclared'
    phase = ' · timed expression, executions unobserved' if s.get('timing') else ''
    return f"{s['path']}:{s['line']}:{s['column']}  {s['function']} · {s['operation']} {s['expression']} · {kind} · {s['address']} · {scope}{phase}"


SCOPE = ('Each row cites a possible access. A relative file handle depends on the executing process’s working directory. '
         'Object type, storage layout, successful execution and shared filesystem identity require independent evidence.')


def render_sites(sites):
    if not sites:
        return ''
    from .render import safe_text
    def e(s):
        return escape(safe_text(s))
    items = ''.join(f'<details><summary>{e(summary(s))}</summary><p>{e(s["phase"])} {e(s.get("layout_hint", ""))}</p>'
                    f'<pre>{e(s["source"])}{" …" if s["truncated"] else ""}</pre></details>' for s in sites)
    return '<section><h2>File access in source</h2><p>'+e(SCOPE)+'</p>'+items+'</section>'
