"""Describe a specific source difference when the indexed sites justify it."""


def _short(text, limit):
    return text if isinstance(text, str) and 0 < len(text) <= limit and "\n" not in text else None


def source_detail(change, query_rows):
    """Return one source observation, with no inference about execution or unchanged code."""
    if change.get("status") == "uncertain":
        return None
    before = [q for row in query_rows for q in row.get("base", [])]
    after = [q for row in query_rows for q in row.get("head", [])]
    if len(before) == len(after) == 1:
        a, b = before[0], after[0]
        old = _short(a.get("source_excerpt"), 82)
        new = _short(b.get("source_excerpt"), 82)
        if (old and new and old != new and not a.get("source_truncated") and not b.get("source_truncated")
                and a["operation"] == b["operation"]):
            return f'The {a["operation"]} expression changed from “{old}” to “{new}”.'

    from .attribute_facts import ATTRIBUTES
    for direction in ("added", "removed"):
        for site in change.get(direction, []):
            if site["kind"] == "value-attribute-candidate" and site.get("attribute") in ATTRIBUTES:
                operand, field = _short(site.get("operand"), 50), _short(site.get("field"), 50)
                if operand and field:
                    return (f'The edit {direction} an expression that requests the {ATTRIBUTES[site["attribute"]]} '
                            f'attribute on the {field} field of {operand}.')
    return None
