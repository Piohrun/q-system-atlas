"""Named columns and source positions in a directly assigned q table literal."""
from .analyze import field, identifier, syntax_encoding
from .lineage import children, position


def literal_declaration(source, name, literal):
    columns = []
    def column(node, role, ordinal):
        lhs = node if node.tag == "variable" else field(node, "parameter1")
        if lhs is None or lhs.tag != "variable" or not identifier(source.text(lhs)):
            return
        if node is not lhs and source.text(field(node, "function")) != ":":
            return
        rhs = field(node, "parameter2")
        typ, attr = empty_type(source, rhs)
        code = 0 if typ == "general list" else TYPE_CODES[typ][0] if typ in TYPE_CODES else None
        initializer = source.text(rhs) if rhs is not None else source.text(lhs)
        columns.append(dict(name=source.text(lhs), role=role, ordinal=ordinal, q_type=typ, q_type_code=code,
                            attribute=attr, initializer=initializer[:400], truncated=len(initializer) > 400,
                            syntax_sha256=syntax_encoding(source, node)[0], **position(node)))

    ordinal = 0
    for child in children(literal):
        if child.tag == "table_keys":
            for keyed in children(child):
                ordinal += 1
                column(keyed, "key", ordinal)
        else:
            ordinal += 1
            column(child, "value", ordinal)
    return dict(name=name, syntax_sha256=syntax_encoding(source, literal)[0], columns=columns, complete_columns=len(columns) == ordinal, **position(literal))


# Only cast targets with a fixed built-in type and known flat input are classified.
# Enum domains, grouped lists, functions and data-dependent expressions remain unknown.
TYPE_CODES = {"boolean": (1, "b"), "guid": (2, "g"), "byte": (4, "x"), "short": (5, "h"),
              "int": (6, "i"), "long": (7, "j"), "real": (8, "e"), "float": (9, "f"),
              "char": (10, "c"), "symbol": (11, "s"), "timestamp": (12, "p"), "month": (13, "m"),
              "date": (14, "d"), "datetime": (15, "z"), "timespan": (16, "n"), "minute": (17, "u"),
              "second": (18, "v"), "time": (19, "t")}
BY_LETTER = {letter: name for name, (_, letter) in TYPE_CODES.items()}


def empty_type(source, node):
    """Recognize conventional empty q vectors, retaining the declared attribute separately."""
    if node is None:
        return None, None
    if node.tag == "string" and source.text(node) == '""':
        return "char", None
    if node.tag == "list_definition" and not children(node):
        return "general list", None
    if node.tag != "func_app":
        return None, None
    op = source.text(field(node, "function"))
    lhs, rhs = field(node, "parameter1"), field(node, "parameter2")
    if lhs is None or rhs is None:
        return None, None
    left = source.text(lhs)
    if op == "#" and lhs.tag == "symbol" and left in {"`s", "`u", "`p", "`g"}:
        typ, _ = empty_type(source, rhs)
        return typ, left
    if op == "$" and rhs.tag == "list_definition" and not children(rhs):
        if lhs.tag == "symbol":
            name = left[1:] or "symbol"
        elif lhs.tag in {"char", "string"} and len(left) == 3 and left.startswith('"'):
            name = BY_LETTER.get(left[1])
        else:
            name = None
        return name if name in TYPE_CODES else None, None
    if op == "#" and left == "0":
        raw = source.text(rhs)
        if rhs.tag == "symbol":
            return "symbol", None
        if rhs.tag in {"char", "string"}:
            return "char", None
        if rhs.tag in {"number", "temporal"}:
            if raw == "0n":
                return "float", None
            if raw.startswith(("0N", "0W")) and len(raw) == 3:
                return BY_LETTER.get(raw[-1]), None
            if raw[-1:] in "bhijef" and raw[:-1].lstrip("-").isdigit():
                return BY_LETTER.get(raw[-1]), None
    return None, None
