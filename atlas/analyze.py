"""Extract source-located q facts from the pinned Tree-sitter grammar. Never load the q program."""

import hashlib
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


def field(node, name):
    return None if node is None else node.find(f"./*[@field='{name}']")


def line(node):
    return int(node.attrib["srow"]) + 1


def qualify(namespace, name):
    return name if name.startswith(".") or namespace == "." else namespace + "." + name


def parts(node):
    """Retain argument holes such as f[a;;b]."""
    result = [None]
    for child in node:
        if child.tag == "semicolon":
            result.append(None)
        elif child.tag not in {"comment", "comment_block", "newline_extra"}:
            result[-1] = child
    return [] if len(result) == 1 and result[0] is None else result


def identifier(name):
    return re.fullmatch(r"[A-Za-z][A-Za-z0-9]*", name) is not None


def regular_symbol(node):
    if node is not None and node.tag == "symbol" and len(node) == 1 and node[0].tag == "regular_symbol":
        raw = node[0].text or ""
        if re.fullmatch(r"`\.?[A-Za-z][A-Za-z0-9.]*", raw):
            return raw[1:]
    return None


class Source:
    def __init__(self, data):
        self.data = data
        self.offsets = [0, *(m.end() for m in re.finditer(b"\n", data))]

    def text(self, node):
        if node is None:
            return ""
        start = self.offsets[int(node.attrib["srow"])] + int(node.attrib["scol"])
        end = self.offsets[int(node.attrib["erow"])] + int(node.attrib["ecol"])
        return self.data[start:end].decode("utf-8")


def local_names(source, body, params):
    if params is None:
        names = {"x", "y", "z"}
    else:
        names = {source.text(arg) for arg in parts(params) if arg is not None}
    # In a q lambda, a local assignment shadows a global throughout the body.
    # A qSQL projection and a table constructor each introduce a different scope.
    pending = [body]
    while pending:
        node = pending.pop()
        if node.tag in {"sql_expression", "table_definition", "func_definition"}:
            continue
        lhs = field(node, "parameter1")
        if (source.text(field(node, "function")) == ":" and lhs is not None and
                lhs.tag == "variable" and identifier(source.text(lhs))):
            names.add(source.text(lhs))
        pending.extend(node)
    return names


