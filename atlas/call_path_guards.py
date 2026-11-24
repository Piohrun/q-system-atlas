"""Retain known q branch conditions on source call and end-of-day sites."""
from collections import defaultdict


def attach_guards(source, body, facts):
    from .analyze import field, parts
    from .index import APPLICATION_KINDS
    from .startup_facts import conditional_paths, inactive
    pending = defaultdict(list)
    for fact in facts:
        if fact["kind"] in APPLICATION_KINDS or "eod" in fact:
            pending[fact["line"], fact["column"]].append(fact)
    if not pending:
        return
    def visit(node, guards):
        # Application facts from a named body exclude the bodies of nested lambda values.
        if node.tag == "func_definition":
            return
        if guards:
            for fact in pending.get((int(node.get("srow"))+1, int(node.get("scol"))+1), ()):
                if len(guards) >= len(fact.get("guards", ())):
                    fact["guards"] = guards
                    if inactive(guards):
                        if "eod" in fact:
                            fact["eod"]["inactive_branch"] = True
                        else:
                            fact["inactive_branch"] = True
        op = field(node, "function") if node.tag == "func_app" else None
        args = field(node, "parameters") if op is not None else None
        branches = conditional_paths(source, source.text(op), parts(args)) if args is not None else None
        if branches is not None:
            for child, conditions, _ in branches:
                visit(child, [*guards, *conditions])
            return
        for child in node:
            visit(child, guards)
    visit(body, [])
