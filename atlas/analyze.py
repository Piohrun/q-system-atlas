"""Extract source-located q facts from the pinned Tree-sitter grammar. Never load the q program."""

import hashlib
import json
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path


SIMPLE_NAME = r"[A-Za-z][A-Za-z0-9_]*"
COMPOUND_NAME = rf"{SIMPLE_NAME}(?:\.{SIMPLE_NAME})*"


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
    return re.fullmatch(SIMPLE_NAME, name) is not None


def regular_symbol(node):
    if node is not None and node.tag == "symbol" and len(node) == 1 and node[0].tag == "regular_symbol":
        raw = node[0].text or ""
        if re.fullmatch(rf"`\.?{COMPOUND_NAME}", raw):
            return raw[1:]
    return None


def literal_file_path(node):
    if node is not None and node.tag == "symbol" and len(node) == 1 and node[0].tag == "file_symbol":
        raw = node[0].text or ""
        if re.fullmatch(r"`:[A-Za-z0-9._/]+", raw) and not raw.startswith("`://"):
            return raw[2:]
    return None


def is_functional(name, args):
    return ((name == "?" and len(args) in {4, 5, 6}) or (name == "!" and len(args) == 4)) and all(
        a is not None for a in args)


class Source:
    def __init__(self, data):
        self.data = data
        self.offsets = [0, *(m.end() for m in re.finditer(b"\n", data))]

    def text(self, node):
        if node is None:
            return ""
        return self.span(node, node)

    def span(self, first, last):
        start = self.offsets[int(first.attrib["srow"])] + int(first.attrib["scol"])
        end = self.offsets[int(last.attrib["erow"])] + int(last.attrib["ecol"])
        return self.data[start:end].decode("utf-8")


def local_names(source, body, params):
    if params is None:
        names = set(("x", "y", "z")[:implicit_arity(source, body)])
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


ITERATOR_WORDS = {"each", "peach", "prior", "over", "scan"}
DYNAMIC_PRIMITIVES = {"value", "get", "eval", "system"}
PASSIVE_LITERALS = {"number", "string", "symbol", "char", "number_list", "temporal", "symbol_list",
                    "byte_list", "temporal_list"}


def implicit_arity(source, body):
    # q implicitly binds x, then y and z when referenced. A template's column
    # expressions compile to parse trees. Its table expression is an argument.
    rank = 1
    pending = list(body) if body is not None else []
    while pending:
        node = pending.pop()
        if node.tag == "func_definition":
            continue
        if node.tag == "sql_expression":
            table = field(node, "table")
            if table is not None:
                pending.append(table)
            continue
        if node.tag == "variable":
            rank = max(rank, {"y": 2, "z": 3}.get(source.text(node), 1))
        pending.extend(node)
    return rank


def literal_arity(source, fn):
    formals = field(fn, "parameters")
    return len(parts(formals)) if formals is not None else implicit_arity(source, field(fn, "body"))


def iterator_application(source, node, bound):
    """Return an applied iterator, its operand, evaluated arguments and projection flag."""
    from .lineage import unparen
    fn = unparen(field(node, "function"))
    left, right = field(node, "parameter1"), field(node, "parameter2")
    params = field(node, "parameters")
    name = source.text(fn)
    if name in ITERATOR_WORDS and name not in bound:
        args = parts(params) if params is not None else [left, right]
        if len(args) != 2 or args[0] is None:
            return None
        operand, arguments = unparen(args[0]), args[1:]
    elif fn is not None and fn.tag == "infix_mod_func":
        name = source.text(field(fn, "modifier"))
        if name not in {"'", "':", "/", "\\", "/:", "\\:"}:
            return None
        operand = unparen(field(fn, "function"))
        arguments = parts(params) if params is not None else [arg for arg in (left, right) if arg is not None]
    elif (fn is not None and fn.tag == "func_definition" and left is not None and left.tag == "func_app"
          and params is None and right is None and field(left, "parameters") is None and field(left, "parameter2") is None):
        # The pinned grammar parses a literal followed by over/scan/prior as
        # lambda (over xs). Parenthesized or bracketed ordinary calls differ.
        name = source.text(field(left, "function"))
        if name not in {"over", "scan", "prior"} or name in bound or field(left, "parameter1") is None:
            return None
        operand, arguments = fn, [field(left, "parameter1")]
    else:
        return None
    projected = not arguments or any(arg is None for arg in arguments)
    if operand is not None and operand.tag == "func_definition":
        rank = literal_arity(source, operand)
        supplied = len(arguments)
        if name in {"each", "'"}:
            projected |= supplied < rank
        elif name in {"/:", "\\:"}:
            projected |= supplied < 2 or supplied < rank
        else:
            # Fold, scan and prior provide an accumulator/previous item.
            projected |= supplied + 1 < rank
    return name, operand, arguments, projected