class FunctionScan:
    def __init__(self, source, namespace, arities, bound):
        self.text = source.text
        self.namespace = namespace
        self.arities = arities
        self.bound = bound
        self.facts = []

    def emit(self, node, kind, target):
        self.facts.append({"kind": kind, "target": target, "line": line(node),
                           "column": int(node.attrib["scol"]) + 1})

    def table_input(self, table, write):
        name = regular_symbol(table)
        if name is not None:
            self.emit(table, "write-table-by-name" if write else "read-table-name", name)
            return name
        raw = self.text(table)
        if write and table.tag == "table_definition":
            self.emit(table, "update-table-value", "table literal")
        elif not write and table.tag == "variable" and raw not in self.bound:
            name = qualify(self.namespace, raw)
            self.emit(table, "read-table-binding", name)
            return name
        else:
            self.emit(table, "unresolved-update-target" if write else "unresolved-table-input", raw)
        return None

    def column_inputs(self, node, kind, table):
        """Only simple expression operands are candidates; a column name can resolve to a q variable."""
        if node.tag == "variable":
            name = self.text(node)
            if identifier(name) and name not in self.bound:
                self.emit(node, kind, f"{table}.{name}")
            return
        if node.tag in {"table_conditions", "table_columns", "parenthesis_exp"}:
            for child in node:
                self.column_inputs(child, kind, table)
        elif node.tag == "func_app":
            if self.text(field(node, "function")) == ":":
                rhs = field(node, "parameter2")
                if rhs is not None:
                    self.column_inputs(rhs, kind, table)
                return
            for key in ("parameter1", "parameter2", "parameters"):
                arg = field(node, key)
                if arg is None:
                    continue
                if arg.tag == "parameter_pass":
                    for item in parts(arg):
                        if item is not None:
                            self.column_inputs(item, kind, table)
                else:
                    self.column_inputs(arg, kind, table)

    def query_calls(self, node):
        # qSQL has its own name resolution. A fully qualified application is useful
        # for review even when the table or column schema has not been supplied.
        pending = list(node)
        while pending:
            item = pending.pop()
            if item.tag == "sql_expression":
                self.template(item)
                continue
            if item.tag == "func_definition":
                self.emit(item, "unresolved-nested-scope", self.text(item))
                continue
            if item.tag == "func_app":
                fn = field(item, "function")
                if fn is not None and fn.tag == "variable":
                    name = self.text(fn)
                    if name in {"eval", "value", "get"}:
                        arg = field(item, "parameters")
                        if arg is None:
                            arg = field(item, "parameter1")
                        self.emit(fn, "unresolved-" + name, self.text(arg))
                    elif name.startswith("."):
                        self.emit(fn, "application-candidate", name)
            pending.extend(item)

    def template(self, node):
        self.query_calls(node)
        verb = self.text(node).split(maxsplit=1)[0].split("[", 1)[0]
        table = field(node, "table")
        if table is None or verb not in {"select", "exec", "update", "delete"}:
            self.emit(node, "unresolved-qsql", self.text(node))
            return
        name = self.table_input(table, verb in {"update", "delete"})
        if name is None:
            return
        columns = field(node, "columns")
        for col in () if columns is None else columns:
            lhs, rhs = field(col, "parameter1"), field(col, "parameter2")
            is_alias = self.text(field(col, "function")) == ":" and lhs is not None and lhs.tag == "variable"
            if verb == "update" and is_alias:
                self.emit(lhs, "write-column-by-name", f"{name}.{self.text(lhs)}")
            elif verb == "delete" and col.tag == "variable":
                self.emit(col, "write-column-by-name", f"{name}.{self.text(col)}")
                continue
            if is_alias and rhs is not None:
                if verb in {"select", "exec"} and rhs.tag == "variable" and identifier(self.text(rhs)) and self.text(rhs) not in self.bound:
                    self.emit(col, "column-map-candidate", f"{name}.{self.text(rhs)} -> result.{self.text(lhs)}")
                self.column_inputs(rhs, "read-column-name", name)
            else:
                self.column_inputs(col, "read-column-name", name)
        for key, kind in (("conditions", "filter-column-name"), ("keys", "group-column-name")):
            group = field(node, key)
            if group is not None:
                self.column_inputs(group, kind, name)

    def enlisted(self, node):
        while node is not None and node.tag == "parenthesis_exp" and len(node) == 1:
            node = node[0]
        if self.text(field(node, "function")) == "enlist":
            return field(node, "parameter1")
        return None

    def functional(self, node, name, args):
        write = name == "!"
        table, _, _, columns = args[:4]
        target = self.table_input(table, write)
        # Recognize the single-field literal dict (enlist `out)!enlist `in.
        lhs = self.enlisted(field(columns, "parameter1"))
        rhs = self.enlisted(field(columns, "parameter2"))
        alias, input_name = regular_symbol(lhs), regular_symbol(rhs)
        if target and self.text(field(columns, "function")) == "!" and alias:
            if write:
                self.emit(lhs, "write-column-by-name", f"{target}.{alias}")
            if input_name:
                self.emit(rhs, "read-column-name", f"{target}.{input_name}")
                if not write:
                    self.emit(columns, "column-map-candidate", f"{target}.{input_name} -> result.{alias}")
                return
        self.emit(columns, "unresolved-functional-columns", self.text(columns))

    def application(self, node):
        fn = field(node, "function")
        params = field(node, "parameters")
        left = field(node, "parameter1")
        right = field(node, "parameter2")
        name = self.text(fn)
        args = parts(params) if params is not None else []
        if name in {"?", "!"} and len(args) in {4, 5} and all(a is not None for a in args):
            self.query_calls(node)
            self.functional(node, name, args)
            return
        if name in {":", "::"} and left is not None and left.tag == "variable":
            dest = self.text(left)
            if name == "::" or dest.startswith("."):
                self.emit(left, "replace-binding-by-name", qualify(self.namespace, dest))
            if right is not None:
                self.visit(right)
            return
        if name in {".", "@"} and args and all(arg is not None for arg in args):
            # These operators dispatch on runtime types. The dyad can apply/index;
            # three or four arguments can also trap or amend a named object.
            self.emit(fn, "unresolved-indirect-operation", self.text(args[0]))
        elif name in {"value", "get", "eval", "system"} and name not in self.bound:
            self.emit(fn, "unresolved-" + name, self.text(left if params is None else params))
        elif name in {"insert", "upsert", "set"} and name not in self.bound:
            dest = left if params is None else (args[0] if len(args) == 2 and all(a is not None for a in args) else None)
            if dest is not None:
                target = regular_symbol(dest)
                if target:
                    kind = "replace-binding-by-name" if name == "set" else "write-table-by-name"
                    self.emit(dest, kind, target)
                else:
                    self.emit(dest, "unresolved-update-target", self.text(dest))
        elif fn is not None and fn.tag == "variable":
            target = qualify(self.namespace, name)
            arity = self.arities.get(target)
            if name in self.bound:
                kind, target = "unresolved-apply-or-index", name
            elif any(a is None for a in args):
                kind = "projection-candidate"
            elif target in self.arities and arity is not None:
                argc = len(args) if params is not None else int(left is not None) + int(right is not None)
                if argc == arity:
                    kind = "call-candidate"
                elif 0 < argc < arity:
                    kind = "projection-candidate"
                else:
                    kind = "application-candidate"
            elif target in self.arities or name.startswith(".") or name not in COMMON_PRIMITIVES:
                kind = "application-candidate"
            else:
                kind = None
            if kind:
                self.emit(fn, kind, target)
        elif fn is not None and fn.tag == "func_app":
            # Negative-handle send of a literal message tuple, e.g. neg[h] (`upd;t;x).
            handle = field(fn, "parameters")
            handles = parts(handle) if handle is not None else []
            message = parts(left) if left is not None and left.tag == "list_definition" else []
            if self.text(field(fn, "function")) == "neg" and len(handles) == 1 and handles[0] is not None and message:
                method = regular_symbol(message[0])
                if method:
                    self.emit(node, "possible-async-ipc", method)
                    self.emit(fn, "unresolved-peer", self.text(handles[0]))
            self.visit(fn)
        for child in node:
            if child is not fn:
                self.visit(child)

    def visit(self, node):
        if node.tag == "func_definition":
            self.emit(node, "unresolved-nested-scope", self.text(node))
        elif node.tag == "sql_expression":
            self.template(node)
        elif node.tag == "func_app":
            self.application(node)
        elif node.tag == "variable":
            name = self.text(node)
            if name not in self.bound:
                target = qualify(self.namespace, name)
                if target in self.arities:
                    self.emit(node, "function-reference", target)
                elif name.startswith("."):
                    self.emit(node, "binding-reference", target)
        else:
            for child in node:
                self.visit(child)


