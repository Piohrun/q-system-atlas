"""Source-derived qSQL dependencies. Each claim keeps its operation and expression span."""
from html import escape
import json
import re
from pathlib import Path

from .join_fields import ASOF, STANDARD_TERNARY, candidate_lines
from .dotted_columns import lines as dotted_lines, query_candidates
from .qsql_names import output_label, template_fields
from .analyze import COMPOUND_NAME, applied_completely, field, identifier, is_functional, iterator_application, line, local_names, parts, projected_literal, qualify, regular_symbol, syntax_encoding

OPERATORS = frozenset("+ - * % & | < > = <= >= <> ~ ! div mod in within like wavg wsum xbar xprev".split())
UNARY = frozenset("abs avg count dev distinct first last max min neg null prd sqrt sum sums".split())
JOIN = frozenset("aj aj0 ajf ajf0 ej ij ijf lj ljf pj uj ujf asof".split())
TRIVIA = frozenset({"comment", "comment_block", "newline_extra", "semicolon"})
LITERALS = frozenset({"number", "temporal", "char", "string", "number_list", "temporal_list", "byte_list"})


def position(node):
    return dict(line=line(node), column=int(node.get("scol")) + 1,
                end_line=int(node.get("erow")) + 1, end_column=int(node.get("ecol")) + 1)


def children(node):
    return [child for child in node if child.tag not in TRIVIA] if node is not None else []


def unparen(node):
    while node is not None and node.tag == "parenthesis_exp" and len(children(node)) == 1:
        node = children(node)[0]
    return node