class FunctionScan:
    def __init__(self, source, namespace, arities, bound, *, spans=False):
        self.source = source
        self.text = source.text
        self.namespace = namespace
        self.arities = arities
        self.spans = spans
        self.bound = bound
        self.facts = []

    def emit(self, node, kind, target, *, relative_symbol=False):
        fact = {"kind": kind, "target": target, "line": line(node), "column": int(node.attrib["scol"]) + 1}
        if self.spans or kind.startswith("unresolved-") or kind in {"application-candidate", "call-candidate", "iterator-application-candidate"}:
            fact.update(end_line=int(node.get("erow")) + 1, end_column=int(node.get("ecol")) + 1)
        if relative_symbol:
            fact["resolution"] = "invocation-namespace"
        self.facts.append(fact)

    def table_input(self, table, write, query, verb):
        from .disk_storage import handle_fact

        if (disk := handle_fact(self, verb, query, [table])) is not None:
            self.facts.append(disk)
            return None
        name = regular_symbol(table)
        if name is not None:
            self.emit(table, "write-table-by-name" if write else "read-table-name", name, relative_symbol=not name.startswith("."))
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
            if identifier(name) and name != "i" and name not in self.bound:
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

    def query_calls(self, node, *, template=True):
        # In a template, an input column can shadow a local or global in
        # operator position. A named source candidate needs that qualification.
        pending = list(node)
        table = field(node, "table") if template else None
        while pending:
            item = pending.pop()
            if item is table and item.tag in {"func_app", "parenthesis_exp", "sql_expression"}:
                # The source table is evaluated before qSQL resolves the names
                # in its result, grouping and filter expressions.
                self.visit(item)
                continue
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
                    elif (template and field(item, "parameters") is not None and identifier(name)
                          and (name not in COMMON_PRIMITIVES or name in self.bound or qualify(self.namespace, name) in self.arities)):
                        target = qualify(self.namespace, name)
                        if name in self.bound:
                            self.emit(fn, "unresolved-apply-or-index", name)
                        elif target in self.arities:
                            inputs = parts(field(item, "parameters"))
                            rank = self.arities[target]
                            partial = any(arg is None for arg in inputs) or (rank is not None and 0 < len(inputs) < rank)
                            self.emit(fn, "projection-candidate" if partial else "application-candidate", target)
                        else:
                            self.emit(fn, "unresolved-qsql-operator", name)
                        self.facts[-1]["resolution"] = "qsql-column-or-binding"
                        if target in self.arities and name not in self.bound:
                            self.emit(fn, "unresolved-qsql-operator", name)
                            self.facts[-1]["resolution"] = "qsql-column-or-binding"
            pending.extend(item)

    def template(self, node):
        from .lineage import QueryScan, children
        verb = self.text(node).split(maxsplit=1)[0].split("[", 1)[0]
        table = field(node, "table")
        if table is None or verb not in {"select", "exec", "update", "delete"}:
            self.emit(node, "unresolved-qsql", self.text(node))
            return
        scan = QueryScan(self.source, self.namespace, "", self.bound)
        scan.template(node, {"kind": "intermediate", "name": ""})
        projection = scan.records[0]
        if projection["effect"] == "version-dependent-invalid-query":
            self.emit(node, "unresolved-qsql", self.text(node))
            return
        self.query_calls(node)
        name = self.table_input(table, verb in {"update", "delete"}, node, verb)
        from .dotted_columns import reference_facts
        self.facts.extend(reference_facts(projection, name))
        if name is None:
            return
        columns = field(node, "columns")
        outputs = [c for c in projection["columns"] if c["role"] in {"value", "drop"}]
        for col, result in zip(children(columns), outputs):
            lhs, rhs = field(col, "parameter1"), field(col, "parameter2")
            is_alias = self.text(field(col, "function")) == ":" and lhs is not None and lhs.tag == "variable"
            output = result["output"]
            if verb in {"update", "delete"} and output is not None:
                self.emit(lhs if is_alias else col, "write-column-by-name", f"{name}.{output}",
                          relative_symbol=regular_symbol(table) is not None and not name.startswith("."))
                if verb == "delete":
                    continue
            if is_alias and rhs is not None:
                if (verb in {"select", "exec"} and output is not None and rhs.tag == "variable"
                        and identifier(self.text(rhs)) and self.text(rhs) != "i" and self.text(rhs) not in self.bound):
                    self.emit(col, "column-map-candidate", f"{name}.{self.text(rhs)} -> result.{output}")
                self.column_inputs(rhs, "read-column-name", name)
            else:
                self.column_inputs(col, "read-column-name", name)
        for key, kind in (("conditions", "filter-column-name"), ("keys", "group-column-name")):
            group = field(node, key)
            if group is not None:
                self.column_inputs(group, kind, name)

    def functional(self, node, name, args):
        from .lineage import QueryScan

        write = name == "!"
        table, _, _, columns = args[:4]
        scan = QueryScan(self.source, self.namespace, "", self.bound)
        scan.functional(node, name, args, {"kind": "intermediate", "name": ""})
        row, = scan.records
        if "write_spec_argument" in row:
            issue = args[row["write_spec_argument"] - 1]
            kind = {"invalid-write-specification": "invalid-functional-write",
                    "empty-update-specification": "empty-functional-update",
                    "unresolved-write-specification": "unresolved-functional-write"}[row["effect"]]
            self.emit(issue, kind, self.text(issue))
            return
        target = self.table_input(table, write, node, "functional " + name)
        from .dotted_columns import reference_facts
        self.facts.extend(reference_facts(row, target))
        kinds = {"value": "read-column-name", "filter": "filter-column-name", "group": "group-column-name"}
        for col in row["columns"]:
            if target and write and col["output"] and col["role"] in {"value", "drop"}:
                self.emit(columns, "write-column-by-name", f"{target}.{col['output']}")
            if target and col["role"] in kinds:
                for source in col["inputs"]:
                    self.facts.append(dict(kind=kinds[col["role"]], target=source, line=col["line"], column=col["column"]))
            if (target and not write and col["role"] == "value" and col["output"] and
                    len(col["inputs"]) == 1 and col["expression"].startswith("`") and identifier(col["expression"][1:])):
                self.emit(columns, "column-map-candidate", f"{col['inputs'][0]} -> result.{col['output']}")
        if any(note.startswith(("Unresolved functional", "A delete requires")) for note in row["unknown"]):
            self.emit(columns, "unresolved-functional-columns", self.text(columns))

    def iterator(self, operator, operand, arguments, projected):
        if operand is None:
            return
        if operand.tag == "variable":
            raw = self.text(operand)
            target = qualify(self.namespace, raw)
            if raw in self.bound:
                self.emit(operand, "unresolved-apply-or-index", raw)
            elif raw in DYNAMIC_PRIMITIVES:
                if projected:
                    return
                self.emit(operand, "unresolved-" + raw, "; ".join(self.text(arg) for arg in arguments))
            elif target in self.arities or raw not in COMMON_PRIMITIVES:
                self.emit(operand, "projection-candidate" if projected else "iterator-application-candidate", target)
            else:
                return
            self.facts[-1]["iterator"] = operator
        elif operand.tag == "func_definition" and not projected:
            body = field(operand, "body")
            if body is not None:
                inner = FunctionScan(self.source, self.namespace, self.arities,
                                     local_names(self.source, body, field(operand, "parameters")), spans=self.spans)
                inner.visit(body)
                self.facts.extend(dict(f, enclosing_iterator=f.get("enclosing_iterator", operator),
                                       iterator_path=[operator, *f.get("iterator_path", [])]) for f in inner.facts)
        else:
            self.visit(operand)

    def complete_projection(self, inner, supplied, first_fact):
        """Fill the remaining slots of one directly applied, named bracket projection."""
        if first_fact == len(self.facts) or not supplied or any(arg is None for arg in supplied):
            return False
        fact = self.facts[first_fact]
        if fact["kind"] != "projection-candidate":
            return False
        from .lineage import unparen
        operator = unparen(field(inner, "function"))
        bracket = field(inner, "parameters")
        if operator is None or operator.tag != "variable" or bracket is None:
            return False
        if (fact["line"], fact["column"]) != (line(operator), int(operator.get("scol")) + 1):
            return False
        rank = self.arities.get(fact["target"])
        slots = parts(bracket)
        # An empty [] has a q-specific implicit argument. Oversupplied slots
        # can signal rank errors. Neither is evidence that this body executes.
        if not slots or rank is None or len(slots) > rank:
            return False
        if sum(arg is not None for arg in slots) + len(supplied) != rank:
            return False
        fact.update(kind="call-candidate", basis="immediately supplied projection",
                    end_line=int(operator.get("erow")) + 1, end_column=int(operator.get("ecol")) + 1)
        return True

    def application(self, node):
        from .lineage import unparen
        from .join_fields import ASOF, STANDARD_TERNARY
        from .disk_storage import READS, WRITES, handle_fact
        operator = field(node, "function")
        fn = unparen(operator)
        params = field(node, "parameters")
        left = field(node, "parameter1")
        right = field(node, "parameter2")
        name = self.text(fn)
        args = parts(params) if params is not None else []
        if params is not None and name.startswith(".Q."):
            from .eod import ROLES as eod_helpers, fact as eod_fact
            if name in eod_helpers:
                self.facts.append(eod_fact(self.source, fn, node, args))
        if name not in self.bound and name in ASOF | {"lj", "ljf"}:
            operands = args if params is not None else [arg for arg in (left, right) if arg is not None]
            arity = 3 if name in ASOF else 2
            if len(operands) == arity and all(arg is not None for arg in operands):
                table = unparen(operands[arity - 2])
                symbol = regular_symbol(table)
                if symbol:
                    self.emit(table, "version-dependent-join-write", symbol, relative_symbol=not symbol.startswith("."))
        iteration = iterator_application(self.source, node, self.bound)
        if iteration:
            op, operand, arguments, projected = iteration
            self.iterator(op, operand, arguments, projected)
            for arg in arguments:
                if arg is not None:
                    self.visit(arg)
            return
        if is_functional(name, args):
            self.query_calls(node, template=False)
            self.functional(node, name, args)
            return
        if name in {"+::", ",::"} and left is not None:
            binding = field(left, "function") if left.tag == "func_app" else left
            if binding is not None and binding.tag == "variable":
                self.emit(binding, "modify-binding-by-name", qualify(self.namespace, self.text(binding)))
                indices = field(left, "parameters")
                if indices is not None:
                    self.visit(indices)
                if right is not None:
                    self.visit(right)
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
            from .attribute_facts import value_attribute_fact
            attr = value_attribute_fact(self.source, args) if name == "@" else None
            root_key = regular_symbol(args[1]) if name == "@" and len(args) == 4 else None
            if (root_key and identifier(root_key) and self.text(args[0]) == "`."
                    and args[2].tag == "assignment_func" and self.text(args[2]) == ":"):
                self.emit(args[1], "replace-binding-by-name", root_key)
                self.facts[-1]["basis"] = "root-dictionary-amend"
            elif attr is not None:
                self.facts.append(attr)
            else:
                self.emit(fn, "unresolved-indirect-operation", self.text(args[0]))
        elif (name not in self.bound and (name in READS or name in WRITES)
              and (disk := handle_fact(self, name, node, args if params is not None else
                                       [x for x in (left, right) if x is not None])) is not None):
            self.facts.append(disk)
        elif name in {"system", ".q.system"} and name not in self.bound and qualify(self.namespace, name) not in self.arities:
            from .timers import system_literal
            operands = args if params is not None else [arg for arg in (left, right) if arg is not None]
            timer = system_literal(self.source, name, operands)
            if params is not None and any(arg is None for arg in operands):
                self.emit(fn, "projection-candidate", name)
            elif timer:
                self.facts.append(timer)
            else:
                self.emit(fn, "unresolved-system", self.text(left if params is None else params))
        elif name in DYNAMIC_PRIMITIVES and name not in self.bound:
            self.emit(fn, "unresolved-" + name, self.text(left if params is None else params))
        elif name in {"insert", "upsert", "set"} and name not in self.bound:
            dest = left if params is None else (args[0] if len(args) == 2 and all(a is not None for a in args) else None)
            if dest is not None:
                target = regular_symbol(dest)
                if target:
                    kind = "replace-binding-by-name" if name == "set" else "write-table-by-name"
                    self.emit(dest, kind, target, relative_symbol=not target.startswith("."))
                else:
                    self.emit(dest, "unresolved-update-target", self.text(dest))
        elif fn is not None and fn.tag == "variable" and name in STANDARD_TERNARY and name not in self.bound:
            operands = args if params is not None else [arg for arg in (left, right) if arg is not None]
            kind = ("invalid-join-arity" if len(operands) > 3 else "projection-candidate"
                    if len(operands) < 3 or any(arg is None for arg in operands) else "q-join-application")
            self.emit(fn, kind, name)
            self.facts[-1]["basis"] = "standard q join"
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
            handles = parts(handle) if handle is not None else [field(fn, "parameter1")]
            message = parts(left) if left is not None and left.tag == "list_definition" else []
            if (self.text(field(fn, "function")) == "neg" and "neg" not in self.bound and len(handles) == 1
                    and handles[0] is not None and message and regular_symbol(message[0])):
                self.emit(node, "possible-async-ipc", regular_symbol(message[0]))
                self.emit(fn, "unresolved-peer", self.text(handles[0]))
                if handles[0].tag == "variable" and self.text(handles[0]) not in self.bound:
                    self.facts[-1]["peer_binding"] = qualify(self.namespace, self.text(handles[0]))
                self.visit(fn)
            else:
                start = len(self.facts)
                self.visit(fn)
                supplied = args if params is not None else [left] if right is None else []
                if not self.complete_projection(fn, supplied, start):
                    self.emit(fn, "unresolved-computed-application", self.text(fn))
        for child in node:
            if child is not operator:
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
if do while abs all any asc attr avg avgs ceiling cols count cut deltas desc dev differ distinct enlist
exec exit fills first flip floor getenv group hopen hclose hsym key keys last lower max maxs md5 med meta
min mins neg not null parse prev prd rank ratios raze read0 read1 reverse rsum show sqrt
ssr string sum sums tables til type upper var where xbar
""".split())


def syntax_bytes(source, root, inspect=None, rename=None, *, statement=False):
    """Represent a concrete q tree without source coordinates or comment trivia."""
    size = 0
    def encode(node):
        nonlocal size
        tag = node.tag
        # A statement may be the last expression of one lambda and precede
        # another statement in its copy. Its internal operand roles still matter.
        role = "" if statement and node is root else node.get("field", "")
        if inspect is not None:
            inspect(node, role)
        if tag in {"variable", "symbol", "char", "string"} or (not len(node) and tag not in {"parameter_pass", "list_definition", "func_body"}):
            value = source.text(node)
            size += 1
            return [tag, role, rename.get(value, value) if rename and tag == "variable" else value]
        gaps = (node.text or "").split()
        result = [tag, role, *gaps]
        size += len(gaps)
        for child in node:
            if child.tag not in {"comment", "comment_block", "newline_extra"}:
                result.append(encode(child))
            gaps = (child.tail or "").split()
            result.extend(gaps)
            size += len(gaps)
        return result
    value = encode(root)
    return json.dumps(value, separators=(",", ":")).encode(), size


def syntax_encoding(source, root, inspect=None, rename=None):
    encoded, size = syntax_bytes(source, root, inspect, rename)
    return hashlib.sha256(encoded).hexdigest(), size


def fingerprints(source, rhs):
    """Also normalize formal parameters for closed arithmetic lambdas."""
    arithmetic = set("+ - * % & | < > = <= >= <> ~ div mod".split())
    allowed = {"func_body", "parameter_pass", "parenthesis_exp", "list_definition",
               "func_app", "builtin_infix_func", "variable", "semicolon", "number", "number_list"}
    params = field(rhs, "parameters")
    names = [source.text(p) for p in parts(params)] if params is not None else []
    rename = {name: i for i, name in enumerate(names)}
    eligible = rhs.tag == "func_definition" and params is not None and len(rename) == len(names) and all(identifier(n) for n in names)

    def inspect(node, role):
        nonlocal eligible
        if node is not rhs and node.tag not in allowed:
            eligible = False
        if node.tag == "variable" and (source.text(node) not in rename or role == "function"):
            eligible = False
        if node.tag == "func_app" and source.text(field(node, "function")) not in arithmetic:
            eligible = False
        if node.tag == "builtin_infix_func" and source.text(node) not in arithmetic:
            eligible = False

    shape, size = syntax_encoding(source, rhs, inspect)
    clone = syntax_encoding(source, rhs, rename=rename)[0] if eligible else None
    return dict(shape_digest=shape, clone_digest=clone, shape_size=size)


def named_callable(source, rhs, namespace=".", known_lambdas=None):
    """Recognize a lambda or a partial application with identifiable formal parameters."""
    if rhs.tag == "func_definition":
        return rhs, None
    fn, args = field(rhs, "function"), field(rhs, "parameters")
    if rhs.tag != "func_app" or fn is None or args is None:
        return None, None
    arguments = parts(args)
    origin = {}
    if fn.tag == "variable" and known_lambdas:
        raw = source.text(fn)
        if raw in COMMON_PRIMITIVES or raw in DYNAMIC_PRIMITIVES or raw in ITERATOR_WORDS:
            return None, None
        name = qualify(namespace, raw)
        target = known_lambdas.get(name)
        # q evaluates the arguments before selecting the target. A computed
        # argument can rebind that name while the projection is being formed.
        if target is None or any(arg is not None and arg.tag not in PASSIVE_LITERALS for arg in arguments):
            return None, None
        lhs, fn, lookup_namespace = target
        origin = dict(target=name, target_line=line(lhs), target_column=int(lhs.get("scol")) + 1,
                      target_namespace=lookup_namespace, target_syntax_sha256=syntax_encoding(source, fn)[0])
    if fn.tag != "func_definition":
        return None, None
    formals = field(fn, "parameters")
    if formals is None:
        return None, None
    names = [source.text(p) for p in parts(formals)]
    if not arguments or len(arguments) > len(names) or not all(identifier(n) for n in names):
        return None, None
    bound = {names[i]: source.text(arg) for i, arg in enumerate(arguments) if arg is not None}
    remaining = [name for name in names if name not in bound]
    if not remaining:
        return None, None
    return fn, dict(bound=bound, remaining=remaining, **origin)


def extract(data, root, *, initial_namespace="."):
    from .dependencies import scan_loads
    from .timers import command_text, timer_command, timer_handler
    from .guarded import collect as collect_guarded
    from .startup_facts import collect as collect_startup, view_expression, view_record
    from .schema_literals import literal_declaration
    from . import amend
    from .return_keys import source_records as return_key_records
    from .lineage import QueryScan, position

    source = Source(data)
    namespace = initial_namespace
    pending = []
    top_level = []
    timer_sites = []
    rebound_names = set()
    known_lambdas = {}
    table_literals = {}
    assignment_counts = Counter()
    conditional_inputs = []
    conditional_names = set()
    for statement in root:
        if statement.tag == "system_command":
            text = source.text(statement)
            entry = {"line": line(statement), "text": text}
            top_level.append(entry)
            command = source.text(field(statement, "command"))
            timing_form = None
            if command in {r"\t", r"\ts"}:
                entry["text"] = command_text(source, statement)
                timing_form, fact = timer_command(source, statement, entry["text"])
                if fact:
                    timer_sites.append(fact)
            if timing_form == "timing":
                from .disk_storage import timed_file_facts
                entry["startup_gaps"] = [dict(kind="unresolved-timed-expression", target=command, **position(statement))]
                from .lineage import timed_read_queries
                if reads := timed_read_queries(source, namespace, statement):
                    entry["timed_lineage"] = reads
                if file_facts := timed_file_facts(source, namespace, statement):
                    entry["timed_file_facts"] = file_facts
                # The timing command may evaluate its body repeatedly, including zero times.
                # A later path-and-name-only function hit cannot identify a timed replacement.
                for child in statement:
                    lhs = field(child, "parameter1")
                    if source.text(field(child, "function")) in {":", "::"} and lhs is not None and lhs.tag == "variable":
                        conditional_names.add(qualify(namespace, source.text(lhs)))
            if command == r"\d":
                match = re.fullmatch(rf"\\d\s+(\.|\.{COMPOUND_NAME})\s*", text)
                if match:
                    namespace = match[1]
                elif text.strip() != "\\d":
                    # It could change the namespace. Do not qualify following definitions speculatively.
                    return withheld(line(statement), "Unsupported namespace command; file definitions withheld.")
            else:
                known_lambdas.clear()
        elif statement.tag == "progn":
            lhs = view_expression(source, statement)
            if lhs is not None:
                name = source.text(lhs)  # Script views use the root namespace, including after \d.
                top_level.append(dict(view_record(source, statement, lhs), syntax_sha256=syntax_encoding(source, statement)[0]))
                known_lambdas.clear()
                rebound_names.add(name)
                continue
            for expr in statement:
                if expr.tag in {"semicolon", "comment", "comment_block", "newline_extra"}:
                    continue
                lhs, rhs = field(expr, "parameter1"), field(expr, "parameter2")
                assignment = (source.text(field(expr, "function")) in {":", "::"} and lhs is not None
                              and lhs.tag == "variable" and rhs is not None)
                name = qualify(namespace, source.text(lhs)) if assignment else None
                if assignment:
                    assignment_counts[name] += 1
                fn, projection = named_callable(source, rhs, namespace, known_lambdas) if assignment else (None, None)
                if assignment and rhs.tag == "func_definition":
                    known_lambdas[name] = (lhs, rhs, namespace)
                elif assignment and (rhs.tag in PASSIVE_LITERALS or projection and "target" in projection):
                    known_lambdas.pop(name, None)
                else:
                    # A load, mutable expression or projection initializer can
                    # replace any global. Resume at the next literal declaration.
                    known_lambdas.clear()
                if fn is not None:
                    if name == ".z.ts" and source.text(field(expr, "function")) == ":":
                        timer_sites.append(timer_handler(source, namespace, rhs))
                    pending.append((name, namespace, lhs, fn, rhs, projection, source.text(field(expr, "function"))))
                else:
                    entry = {"line": line(expr), "column": int(expr.get("scol")) + 1, "text": source.text(expr),
                             "syntax_sha256": syntax_encoding(source, expr)[0]}
                    if source.text(field(expr, "function")) == "if":
                        conditional_inputs.append((entry, expr, namespace))
                    if assignment:
                        rebound_names.add(name)
                        if rhs.tag in PASSIVE_LITERALS or rhs.tag == "table_definition":
                            entry["literal_binding"] = name
                        if rhs.tag == "table_definition":
                            entry["table_declaration"] = literal_declaration(source, name, rhs)
                            table_literals[name] = position(lhs)
                        if rhs.tag not in PASSIVE_LITERALS and rhs.tag != "table_definition":
                            entry.update(runtime_binding=name, **position(expr))
                            target, args = field(rhs, "function"), field(rhs, "parameters")
                            if (target is not None and target.tag == "variable" and args is not None
                                    and any(arg is None for arg in parts(args))):
                                entry["possible_projection_target"] = qualify(namespace, source.text(target))
                    if not assignment or rhs.tag not in PASSIVE_LITERALS or name == ".z.ts":
                        startup = collect_startup(source, namespace, expr)
                        if startup:
                            entry["startup_facts"] = startup
                    if sites := amend.scan(source, expr, namespace, set()):
                        entry["amend_sites"] = sites
                    queries = QueryScan(source, namespace, "<top level>", set(), top_scope=True).scan(expr)
                    if queries:
                        entry["lineage"] = queries
                    top_level.append(entry)
        elif statement.tag not in {"comment", "comment_block", "semicolon", "newline_extra", "shebang"}:
            known_lambdas.clear()
            top_level.append({"line": line(statement), "text": source.text(statement)})

    counts = Counter(item[0] for item in pending)
    arities = {}
    for name, _, _, fn, _, projection, _ in pending:
        if name in rebound_names:
            continue
        params = field(fn, "parameters")
        if counts[name] != 1 or params is None:
            arities[name] = None
        else:
            arities[name] = len(projection["remaining"]) if projection is not None else len(parts(params))
    for entry, expr, context in conditional_inputs:
        rows = collect_guarded(source, expr, context, arities)
        if rows:
            entry["guarded"] = rows
            conditional_names.update(r["name"] for r in rows)
    for name in conditional_names & arities.keys():
        arities[name] = None
    definitions = []
    from .clone_statements import MAX_FILE as clone_file_limit, capture as clone_statements
    clone_rows, clone_omissions, clone_budget = {}, [], clone_file_limit
    for name, namespace, lhs, fn, rhs, projection, assignment_operator in pending:
        body = field(fn, "body")
        facts = []
        lineage = []
        # A named projection stores the captured lambda. Its body has its own
        # source range on the target declaration, outside this assignment.
        if body is not None and not (projection and "target" in projection):
            bound = local_names(source, body, field(fn, "parameters"))
            scan = FunctionScan(source, namespace, arities, bound)
            scan.visit(body)
            from .call_path_guards import attach_guards
            attach_guards(source, body, scan.facts)
            # Keep the possible application as well. The declaration may have
            # been replaced before this function runs, including in another file.
            table_indexes = [dict(f, kind="index-table-binding", declaration=table_literals[f["target"]],
                                  condition="if the literal table remains bound at invocation")
                             for f in scan.facts if f["kind"] == "application-candidate"
                             and f["target"] in table_literals and assignment_counts[f["target"]] == 1]
            scan.facts.extend(table_indexes)
            facts = sorted(scan.facts, key=lambda f: (f["line"], f["column"], f["kind"], f["target"]))
            lineage = QueryScan(source, namespace, name, bound).scan(body)
        digest = hashlib.sha256(source.text(rhs).encode("utf-8")).hexdigest()
        definitions.append({"name": name, "line": line(lhs), "end_line": int(rhs.attrib["erow"]) + 1,
                            "column": int(lhs.attrib["scol"]) + 1, "end_column": int(rhs.attrib["ecol"]) + 1,
                            "source": source.span(lhs, rhs), "digest": digest, "assignment_operator": assignment_operator,
                            "facts": facts, "lineage": lineage,
                            **fingerprints(source, rhs)})
        if rhs.tag == "func_definition" and body is not None:
            if counts[name] == 1:
                segments, omitted = clone_statements(source, body, clone_budget)
                if omitted:
                    clone_omissions.append(name)
                elif segments:
                    clone_rows[name] = segments
                    clone_budget -= sum(map(len, segments))
            definitions[-1].update(return_key_records(source, namespace, fn, body, bound, facts))
            if sites := amend.scan(source, body, namespace, bound):
                definitions[-1]["amend_sites"] = sites
        if rhs.tag == "func_definition":
            definitions[-1]["lambda_location"] = dict(line=line(rhs), column=int(rhs.attrib["scol"]) + 1)
        if name in rebound_names:
            definitions[-1]["reassigned_in_file"] = True
        if name in conditional_names:
            definitions[-1]["conditionally_reassigned"] = True
        if projection is not None:
            definitions[-1]["projection"] = projection
            formals = parts(field(fn, "parameters"))
            construction = []
            for formal, arg in zip(formals, parts(field(rhs, "parameters"))):
                if arg is None:
                    continue
                scan = FunctionScan(source, namespace, arities, set(), spans=True)
                scan.visit(arg)
                inputs = QueryScan(source, namespace, name, set(), top_scope=True).scan(arg)
                construction.append(dict(parameter=source.text(formal), phase="projection-construction",
                                         expression=source.text(arg), facts=scan.facts, lineage=inputs, **position(arg)))
            definitions[-1]["construction_inputs"] = construction
    from .schema_analysis import extract_shapes
    from .join_fields import attach_join_shapes
    amend.declarations(definitions, top_level, assignment_counts, conditional_names)
    shapes = extract_shapes(source, root, initial_namespace)
    attach_join_shapes(definitions, top_level, shapes)
    from .dotted_columns import annotate_declarations
    annotate_declarations(definitions, top_level, shapes)
    return {"definitions": definitions, "diagnostics": [], "top_level": top_level, "timer_sites": timer_sites,
            "clone_statements": clone_rows, "clone_omissions": clone_omissions, "table_shapes": shapes,
            "load_sites": scan_loads(source, root), "withheld": False}


def withheld(at_line, message):
    return {"definitions": [], "diagnostics": [{"line": at_line, "message": message}], "top_level": [], "withheld": True}


def mask_script_comments(source):
    """Mask standalone q script comment blocks and trailing comments before lexing.

    A solitary delimiter starts at column zero. The upstream grammar can otherwise
    consume it as a continuation of the preceding expression. Keep line numbers
    and every live token's original UTF-8 byte column.
    """
    if not re.search(rb"(?m)^[/\\][ \t\r]*$", source):
        return source
    rows = source.split(b"\n")
    blocked = False
    trailing = False
    for i, row in enumerate(rows):
        marker = row.rstrip(b" \t\r")
        if trailing:
            rows[i] = b""
        elif blocked:
            rows[i] = b""
            if marker == b"\\":
                blocked = False
        elif marker in {b"/", b"\\"}:
            rows[i] = b""
            blocked = marker == b"/"
            trailing = not blocked
    return b"\n".join(rows)


def analyze_file(source: bytes, library: Path, *, extractor=extract) -> dict:
    """Analyze UTF-8 source bytes, retaining one-based line and UTF-8 byte columns."""
    from .script_text import prefix_message, read_q_text
    text, partial = read_q_text(source)
    if text is None:
        if b"\x00" in source:
            return withheld(1 + source.count(b"\n", 0, source.index(b"\x00")), "NUL byte in source; file definitions withheld.")
        try:
            source.decode("utf-8")
        except UnicodeDecodeError as exc:
            return withheld(1 + source.count(b"\n", 0, exc.start), "Invalid UTF-8 source; file definitions withheld.")
    if partial is None:
        return _analyze_text(source, library, extractor)
    result = _analyze_text(source[:partial["parsed_bytes"]], library, extractor)
    result["partial_source"] = partial
    result.setdefault("diagnostics", []).append(dict(line=partial["terminator_line"], message=prefix_message(partial)))
    return result


def analyze_batch(sources, library):
    """Parse clean files together; preserve the individual parser's recovery on any failure."""
    def individual():
        return [analyze_file(source, library) for source in sources]

    if len(sources) < 2:
        return individual()
    from .script_text import read_q_text
    for source in sources:
        text, partial = read_q_text(source)
        if text is None or partial:
            return individual()
    with tempfile.TemporaryDirectory(prefix="atlas-parse-") as tmp:
        paths = []
        for i, source in enumerate(sources):
            path = Path(tmp) / f"{i}.q"
            path.write_bytes(mask_script_comments(source))
            paths.append(str(path))
        proc = subprocess.run(["tree-sitter", "parse", "--lib-path", str(library.resolve()),
                               "--lang-name", "q", "--xml", *paths], capture_output=True)
    if proc.returncode:
        return individual()
    try:
        root = ET.fromstring(proc.stdout.lstrip())
        programs = [node.find("program") for node in root]
        if ([node.get("name") for node in root] != paths or
                any(program is None or program.find(".//ERROR") is not None for program in programs)):
            return individual()
        return [extract(source, program) for source, program in zip(sources, programs)]
    except (ET.ParseError, RecursionError):
        return individual()