# These q words are parsed as ordinary variable nodes in prefix use. A visible
# source definition or a local binding above always takes precedence.
COMMON_PRIMITIVES = frozenset("""
abs all any asc attr avg avgs ceiling cols count cut deltas desc dev differ distinct enlist
exec exit fills first flip floor group hopen hclose key keys last lower max maxs med meta
min mins neg not null parse prev prd rank ratios raze read0 read1 reverse rsum show sqrt
ssr string sum sums tables til type upper var where xbar
""".split())


def extract(data, root):
    source = Source(data)
    namespace = "."
    pending = []
    top_level = []
    rebound_names = set()
    for statement in root:
        if statement.tag == "system_command":
            text = source.text(statement)
            top_level.append({"line": line(statement), "text": text})
            if source.text(field(statement, "command")) == "\\d":
                match = re.fullmatch(r"\\d\s+(\.|\.[A-Za-z][\w.]*)\s*", text)
                if match:
                    namespace = match[1]
                elif text.strip() != "\\d":
                    # It could change the namespace. Do not qualify following definitions speculatively.
                    return withheld(line(statement), "Unsupported namespace command; file definitions withheld.")
        elif statement.tag == "progn":
            for expr in statement:
                if expr.tag in {"semicolon", "comment", "comment_block", "newline_extra"}:
                    continue
                lhs, fn = field(expr, "parameter1"), field(expr, "parameter2")
                if (source.text(field(expr, "function")) in {":", "::"} and lhs is not None and
                        lhs.tag == "variable" and fn is not None and fn.tag == "func_definition"):
                    pending.append((qualify(namespace, source.text(lhs)), namespace, lhs, fn))
                else:
                    # A non-lambda assignment can replace a definition during startup.
                    if source.text(field(expr, "function")) in {":", "::"} and lhs is not None and lhs.tag == "variable":
                        rebound_names.add(qualify(namespace, source.text(lhs)))
                    top_level.append({"line": line(expr), "text": source.text(expr)})
        elif statement.tag not in {"comment", "comment_block", "semicolon", "newline_extra", "shebang"}:
            top_level.append({"line": line(statement), "text": source.text(statement)})

    counts = Counter(item[0] for item in pending)
    arities = {}
    for name, _, _, fn in pending:
        if name in rebound_names:
            continue
        params = field(fn, "parameters")
        arities[name] = len(parts(params)) if params is not None and counts[name] == 1 else None
    definitions = []
    for name, namespace, lhs, fn in pending:
        body = field(fn, "body")
        facts = []
        if body is not None:
            scan = FunctionScan(source, namespace, arities, local_names(source, body, field(fn, "parameters")))
            scan.visit(body)
            facts = sorted(scan.facts, key=lambda f: (f["line"], f["column"], f["kind"], f["target"]))
        digest = hashlib.sha256(source.text(fn).encode("utf-8")).hexdigest()
        definitions.append({"name": name, "line": line(lhs), "end_line": int(fn.attrib["erow"]) + 1,
                            "digest": digest, "facts": facts})
    return {"definitions": definitions, "diagnostics": [], "top_level": top_level, "withheld": False}