class QueryScan:
    def __init__(self, source, namespace, owner, bound, *, top_scope=False):
        self.source = source
        self.text = source.text
        self.namespace = namespace
        self.owner = owner
        self.bound = bound
        self.top_scope = top_scope
        self.records = []

    def dataset(self, node):
        from .analyze import literal_file_path

        node = unparen(node)
        if literal_file_path(node) is not None:
            return {"kind": "file-handle", "name": self.text(node)}
        literal = regular_symbol(node)
        if literal:
            table = {"kind": "named-table", "name": literal}
            if not literal.startswith("."):
                table["resolution"] = "invocation-namespace"
            return table
        expr = self.text(node)
        if node.tag == "variable":
            if expr in self.bound:
                return {"kind": "argument-or-local", "name": expr}
            return {"kind": "binding", "name": qualify(self.namespace, expr)}
        value = {"kind": "table-value" if node.tag == "table_definition" else "expression", "name": expr}
        if node.tag == "func_app":
            verb = self.text(field(node, "function"))
            if verb in JOIN:
                value["expression_site"] = position(node)
            elif verb in {"xcol", "xkey"}:
                left, right = field(node, "parameter1"), field(node, "parameter2")
                if left is not None and right is not None:
                    value["reshape"] = dict(operation=verb, columns=self.text(left), input=self.dataset(right))
        return value

    def record(self, node, operation, inputs, destination, write=False):
        table = inputs[0]
        effect = "read"
        if write:
            effect = {"named-table": "named-write", "table-value": "table-value"}.get(table["kind"], "binding-dependent")
            if effect == "named-write":
                destination = table.copy()
        row = dict(operation=operation, inputs=inputs, destination=destination, effect=effect,
                   syntax_sha256=syntax_encoding(self.source, node)[0],
                   columns=[], unknown=[], **position(node))
        if write and table["kind"] == "file-handle":
            row["effect"] = "unverified-file-query-write"
            row["destination"] = {"name": table["name"], "kind": "unverified-file-result"}
            self.note(row, "The query names a file handle. Whether this specification changes persistent bytes requires an independent reader.")
        elif write and effect == "binding-dependent" and operation not in {"insert", "upsert"}:
            row["unknown"].append("An update or delete through this input may receive a table value or a table-name symbol.")
        for item in inputs:
            if item.get("resolution") == "invocation-namespace":
                self.note(row, f'The unqualified table-name symbol `{item["name"]} resolves in the invocation namespace.')
        self.records.append(row)
        return row

    def note(self, row, text):
        if text not in row["unknown"]:
            row["unknown"].append(text)

    def read_expression(self, node, functional, table, row, references):
        """A bounded vocabulary prevents literal symbols and computed names becoming column claims."""
        node = unparen(node)
        tag, raw = node.tag, self.text(node)
        from .dotted_columns import reference
        name = regular_symbol(node) if functional else raw if tag == "variable" else None
        if name and "." in name and (ref := reference(name, table, position(node), self.bound)):
            references.append(ref)
            if ref["kind"] == "dotted-selector":
                self.note(row, f'Unresolved runtime lookup for {name}. Check the live input schema, type and linked-table metadata.')
            return []
        if functional and name:
            return [name]
        if functional and self.text(field(node, "function")) == "enlist":
            literal = field(node, "parameter1")
            if literal is not None and literal.tag in {"symbol", "symbol_list"}:
                return []
        if not functional and tag == "variable" and identifier(raw):
            if raw in self.bound:
                self.note(row, f"{raw} may resolve to an input column or the local binding. Its field lineage is unresolved.")
                return []
            if raw == "i":
                self.note(row, "i may denote q's virtual row index.")
                return []
            return [raw]
        if tag in LITERALS or (not functional and tag in {"symbol", "symbol_list"}):
            return []
        if functional and tag == "list_definition":
            items = children(node)
            if len(items) >= 2:
                head = regular_symbol(items[0]) or self.text(items[0])
                known = self.text(items[0]) in OPERATORS | UNARY
                absolute = head.startswith(".") and re.fullmatch(COMPOUND_NAME, head[1:])
                if known or absolute:
                    args = [col for arg in items[1:] for col in self.read_expression(arg, True, table, row, references)]
                    if absolute:
                        ref = reference(head, table, position(items[0]), self.bound, operator=True)
                        self.namespace_application(ref, args, row, references)
                        return []
                    return args
        if not functional and tag == "func_app":
            name = self.text(field(node, "function"))
            if name in OPERATORS | UNARY or (name.startswith(".") and re.fullmatch(COMPOUND_NAME, name[1:])):
                inputs = [arg for arg in (field(node, "parameter1"), field(node, "parameter2")) if arg is not None]
                params = field(node, "parameters")
                if params is not None:
                    inputs.extend(arg for arg in parts(params) if arg is not None)
                args = [col for arg in inputs for col in self.read_expression(arg, False, table, row, references)]
                if name.startswith("."):
                    ref = reference(name, table, position(field(node,"function")), self.bound, operator=True)
                    if params is not None and any(x is None for x in parts(params)):
                        ref["omitted_arguments"] = True
                    self.namespace_application(ref, args, row, references)
                    return []
                return args
        self.note(row, f"Unresolved {'functional ' if functional else ''}expression: {raw}")
        return []

    def namespace_application(self, ref, args, row, references):
        ref["argument_fields"] = list(dict.fromkeys(args))
        references.append(ref)
        self.note(row, "The returned field depends on the runtime namespace binding and its application or index semantics.")

    def column(self, row, node, output, role, functional=False, input_names=None):
        dataset = row["inputs"][0]
        references = []
        if role == "drop" and output is not None:
            # q removes the literal field name, including a dot, without a traversal.
            input_names = [output]
        if input_names is None:
            input_names = self.read_expression(node, functional, dataset, row, references)
        input_names = list(dict.fromkeys(input_names))
        # An expression result or supplied table is identifiable only in its local scope.
        if dataset["kind"] in {"binding", "named-table"}:
            inputs = [dataset["name"] + "." + n for n in input_names]
        else:
            inputs = []
            if input_names:
                self.note(row, ("The joined input needs live schema and match evidence for: " if "expression_site" in dataset
                                else "The source table for these fields is unresolved: ") + ", ".join(input_names))
        col = dict(output=output, role=role, inputs=list(dict.fromkeys(inputs)),
                   expression=self.text(node), syntax_sha256=syntax_encoding(self.source, node)[0], **position(node))
        if (dataset["kind"] in {"argument-or-local", "file-handle"} or "expression_site" in dataset) and input_names:
            col["candidate_fields"] = list(dict.fromkeys(input_names))
        if references:
            col["qsql_references"] = references
        row["columns"].append(col)

    def template(self, node, dest):
        table = field(node, "table")
        if table is None:
            return
        verb = (node.text or "").strip().split()[0]
        row = self.record(node, verb, [self.dataset(table)], dest, verb in {"update", "delete"})
        row["selection_sha256"] = [syntax_encoding(self.source, child)[0] for child in node
                                   if child.get("field") != "columns" and child.tag not in TRIVIA]
        limit = node.find("limit_expression")
        if limit is not None:
            self.note(row, "Limit or ordering affects the result: " + self.text(limit))
        template_fields(self, node, row, verb)
        if not children(field(node, "columns")) and verb in {"select", "exec", "delete"}:
            self.note(row, "Row operation or implicit columns. A schema is needed for field-by-field mapping.")

    def vector(self, node):
        """Decode literal vector/list construction, keeping each column expression together."""
        node = unparen(node)
        if node is None:
            return None
        if node.tag in {"symbol_list", "list_definition"}:
            return children(node)
        if self.text(field(node, "function")) == "enlist":
            arg = field(node, "parameter1")
            if arg is None and field(node, "parameters") is not None:
                args = parts(field(node, "parameters"))
                arg = args[0] if len(args) == 1 else None
            return [arg] if arg is not None else None
        return None

    def functional_dict(self, row, node, role):
        node = unparen(node)
        if self.text(field(node, "function")) == "!":
            keys = self.vector(field(node, "parameter1"))
            vals = self.vector(field(node, "parameter2"))
            if keys and vals and len(keys) == len(vals) and all(regular_symbol(k) for k in keys):
                for key, val in zip(keys, vals):
                    self.column(row, val, regular_symbol(key), role, True)
                return
        self.note(row, "Unresolved functional " + role + " dictionary: " + self.text(node))

    def empty_write_specification(self, group, projection):
        """Recognize verified literal forms without resolving runtime argument types."""
        def general_empty(node):
            node = unparen(node)
            return node is not None and node.tag == "list_definition" and self.text(node)[1:-1].strip() == ""

        def symbol_keyed_empty_dict(node):
            from .schema_literals import empty_type

            node = unparen(node)
            if self.text(field(node, "function")) != "!":
                return False
            keys, values = unparen(field(node, "parameter1")), unparen(field(node, "parameter2"))
            return (empty_type(self.source, keys)[0] == "symbol"
                    and (general_empty(values) or empty_type(self.source, values)[0] == "symbol"))

        if general_empty(projection):
            return "invalid-write-specification", 4, "The fourth argument is a literal empty general list. Row deletion requires an empty symbol vector."
        if general_empty(group):
            return "invalid-write-specification", 3, "The grouping argument is a literal empty general list. Functional update requires Boolean or dictionary grouping."
        spec = unparen(projection)
        if self.text(field(spec, "function")) == "!":
            keys, values = field(spec, "parameter1"), field(spec, "parameter2")
            if general_empty(keys) and general_empty(values):
                return "invalid-write-specification", 4, "The update dictionary has a literal empty general list of keys. Update column names require symbol keys."
            if symbol_keyed_empty_dict(spec):
                return "empty-update-specification", 4, "The update dictionary contains zero column assignments."
            if symbol_keyed_empty_dict(group):
                return "unresolved-write-specification", 3, "An empty symbol-keyed grouping dictionary with an update dictionary can raise rank. The write is unverified."
        return None

    def functional(self, node, name, args, dest):
        target, predicates, groups, projections = args[:4]
        empty_spec = self.empty_write_specification(groups, projections) if name == "!" else None
        operand = self.dataset(target)
        if empty_spec and empty_spec[0] == "invalid-write-specification":
            operand = {"kind": "invalid-write-operand", "name": operand["name"]}
            dest = {"kind": "invalid-result", "name": "<invalid functional !>"}
        elif empty_spec and empty_spec[0] == "empty-update-specification":
            dest = {"kind": "unmodified-result", "name": "<empty update>"}
        elif empty_spec:
            dest = {"kind": "unresolved-result", "name": "<unverified functional !>"}
        row = self.record(node, "functional " + name, [operand], dest, name == "!" and not empty_spec)
        row["selection_sha256"] = [syntax_encoding(self.source, arg)[0] for arg in (*args[:3], *args[4:])]
        if empty_spec:
            row["effect"], row["write_spec_argument"], reason = empty_spec
            self.note(row, reason)
            return
        if len(args) > 4:
            self.note(row, "Optional functional arguments can limit or order the result.")
        if self.text(predicates).strip() != "()":
            preds = self.vector(predicates)
            if preds is None:
                self.note(row, "Computed filter list: " + self.text(predicates))
            else:
                for pred in preds:
                    self.column(row, pred, None, "filter", True)
        if self.text(groups).strip() not in {"0b", "1b", "()"}:
            if name == "?" and regular_symbol(groups):
                self.column(row, groups, regular_symbol(groups), "group", True)
            else:
                self.functional_dict(row, groups, "group")
        names = self.vector(projections) if name == "!" else None
        if names and all(regular_symbol(n) for n in names):
            for key in names:
                self.column(row, key, regular_symbol(key), "drop", True)
        elif name == "!" and regular_symbol(projections):
            self.note(row, "A delete requires a symbol vector. Runtime argument type is unverified.")
        elif self.text(projections).strip() == "()":
            self.note(row, "Implicit or empty field selection. Schema is unavailable.")
        elif name == "?" and (regular_symbol(projections) or unparen(projections).tag == "list_definition"):
            self.column(row, projections, None, "value", True)
        else:
            self.functional_dict(row, projections, "value")

    def join(self, node, name, args, dest):
        if len(args) == 2 and name not in STANDARD_TERNARY:
            tables = args
            keys = []
        elif len(args) == 3 and name in STANDARD_TERNARY:
            tables = args[1:]
            keys = self.vector(args[0]) or [args[0]]
        else:
            return
        row = self.record(node, name, [self.dataset(t) for t in tables], dest)
        if name == "ej" and any(item["kind"] == "named-table" for item in row["inputs"]):
            for item in row["inputs"]:
                if item["kind"] == "named-table":
                    item["kind"] = "invalid-join-symbol"
            row.update(effect="invalid-join-input", destination=dict(kind="invalid-result", name="<invalid ej>"))
            self.note(row, "ej expects table values. A literal table-name symbol on either side raises a type error on q 4.1.")
            return
        if keys:
            row["literal_join_keys"] = all(regular_symbol(key) for key in keys)
        for index, key in enumerate(keys):
            col = regular_symbol(key)
            if not col:
                self.note(row, "Join keys are computed: " + self.text(args[0]))
                break
            inputs = [d["name"] + "." + col for d in row["inputs"] if d["kind"] in {"binding", "named-table"}]
            item = dict(output=None, role="join-key", field=col, inputs=inputs, expression=self.text(key), **position(key))
            if row["literal_join_keys"]:
                item["comparison"] = "as-of" if name in ASOF and index == len(keys)-1 else "equality"
                if item["comparison"] == "as-of":
                    item["result_time"] = ("matched time from the right, original left time without a match" if
                                           name in {"aj0", "ajf0"} else "boundary time from the left")
            row["columns"].append(item)
        self.note(row, "Input schemas and key metadata are needed to assign returned columns to join inputs.")
        if name in {"aj", "aj0", "ajf", "ajf0", "lj", "ljf", "pj"}:
            left = row["inputs"][0]
            if left["kind"] == "named-table":
                row["effect"] = "version-dependent-write"
                row["destination"] = left.copy()
                self.note(row, "q versions supporting this in-place join update the left named table.")
            elif left["kind"] in {"binding", "argument-or-local", "expression"}:
                self.note(row, "On q versions supporting in-place joins, the left argument's runtime type determines whether a named table is written.")

    def row_write(self, node, name, args, dest):
        target = self.dataset(args[0])
        file_target = target["kind"] == "file-handle"
        row = self.record(node, name, [target], target.copy() if file_target else dest, write=not file_target)
        payload = self.dataset(args[1])
        if payload["kind"] == "named-table":
            payload = {"name": self.text(args[1]), "kind": "literal"}
        row["inputs"].append(dict(payload, role="records"))
        if file_target:
            row["effect"] = "file-write-candidate"
            self.note(row, "A file handle can identify a table or another q object. Physical layout and write success require runtime evidence.")
        elif target["kind"] != "named-table" and name == "insert":
            row["effect"] = "unresolved-named-write"
            self.note(row, "insert can receive a named binding or file handle. The computed operand and success are unresolved.")
        elif target["kind"] in {"binding", "argument-or-local", "expression"}:
            self.note(row, "upsert may receive a table value, a named binding or a file handle.")
        self.note(row, "Record layout and the target schema are needed to map inserted fields.")

    def lambda_rows(self, fn, dest, *, scope=None, iterator=None):
        """Read the queries of a literal lambda that this expression applies, iterates or protects."""
        body = field(fn, "body")
        if body is None:
            return
        inner = QueryScan(self.source, self.namespace, self.owner, local_names(self.source, body, field(fn, "parameters")))
        for row in inner.scan(body, local_flows=False):
            if iterator is not None:
                row.setdefault("enclosing_iterator", iterator)
                row["iterator_path"] = [iterator, *row.get("iterator_path", [])]
                if row["destination"]["kind"] == "return":
                    row["destination"] = {"kind": "iterator-result", "name": self.owner}
            else:
                row.setdefault("lambda_scope", scope)
                if row["destination"]["kind"] == "return":
                    # The lambda's result is the value of the expression that applies it.
                    row["destination"] = dict(dest)
                if scope == "error-handler":
                    self.note(row, "Inside an error handler. It runs when the protected expression signals.")
                elif scope == "protected":
                    self.note(row, "Inside a protected evaluation.")
            self.records.append(row)

    def walk(self, node, dest):
        if node.tag == "func_definition":
            return
        if node.tag == "sql_expression":
            self.template(node, dest)
        elif node.tag == "func_app":
            fn = field(node, "function")
            name = self.text(fn)
            param = field(node, "parameters")
            left, right = field(node, "parameter1"), field(node, "parameter2")
            args = parts(param) if param is not None else [i for i in (left, right) if i is not None]
            if self.top_scope and name in {"if", "while", "do", "$"} and param is not None:
                from .startup_facts import conditional_paths, inactive
                paths = conditional_paths(self.source, name, args)
                if paths is not None:
                    for expression, guards, yields_result in paths:
                        if inactive(guards):
                            continue
                        start = len(self.records)
                        self.walk(expression, dest if yields_result else {"kind": "intermediate", "name": self.owner})
                        if guards:
                            for row in self.records[start:]:
                                row["guards"] = [*guards, *row.get("guards", [])]
                                for g in guards:
                                    self.note(row, f'Source guard at line {g["line"]} · {g["expression"]} ({g["branch"]}).')
                    return
            iteration = iterator_application(self.source, node, self.bound)
            if iteration:
                operator, operand, arguments, projected = iteration
                literal = None if projected or self.top_scope else projected_literal(self.source, operand)
                if operand is not None and operand.tag == "func_definition" and not projected:
                    self.lambda_rows(operand, dest, iterator=operator)
                elif literal is not None:
                    # {..}[ctx] each xs: the iterator completes the bracket projection.
                    self.lambda_rows(literal, dest, iterator=operator)
                    for arg in parts(field(operand, "parameters")):
                        if arg is not None:
                            self.walk(arg, {"kind": "intermediate", "name": self.owner})
                elif operand is not None and operand.tag != "func_definition":
                    self.walk(operand, {"kind": "intermediate", "name": self.owner})
                for arg in arguments:
                    if arg is not None:
                        self.walk(arg, {"kind": "intermediate", "name": self.owner})
                return
            literal = unparen(fn) if fn is not None and not self.top_scope else None
            if literal is not None and literal.tag == "func_definition":
                if applied_completely(self.source, literal, param, parts(param) if param is not None else [], left, right):
                    self.lambda_rows(literal, dest, scope="applied")
                for arg in args:
                    if arg is not None:
                        self.walk(arg, {"kind": "intermediate", "name": self.owner})
                return
            if (not self.top_scope and name in {"@", "."} and param is not None and len(args) == 3
                    and all(arg is not None for arg in args) and unparen(args[0]).tag == "func_definition"):
                # Protected evaluation: the lambda runs on the second argument, the third handles its error.
                self.lambda_rows(unparen(args[0]), dest, scope="protected")
                self.walk(args[1], {"kind": "intermediate", "name": self.owner})
                handler = unparen(args[2])
                if handler.tag == "func_definition":
                    self.lambda_rows(handler, dest, scope="error-handler")
                else:
                    self.walk(args[2], {"kind": "intermediate", "name": self.owner})
                return
            if param is not None and is_functional(name, args):
                self.functional(node, name, args, dest)
            elif name in JOIN and name not in self.bound and all(i is not None for i in args):
                self.join(node, name, args, dest)
            elif name in {"insert", "upsert"} and name not in self.bound and len(args) == 2 and all(i is not None for i in args):
                self.row_write(node, name, args, dest)
            elif fn is not None and fn.tag == "return" and left is not None:
                self.walk(left, {"kind": "return", "name": self.owner})
                return
            elif name in {":", "::"} and left is not None and left.tag == "variable" and right is not None:
                target = self.text(left)
                global_target = self.top_scope or target.startswith(".") or name == "::"
                self.walk(right, {"kind": "named-binding" if global_target else "local-binding",
                                  "name": qualify(self.namespace, target) if global_target else target})
                return
        if node.tag == "parenthesis_exp":
            for child in children(node):
                self.walk(child, dest)
        else:
            for child in children(node):
                out = node.tag == "func_body" and child.get("field") == "output"
                self.walk(child, {"kind": "return" if out else "intermediate", "name": self.owner})

    def scan(self, body, *, local_flows=True):
        if body is not None:
            self.walk(body, {"kind": "intermediate", "name": self.owner})
            if local_flows and not self.top_scope and body.tag == "func_body" and len(self.records) >= 2:
                from .local_lineage import link_local_selects
                link_local_selects(self, body)
        return self.records


