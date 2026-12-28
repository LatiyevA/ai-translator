"""The words that a site puts between those of the story for copies alone: a browser never shows them, so a reader never sees them."""

import re

from lxml import etree

from .markup import HAN, XML_ID, _name, remove_keeping_tail

_UNSEEN = re.compile(r"(?<![\w-])(?:display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?:\.0*)?(?:px|pt|em|rem|%)?\s*(?:[;!]|\Z))", re.IGNORECASE)
_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_RULE = re.compile(r"([^{}]*)\{([^{}]*)\}")
_CLASS = re.compile(r"(?:[a-z][a-z0-9]*)?\.([\w-]+)", re.IGNORECASE)
_KEPT = frozenset("h1 h2 h3 h4 h5 h6 nav img image svg audio video table".split())
_SHARE = 3


def _unseen_classes(root: etree._Element) -> set[str]:
    found: set[str] = set()
    for sheet in root.iter("{*}style"):
        # What is hidden on paper or in one kind of reader alone is seen in the others.
        css = re.sub(r"@media[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}", "", _COMMENT.sub("", "".join(sheet.itertext())))
        for selectors, body in _RULE.findall(css):
            if _UNSEEN.search(body.strip()):
                found.update(match[1] for selector in selectors.split(",") if (match := _CLASS.fullmatch(selector.strip())))
    return found


def drop_unseen(root: etree._Element) -> bool:
    """Take out the hidden words. Notes that open at a touch, hidden headings and a story that a script shows later all stay."""
    classes = _unseen_classes(root)
    hidden = [node for node in root.iter() if isinstance(node.tag, str) and _name(node) not in ("html", "body", "head") and (
        node.get("hidden") is not None and node.get("hidden") != "until-found" or _UNSEEN.search(node.get("style", "").strip()) is not None
        or classes and not classes.isdisjoint(node.get("class", "").split()))]
    if not hidden:
        return False
    whole, dropped = len(HAN.findall("".join(root.itertext()))), False
    for node in hidden:
        inside = list(node.iter())
        if any(_name(one) in _KEPT or one.get("id") or one.get(XML_ID) or one.get("name") for one in inside if isinstance(one.tag, str)) \
                or any(_name(parent) == "nav" for parent in node.iterancestors()):
            continue
        amount = len(HAN.findall("".join(node.itertext())))
        if amount * _SHARE < whole:
            remove_keeping_tail(node)
            dropped = True
    return dropped
