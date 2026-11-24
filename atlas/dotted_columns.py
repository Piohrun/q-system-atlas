"""Represent qSQL dotted selectors, namespace operands and the evidence needed to resolve them."""
from collections import Counter
import re

from .analyze import COMPOUND_NAME


def reference(name, operand, span, bound=(), *, operator=False):
    if name.startswith(".") and re.fullmatch(COMPOUND_NAME, name[1:]):
        return dict(kind="namespace-application" if operator else "namespace-value", name=name, **span)
    if "." not in name or not re.fullmatch(COMPOUND_NAME, name):
        return None
    base, *suffix = name.split(".")
    record = dict(kind="dotted-selector", name=name, base=base, suffix=suffix,
                  operand=operand["name"], operand_kind=operand["kind"], **span)
    if operand.get("resolution"):
        record["operand_resolution"] = operand["resolution"]
    if base in bound:
        record["same_named_local"] = True
    return record


def source_fact(ref, role, table):
    span = {k:ref[k] for k in ("line","column","end_line","end_column") if k in ref}
    if ref["kind"] == "namespace-value":
        return dict(kind="qsql-namespace-value", target=ref["name"], **span)
    if ref["kind"] == "dotted-selector" and table:
        result = dict(kind="dotted-column-candidate", target=table+"."+ref["base"], selector=ref["name"],
                      suffix=ref["suffix"], role=role, basis="when input contains the base column", **span)
        if ref.get("operand_resolution"):
            result["resolution"] = ref["operand_resolution"]
        return result
    return None


def reference_facts(row, table):
    for col in row["columns"]:
        for ref in col.get("qsql_references", ()):
            if fact := source_fact(ref, col["role"], table):
                yield fact


def references_in(container):
    groups = [container.get(key, ()) for key in ("lineage", "view_lineage", "timed_lineage")]
    groups.extend(item["lineage"] for item in container.get("construction_inputs", ()))
    for operations in groups:
        for op in operations:
            for column in op["columns"]:
                yield from column.get("qsql_references", ())


def annotate_declarations(definitions, statements, shapes):
    from .join_fields import declared_shapes

    tables = {}
    for table, declaration in declared_shapes(shapes).items():
        fields = {f["name"]: f for f in declaration["columns"]}
        if len(fields) == len(declaration["columns"]):
            tables[table] = declaration, fields
    counts = Counter(d["name"] for d in definitions)
    functions = {d["name"]: d for d in definitions if counts[d["name"]] == 1
                 and not d.get("conditionally_reassigned") and not d.get("reassigned_in_file")}
    for container in [*definitions, *statements]:
        for ref in references_in(container):
            if ref["kind"] == "namespace-application" and ref["name"] in functions:
                function = functions[ref["name"]]
                ref["function_candidate"] = {k: function[k] for k in ("name", "line", "column", "digest", "shape_digest")}
            if (ref["kind"] != "dotted-selector" or ref["operand_kind"] not in {"binding", "named-table"}
                    or ref.get("operand_resolution") or ref["operand"] not in tables):
                continue
            declaration, fields = tables[ref["operand"]]
            base = fields.get(ref["base"])
            site = {k: declaration[k] for k in ("table", "line", "column", "syntax_sha256")}
            site["base_present"] = base is not None
            if base:
                site.update(field_line=base["line"], field_column=base["column"], field_role=base["role"])
                if base.get("q_type"):
                    site["declared_type"] = base["q_type"]
            ref["declaration"] = site


def explain(ref):
    if ref["kind"] == "namespace-application":
        args = ", ".join(ref.get("argument_fields", []))
        text = ref["name"] + " · namespace application or index" + (" · argument field candidates " + args if args else "")
        if f := ref.get("function_candidate"):
            text += f' · possible source function at line {f["line"]}'
        if ref.get("omitted_arguments"):
            text += " · omitted argument positions"
        return text
    if ref["kind"] == "namespace-value":
        return ref["name"] + " · namespace value"
    path = ".".join(ref["suffix"])
    s = (f'{ref["name"]} · if {ref["operand"]} contains {ref["base"]}, read that base field and resolve {path}. '
         'The runtime type or foreign-key/link metadata determines the traversal. An absent base can resolve outside the table or fail.')
    if d := ref.get("declaration"):
        status = "declares the base field" if d["base_present"] else "has no such base field"
        s += f' The table literal at line {d["line"]} {status}.'
        if d.get("declared_type"):
            s += f' Its declared type is {d["declared_type"]}.'
    if ref.get("same_named_local"):
        s += " A local has the same spelling. Its value alone does not establish this lookup."
    return s


def lines(op):
    for col in op["columns"]:
        for ref in col.get("qsql_references", ()):
            yield col["role"] + " · " + explain(ref)


def query_candidates(col, *, omit_declared_absences=False):
    for ref in col.get("qsql_references", ()):
        if ref["kind"] == "dotted-selector" and ref["operand_kind"] in {"binding","named-table"} and not ref.get("operand_resolution"):
            if not omit_declared_absences or ref.get("declaration",{}).get("base_present") is not False:
                yield ref["operand"], ref["base"]


def reference_identity(op):
    result = []
    for col in op["columns"]:
        for ref in col.get("qsql_references", ()):
            declaration = ref.get("declaration", {})
            result.append((col["role"], ref["kind"], ref["name"], ref.get("operand"),
                           tuple(ref.get("argument_fields", ())), declaration.get("base_present"),
                           declaration.get("declared_type"), declaration.get("field_role"),
                           ref.get("function_candidate", {}).get("shape_digest")))
    return tuple(result)