def timed_read_queries(source, namespace, statement):
    from .disk_storage import timing_spec
    timing = timing_spec(source, statement)
    if timing is None or statement.find(".//sql_expression") is None:
        return []
    scan = QueryScan(source, namespace, "<top level>", set(), top_scope=True)
    for expression in statement:
        if expression.tag in {"func_app", "sql_expression", "parenthesis_exp"}:
            scan.walk(expression, dict(kind="intermediate", name="<timed expression>"))
    reads = []
    for op in scan.records:
        if op["operation"] in {"select", "exec"}:
            op.update(phase="timed-expression", timing=timing, destination=dict(kind="timed-expression", name="<timed query>"))
            scan.note(op, "Read expression inside a q timing command. Its execution count and stored result are unobserved.")
            reads.append(op)
    return reads


def collect_lineage(snapshot, target=None, direction=None):
    from .disk_storage import file_sites
    from .index import labels
    from .lineage_walk import walk

    operations = []
    contexts = list(snapshot.definitions.values())
    for definition in snapshot.definitions.values():
        for item in definition.get("construction_inputs", []):
            if item["lineage"]:
                contexts.append(dict(name="<top level>", path=definition["path"], processes=definition["processes"],
                                     lineage=[dict(op, phase=item["phase"], construction_of=definition["name"])
                                              for op in item["lineage"]]))
    for path, statements in snapshot.top_level.items():
        for stmt in statements:
            if stmt.get("view_lineage"):
                contexts.append(dict(name=stmt["lazy_view"], path=path, processes=labels(path, snapshot.config["processes"]),
                                     lineage=stmt["view_lineage"]))
            if stmt.get("timed_lineage"):
                contexts.append(dict(name="<top level>", path=path, processes=labels(path, snapshot.config["processes"]),
                                     lineage=stmt["timed_lineage"]))
            if "lineage" in stmt:
                contexts.append(dict(name="<top level>", path=path, processes=labels(path, snapshot.config["processes"]),
                                     lineage=stmt["lineage"]))
    matching = set()
    for d in contexts:
        for row in d.get("lineage", []):
            keys = {d["name"], row["destination"]["name"], *(i["name"] for i in row["inputs"])}
            if "construction_of" in row:
                keys.add(row["construction_of"])
            for group in row.get("declared_join_fields", {}).get("fields", []):
                keys.update(o["table"] + "." + o["field"] for o in group["origins"])
            for col in row["columns"]:
                keys.update(table + "." + name for table, name in query_candidates(col))
                keys.update(r["name"] for r in col.get("qsql_references", ()) if r["kind"].startswith("namespace"))
                keys.update(col["inputs"])
                for group in col.get("join_field_candidates", []):
                    keys.update(o["table"] + "." + o["field"] for o in group["origins"])
                if col["output"]:
                    keys.add(row["destination"]["name"] + "." + col["output"])
            if target is None or target in keys:
                matching.add(len(operations))
            operations.append(dict(row, function=d["name"], path=d["path"], processes=d["processes"]))
    from .index import source_coverage
    data = dict(schema_version=1, revision=snapshot.revision, analyzer=snapshot.analyzer, target=target,
                diagnostics=snapshot.diagnostics, source_coverage=source_coverage(snapshot), partial_sources=snapshot.partial_sources)
    if direction is not None:
        if not target or direction not in {"upstream", "downstream"}:
            raise ValueError("A lineage walk requires an exact target and an upstream or downstream direction.")
        data["trace"], traversed = walk(operations, target, direction)
        matching.update(traversed)
    data["operations"] = sorted((operations[i] for i in matching),
                                key=lambda r: (r["path"], r["line"], r["column"], r["function"]))
    from .amend import sites as amend_sites
    data["amend_sites"] = amend_sites(snapshot, target)
    data["file_sites"] = file_sites(snapshot, target)
    from .eod import sites as eod_sites
    data["eod_sites"] = eod_sites(snapshot, target)
    return data