def withheld(at_line, message):
    return {"definitions": [], "diagnostics": [{"line": at_line, "message": message}], "top_level": [], "withheld": True}


def analyze_file(source: bytes, library: Path) -> dict:
    """Analyze UTF-8 source bytes, retaining one-based line and UTF-8 byte columns."""
    try:
        source.decode("utf-8")
    except UnicodeDecodeError as exc:
        return withheld(1 + source.count(b"\n", 0, exc.start), "Invalid UTF-8 source; file definitions withheld.")
    # Some CLI versions materialize stdin at a shared predictable pathname.
    # A unique source file keeps concurrent indexes independent.
    with tempfile.TemporaryDirectory(prefix="atlas-parse-") as tmp:
        path = Path(tmp) / "source.q"
        path.write_bytes(source)
        proc = subprocess.run(["tree-sitter", "parse", "--lib-path", str(library.resolve()),
                               "--lang-name", "q", "--xml", str(path)], capture_output=True)
    if proc.returncode:
        # The CLI appends its first recovery location after XML (including MISSING anonymous tokens).
        summary = proc.stdout.rsplit(b"</sources>", 1)[-1]
        error = re.search(rb"\((ERROR|MISSING)[^\n]*?\[(\d+),\s*(\d+)\]", summary)
        if error:
            kind, row, col = error.groups()
            return withheld(int(row) + 1, f"Grammar recovery ({kind.decode()}) at byte column {int(col)+1}; file definitions withheld.")
        raise RuntimeError("Tree-sitter could not parse with the installed q grammar. Check the CLI and parser library.")
    try:
        root = ET.fromstring(proc.stdout.lstrip()).find("./source/program")
    except ET.ParseError:
        return withheld(1, "Source could not be represented by the parser's XML output; file definitions withheld.")
    if root is None:
        raise RuntimeError("Unexpected q grammar output. Rebuild the vendored parser.")
    try:
        return extract(source, root)
    except RecursionError:
        return withheld(1, "Expression nesting exceeds the analyzer limit; file definitions withheld.")
