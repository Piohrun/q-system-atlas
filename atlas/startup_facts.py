"""Source evidence at q script load time, including boundaries around branches, handlers and lazy views."""
from .analyze import FunctionScan, field, identifier, parts, qualify, regular_symbol, syntax_encoding
from .lineage import children, position


def view_expression(source, statement):
    """q recognizes a view when a bare name immediately followed by :: starts a script line."""
    if statement.tag != "progn":
        return None
    expr = next(iter(children(statement)), None)
    lhs, op = field(expr, "parameter1"), field(expr, "function")
    if (lhs is None or lhs.tag != "variable" or field(expr, "parameter2") is None
            or source.text(op) != "::" or not identifier(source.text(lhs))):
        return None
    if ((lhs.get("srow"), lhs.get("scol")) != (statement.get("srow"), statement.get("scol"))
            or lhs.get("srow") != op.get("srow") or lhs.get("ecol") != op.get("scol")):
        return None
    return lhs


def view_clauses(statement):
    expressions = children(statement)
    clauses = [field(expressions[0], "parameter2"), *expressions[1:]]
    last = next(n for n in reversed(statement) if n.tag not in {"comment", "comment_block", "newline_extra"})
    # In a view the final semicolon yields generic null, even if the previous expression made a table.
    return [(expr, i == len(clauses) - 1 and last.tag != "semicolon") for i, expr in enumerate(clauses)]


def guard(source, node, form, branch):
    expression = source.text(node)
    cond = dict(form=form, branch=branch, expression=expression[:256], truncated=len(expression) > 256,
                syntax_sha256=syntax_encoding(source, node)[0], **position(node))
    if node.tag == "number" and expression in {"0b", "1b"} and branch in {"false", "true"}:
        cond["literal_boolean"] = expression == "1b"
    if form == "do" and node.tag == "number" and expression in {"0", "0i", "0j"}:
        cond["zero_repetitions"] = True
    return cond


def inactive(guards):
    return any(g.get("zero_repetitions") or
               ("literal_boolean" in g and g["literal_boolean"] != (g["branch"] == "true")) for g in guards)



def conditional_paths(source, op, args):
    """Return (expression, required guards, yields result) for a complete q control form."""
    if any(arg is None for arg in args):
        return None
    if op in {"if", "while", "do"} and len(args) >= 2:
        check = guard(source, args[0], op, "positive count" if op == "do" else "true")
        return [(args[0], [], False), *((arm, [check], False) for arm in args[1:])]
    if op == "$" and len(args) >= 3 and len(args) % 2:
        result, previous = [], []
        for i in range(0, len(args) - 1, 2):
            predicate, arm = args[i:i + 2]
            location = guard(source, predicate, op, "true")
            result.extend([(predicate, previous, False), (arm, [*previous, location], True)])
            previous = [*previous, dict(location, branch="false")]
        return [*result, (args[-1], previous, True)]
    return None


