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
        columns.append(dict(name=source.text(lhs), role=role, ordinal=ordinal, syntax_sha256=syntax_encoding(source, node)[0],
                            **position(node)))

    ordinal = 0
    for child in children(literal):
        if child.tag == "table_keys":
            for keyed in children(child):
                ordinal += 1
                column(keyed, "key", ordinal)
        else:
            ordinal += 1
            column(child, "value", ordinal)
    return dict(name=name, syntax_sha256=syntax_encoding(source, literal)[0], columns=columns, **position(literal))
