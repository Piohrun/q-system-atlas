"""Recognize literal field-attribute amendments to a freshly produced q value."""
from .analyze import field, regular_symbol
from .lineage import position, unparen


ATTRIBUTES = {"g": "grouped", "p": "parted", "s": "sorted", "u": "unique"}


def value_attribute_fact(source, args):
    """Return a value-level candidate for @[fresh value;literal field;literal attribute#]."""
    if len(args) != 3 or any(arg is None for arg in args):
        return None
    operand, key, setter = map(unparen, args)
    if setter.tag != "infix_projection" or source.text(field(setter, "function")) != "#":
        return None
    code = regular_symbol(field(setter, "parameter1"))
    column = regular_symbol(key)
    if code not in ATTRIBUTES or column is None:
        return None

    # A general symbol or variable may identify an object by name at execution.
    # A table literal and a zero-take produce values; neither identifies a named
    # target. A zero-take can also produce a dictionary, so keep the field claim
    # conditional on successful application to the runtime value.
    count = field(operand, "parameter1")
    empty_take = (operand.tag == "func_app" and count is not None and count.tag == "number" and
                  source.text(count) == "0" and source.text(field(operand, "function")) == "#" and
                  field(operand, "parameter2") is not None)
    if operand.tag != "table_definition" and not empty_take:
        return None
    return dict(kind="value-attribute-candidate", target=f"{column} ({ATTRIBUTES[code]})",
                field=column, attribute=code, operand=source.text(operand), scope="value",
                **position(key))