class StartupScan(FunctionScan):
    scan_nested = False

    def __init__(self, source, namespace):
        super().__init__(source, namespace, {}, set(), spans=True)

    def visit(self, node):
        if node is None or node.tag == "func_definition":
            # Constructing or passing a function value does not execute its body.
            return
        if node.tag == "table_definition":
            for item in children(node):
                for column in children(item) if item.tag == "table_keys" else [item]:
                    initializer = field(column, "parameter2")
                    self.visit(column if initializer is None else initializer)
            return
        super().visit(node)

    def conditional(self, node, guards):
        if inactive(guards):
            self.emit(node, "inactive-startup-branch", self.text(node)[:256])
            self.facts[-1]["guards"] = guards
            return
        start = len(self.facts)
        self.visit(node)
        for fact in self.facts[start:]:
            fact["guards"] = [*guards, *fact.get("guards", [])]

    def application(self, node):
        fn, params = field(node, "function"), field(node, "parameters")
        op = self.text(fn)
        args = parts(params) if params is not None else []
        lhs, rhs = field(node, "parameter1"), field(node, "parameter2")
        if any(a is None for a in args):
            # Construction evaluates supplied arguments; it does not apply the projected operator.
            if op.startswith(".Q."):
                from .eod import ROLES, fact
                if op in ROLES:
                    self.facts.append(fact(self.source, fn, node, args))
            for arg in args:
                self.visit(arg)
            return
        paths = conditional_paths(self.source, op, args)
        if paths is not None:
            for part, guards, _ in paths:
                self.conditional(part, guards)
            return
        if op == ":" and lhs is not None and lhs.tag == "func_app":
            self.emit(lhs, "unresolved-indexed-assignment", self.text(lhs))
            self.visit(field(lhs, "parameters"))
            self.visit(rhs)
            return
        if op in {":", "::"} and lhs is not None and lhs.tag == "variable" and rhs is not None:
            # This is reached only for eager top-level expressions; line-leading views are separate.
            name = qualify(self.namespace, self.text(lhs))
            self.emit(lhs, "assign-result-binding", name)
            if name == ".z.ts" and op == ":":
                from .timers import timer_handler
                self.facts.append(timer_handler(self.source, self.namespace, rhs))
            self.visit(rhs)
            return
        if op == "getenv" and (arg := (args[0] if len(args) == 1 else lhs)) is not None:
            key = regular_symbol(arg)
            self.emit(arg, "environment-key-read" if key else "unresolved-environment-key", key or self.text(arg))
            self.visit(arg)
            return
        if op == "hopen" and (arg := (args[0] if len(args) == 1 else lhs)) is not None:
            self.emit(fn, "unresolved-handle-resource", self.text(arg))
            self.visit(arg)
            return
        if op in {"@", "."} and len(args) == 3 and args[2].tag == "func_definition" and (
                args[0].tag == "func_definition" or self.text(args[0]) in {"value", "get"}):
            self.emit(args[2], "unresolved-trap-handler", self.text(args[2]))
        if fn is not None and fn.tag == "func_definition":
            self.emit(fn, "unresolved-literal-application", self.text(fn))
        super().application(node)


def collect(source, namespace, expression):
    scan = StartupScan(source, namespace)
    scan.visit(expression)
    return sorted(scan.facts, key=lambda f: (f["line"], f["column"], f["kind"], f["target"]))


def view_record(source, statement, lhs):
    from .lineage import QueryScan

    name = source.text(lhs)
    facts = []
    query = QueryScan(source, ".", name, set(), top_scope=True)
    for expr, yields_result in view_clauses(statement):
        facts.extend(dict(f, phase="view-evaluation", view=name) for f in collect(source, ".", expr))
        destination = "view-result" if yields_result else "intermediate"
        query.walk(expr, {"kind": destination, "name": name})
    return dict(text=source.text(statement), lazy_view=name, runtime_binding=name, **position(statement),
                startup_gaps=[dict(kind="unresolved-view-evaluation", target=name, **position(statement))],
                view_facts=facts, view_lineage=[dict(op, phase="view-evaluation", view=name) for op in query.records])


def sites(snapshot):
    """Resolve possible startup callees within the same process. File order still requires runtime evidence."""
    from .index import APPLICATION_KINDS, application_gap, candidate_definitions, labels
    from .timers import with_candidates

    for path, statements in sorted(snapshot.top_level.items()):
        caller = dict(processes=labels(path, snapshot.config.get("processes", {})))
        for fact in snapshot.timer_sites.get(path, []):
            yield path, with_candidates(snapshot, path, fact)
        for entry in statements:
            for f in [*entry.get("startup_facts", []), *entry.get("startup_gaps", []), *entry.get("view_facts", [])]:
                if f["kind"] in APPLICATION_KINDS:
                    candidates = candidate_definitions(snapshot, caller, f["target"])
                    if not candidates:
                        yield path, application_gap(snapshot, f)
                    f = dict(f, candidates=[dict(name=d["name"], path=d["path"], line=d["line"]) for d in candidates])
                yield path, with_candidates(snapshot, path, f)