def display_inputs(col, op):
    local_table = op["inputs"][0]["name"]
    local = [f"{local_table}.{name} (function-local)" for name in col.get("local_inputs", [])]
    file_fields = ([name + " (candidate field in file operand)" for name in col.get("candidate_fields", [])]
                   if op["inputs"][0]["kind"] == "file-handle" else [])
    return ", ".join([*col["inputs"], *local, *file_fields])


def render_lineage(data):
    from .evidence_svg import lineage_diagrams
    from .source_browser import citation
    from .disk_storage import render_sites
    from .render import safe_text

    def e(value):
        return escape(safe_text(value), quote=True)
    rows = []
    if trace := data.get("trace"):
        rows.append(f'<h2>{e(trace["direction"].capitalize())} from <code>{e(trace["seed"])}</code></h2>')
        rows.append('<p>Candidate dependencies share a declared process or source file. Multiple producers end a branch.</p>')
        if trace["hops"]:
            rows.append('<ol>')
            for hop in trace["hops"]:
                limit = ' · multiple producers' if hop["multiple_producers"] else ''
                rows.append(f'<li>{hop["depth"]} · <code>{e(hop["input"])}</code> → <code>{e(hop["output"])}</code> '
                            f'({e(hop["role"])}) · {e(hop["path"])}:{hop["line"]} · {e(hop["scope"])}{limit}</li>')
            rows.append('</ol>')
        else:
            rows.append('<p>No supported continuation from this target.</p>')
    rows.append(lineage_diagrams(data))
    for index, op in enumerate(data["operations"]):
        datasets = ", ".join(i["name"] + " (" + i["kind"] + ")" for i in op["inputs"])
        dest = op["destination"]
        rows.append(f'<details id="lineage-op-{index}"><summary><code>{e(op["function"])}</code> · {e(op["operation"])} · {e(op["path"])}:{op["line"]}</summary>')
        rows.append(f'<p>{e(datasets)} → {e(dest["kind"])} <code>{e(dest["name"])}</code> · {e(op["effect"])}</p>')
        rows.append('<p>Source · ' + citation("head", op["path"], op["line"],
                    f'{op["path"]}:{op["line"]}:{op["column"]}', column=op["column"]) + '</p>')
        if op.get("phase") == "view-evaluation":
            rows.append("<p>When q evaluates the view <code>" + e(op["view"]) + "</code>.</p>")
        if op.get("construction_of"):
            rows.append("<p>While constructing <code>" + e(op["construction_of"]) + "</code> at startup.</p>")
        if op.get("iterator_path"):
            rows.append('<p>Inside iterator <code>' + e(" → ".join(op["iterator_path"])) + '</code></p>')
        if op["columns"]:
            rows.append('<table><thead><tr><th>Output</th><th>Role</th><th>Source candidates</th><th>Expression</th></tr></thead><tbody>')
            for pos, c in enumerate(op["columns"]):
                expression = citation("head", op["path"], c["line"], c["expression"], column=c["column"])
                rows.append(f'<tr id="lineage-op-{index}-col-{pos}"><td>{e(output_label(c) or "—")}</td><td>{e(c["role"])}</td><td>{e(display_inputs(c, op) or "—")}</td><td><code>{expression}</code></td></tr>')
            rows.append("</tbody></table>")
        for description in [*candidate_lines(op), *dotted_lines(op)]:
            rows.append(f'<p>{e(description)}</p>')
        for reason in op["unknown"]:
            rows.append(f'<p>{e(reason)}</p>')
        rows.append("</details>")
    from .lookup_observations import render as render_lookups
    from .amend import render as render_amend
    rows.append(render_amend(data.get("amend_sites", [])))
    from .eod_view import lineage_section
    rows.append(lineage_section(data))
    rows.append(render_sites(data.get("file_sites", [])))
    rows.append(render_lookups(data.get("lookup_observations", [])))
    return "".join(rows) or "<p>No matching operations were recognized at this revision.</p>"


