"""One attribute of a parsed HTML tag, as a string."""

from bs4 import Tag


def attr(tag: Tag, name: str) -> str:
    """bs4 types every attribute as a string or a list (class, rel and the
    other multi-valued ones come back as lists of words); this is the string,
    the words joined by spaces, or "" when the tag doesn't have it."""
    value = tag.get(name)
    if value is None:
        return ""
    return value if isinstance(value, str) else " ".join(value)