def _analyze_text(source, library, extractor):
    # Some CLI versions materialize stdin at a shared predictable pathname.
    # A unique source file keeps concurrent indexes independent.
    with tempfile.TemporaryDirectory(prefix="atlas-parse-") as tmp:
        path = Path(tmp) / "source.q"
        path.write_bytes(mask_script_comments(source))
        proc = subprocess.run(["tree-sitter", "parse", "--lib-path", str(library.resolve()),
                               "--lang-name", "q", "--xml", str(path)], capture_output=True)
    if proc.returncode:
        # The CLI appends its first recovery location after XML (including MISSING anonymous tokens).
        summary = proc.stdout.rsplit(b"</sources>", 1)[-1]
        error = re.search(rb"\((ERROR|MISSING)[^\n]*?\[(\d+),\s*(\d+)\]", summary)
        if error:
            kind, row, col = error.groups()
            result = withheld(int(row) + 1, f"Grammar recovery ({kind.decode()}) at byte column {int(col)+1}; file definitions withheld.")
            # Independent, complete column-zero load commands before the first
            # recovery retain a usable anchor even in files using a test DSL.
            from .dependencies import prefix_loads
            xml = proc.stdout.partition(b"</sources>")[0] + b"</sources>"
            try:
                root = ET.fromstring(xml.lstrip()).find("./source/program")
                result["load_sites"] = prefix_loads(Source(source), root, int(row))
            except ET.ParseError:
                pass
            return result
        raise RuntimeError("Tree-sitter could not parse with the installed q grammar. Check the CLI and parser library.")
    try:
        root = ET.fromstring(proc.stdout.lstrip()).find("./source/program")
    except ET.ParseError:
        return withheld(1, "Source could not be represented by the parser's XML output; file definitions withheld.")
    if root is None:
        raise RuntimeError("Unexpected q grammar output. Rebuild the vendored parser.")
    try:
        return extractor(source, root)
    except RecursionError:
        return withheld(1, "Expression nesting exceeds the analyzer limit; file definitions withheld.")