def render_lineage_document(data):
    from .evidence_svg import STYLE
    from .render import safe_text

    revision = escape(safe_text(data["revision"]))
    diagnostics = "".join(f'<li>{escape(safe_text(d["path"]))}:{d["line"]} · {escape(safe_text(d["message"]))}</li>'
                          for d in data["diagnostics"])
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>q data lineage</title><style>body{font:1rem/1.5 system-ui,sans-serif;max-width:70rem;margin:2rem auto;padding:0 1rem}'
            'details{border-top:1px solid #aaa;padding:.6rem 0}summary{cursor:pointer}code{overflow-wrap:anywhere}td,th{padding:.35rem;text-align:left}'
            'table{border-collapse:collapse}th{border-bottom:1px solid #666}details:target,tr:target{outline:2px solid #82712d}' + STYLE + '</style><main><h1>q data lineage</h1>'
            f'<p>Revision <code>{revision}</code> · {len(data["operations"])} matching query operations · {len(data.get("amend_sites", []))} amend or indexed assignment sites</p>'
            + render_lineage(data) + (f'<h2>Source diagnostics</h2><ul>{diagnostics}</ul>' if diagnostics else '') + '</main></html>')


def run(args):
    from .cli import write_file
    from .workspace import snapshot
    from .render import safe_text
    from .repository import AtlasError

    if args.direction and not args.target:
        raise AtlasError("--direction requires a dataset or column target.")
    if args.html and args.cache and args.html.resolve() == args.cache.resolve():
        raise AtlasError("Use different files for the HTML output and parse cache.")
    paths = getattr(args, "lookup_observation", [])
    eod_paths = getattr(args, "eod_observation", [])
    if any(path.resolve() in {p.resolve() for p in (args.cache, args.html) if p} for path in [*paths,*eod_paths]):
        raise AtlasError("Use different files for observation inputs, HTML output and parse cache.")
    snap = snapshot(args.repo, args.ref, getattr(args, "cache", None))
    data = collect_lineage(snap, args.target, args.direction)
    if paths:
        from .lookup_observations import reports
        data["lookup_observations"] = reports(paths, snap, args.target)
    if eod_paths:
        from .eod_observation import reports as eod_reports
        from .eod_view import subset
        data["eod_observations"] = subset(eod_reports(eod_paths, snap), data["eod_sites"], args.target)
    if args.html:
        write_file(args.html, render_lineage_document(data))
    if args.format == "json":
        print(json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False))
    elif args.format == "html":
        print(render_lineage_document(data))
    else:
        print(safe_text("Lineage at " + data["revision"][:12]))
        if trace := data.get("trace"):
            print(safe_text(trace["direction"].capitalize() + " candidates from " + trace["seed"]))
            for hop in trace["hops"]:
                limit = " · multiple producers" if hop["multiple_producers"] else ""
                print(safe_text(f'{hop["depth"]}  {hop["input"]} → {hop["output"]} ({hop["role"]})  '
                                f'{hop["path"]}:{hop["line"]} [{hop["scope"]}]{limit}'))
            if not trace["hops"]:
                print("No supported continuation from this target.")
        for op in data["operations"]:
            inputs = ", ".join(i["name"] for i in op["inputs"])
            dest = op["destination"]
            print(safe_text(f'{op["path"]}:{op["line"]}  {op["function"]}  {op["operation"]}  {inputs} → {dest["kind"]} {dest["name"]} ({op["effect"]})'))
            if op.get("phase") == "view-evaluation":
                print(safe_text("  When q evaluates the view " + op["view"]))
            if op.get("construction_of"):
                print(safe_text("  While constructing " + op["construction_of"] + " at startup"))
            if op.get("iterator_path"):
                print(safe_text("  Inside iterator " + " → ".join(op["iterator_path"])))
            for c in op["columns"]:
                print(safe_text(f'  {c["role"]}  {output_label(c) or "rows"} ← {display_inputs(c, op) or "see expression"}  [{c["expression"]}]'))
            for description in [*candidate_lines(op), *dotted_lines(op)]:
                print(safe_text("  " + description))
            for reason in op["unknown"]:
                print(safe_text("  " + reason))
        if data.get("lookup_observations"):
            from .lookup_observations import lines
            print("Foreign-key observations in q")
            for report in data["lookup_observations"]:
                for description in lines(report):
                    print(safe_text(description))
        from .disk_storage import SCOPE, summary
        if data["eod_sites"] or data.get("eod_observations"):
            from .eod_view import lines as eod_lines
            print("End-of-day persistence")
            for description in eod_lines(data):
                print(safe_text(description))
        if data["file_sites"]:
            print("File access in source")
            print(SCOPE)
            for site in data["file_sites"]:
                print(safe_text(summary(site)))
                if "layout_hint" in site:
                    print("  " + site["layout_hint"])
        if data["amend_sites"]:
            from .amend import SCOPE as amend_scope, summary as amend_summary
            print("Amend and indexed assignment")
            print(amend_scope)
            for s in data["amend_sites"]:
                print(safe_text(f'{s["path"]}:{s["line"]}:{s["column"]}  {s["function"]}  {amend_summary(s)}'))
        if not data["operations"] and not data["file_sites"] and not data["amend_sites"] and not any(r["windows"] for r in data.get("lookup_observations", [])):
            print("No matching operations were recognized at this revision.")
        for diagnostic in data["diagnostics"]:
            print(safe_text(f'{diagnostic["path"]}:{diagnostic["line"]}  {diagnostic["message"]}'))


def add_commands(sub):
    command = sub.add_parser("lineage", help="Trace query field inputs, filters, grouping and named writes.")
    command.add_argument("target", nargs="?", help="Exact dataset, column, file operand, destination or qualified function.")
    command.add_argument("--repo", type=Path, default=Path("."))
    command.add_argument("--ref", default="HEAD")
    command.add_argument("--direction", choices=("upstream", "downstream"), help="Follow source-supported candidates from the target.")
    command.add_argument("--format", choices=("text", "json", "html"), default="text")
    command.add_argument("--html", type=Path, metavar="FILE")
    command.add_argument("--lookup-observation", type=Path, action="append", default=[], metavar="CAPTURE",
                         help="Show separately recorded q foreign-key evidence for this revision. Repeat for more runs.")
    command.add_argument("--eod-observation", type=Path, action="append", default=[], metavar="CAPTURE",
                         help="Include a revision-bound partition directory capture.")
    command.set_defaults(action=run)
