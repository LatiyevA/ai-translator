"""The italics and the bold type of a finished book on its way to another format.

Marks stand in the lines of the book around what is emphasised, and each format turns them into its own elements.
"""

import re
from collections.abc import Iterable, Iterator, Mapping

from lxml import etree

from .markup import _name

# Characters for private use, which no book prints: the beginning and the end of either kind.
ITALIC, BOLD = ("\uf8f2", "\uf8f3"), ("\uf8f4", "\uf8f5")
MARKS = re.compile("[\uf8f2-\uf8f5]")
_BLANK = re.compile("(?:\uf8f2(\\s*)\uf8f3|\uf8f4(\\s*)\uf8f5)")
_TAGS = {"i": ITALIC, "em": ITALIC, "emphasis": ITALIC, "b": BOLD, "strong": BOLD}
_STYLED = {ITALIC: re.compile(r"(?<![\w-])font-style\s*:\s*(?:italic|oblique)|(?<![\w-])font\s*:[^;]*\b(?:italic|oblique)\b", re.IGNORECASE),
           BOLD: re.compile(r"(?<![\w-])font-weight\s*:\s*(?:bold|[6-9]00)|(?<![\w-])font\s*:[^;]*\bbold\b", re.IGNORECASE)}
_COMMENT, _RULE = re.compile(r"/\*.*?\*/", re.DOTALL), re.compile(r"([^{}]*)\{([^{}]*)\}")
_CLASS = re.compile(r"(?:p|div|span|em|i|b|strong)?\.([\w-]+)", re.IGNORECASE)
Kinds = tuple[tuple[str, str], ...]


def plain(text: str) -> str:
    return MARKS.sub("", text)


def classes_of(sheets: Iterable[str]) -> dict[str, Kinds]:
    """What the style sheets of the book make of a class: «.italic {font-style: italic}»."""
    found: dict[str, Kinds] = {}
    for sheet in sheets:
        for selectors, body in _RULE.findall(_COMMENT.sub("", sheet)):
            if kinds := tuple(kind for kind, pattern in _STYLED.items() if pattern.search(body)):
                for selector in selectors.split(","):
                    if match := _CLASS.fullmatch(selector.strip()):
                        found[match[1]] = tuple(dict.fromkeys((*found.get(match[1], ()), *kinds)))
    return found


def kinds_of(node: etree._Element, classes: Mapping[str, Kinds]) -> Kinds:
    """What the element adds to its text."""
    kinds = [_TAGS[name]] if (name := _name(node)) in _TAGS else []
    for one in node.get("class", "").split() if classes else ():
        kinds += classes.get(one, ())
    if style := node.get("style"):
        kinds += [kind for kind, pattern in _STYLED.items() if pattern.search(style)]
    return tuple(dict.fromkeys(kinds))


def whole(text: str) -> str:
    """The text without the marks that have nothing between them."""
    while (shorter := _BLANK.sub(lambda match: match[1] or match[2] or "", text)) != text:
        text = shorter
    return text


def runs(text: str) -> Iterator[tuple[str, bool, bool]]:
    """The text in parts, each with whether it is in italics and whether it is bold."""
    italic = bold = 0
    place = 0
    for mark in MARKS.finditer(text):
        if place < mark.start():
            yield text[place:mark.start()], italic > 0, bold > 0
        place = mark.end()
        italic = max(0, italic + {ITALIC[0]: 1, ITALIC[1]: -1}.get(mark[0], 0))
        bold = max(0, bold + {BOLD[0]: 1, BOLD[1]: -1}.get(mark[0], 0))
    if place < len(text):
        yield text[place:], italic > 0, bold > 0


def dress(node: etree._Element, italic: str, bold: str) -> None:
    """Turn the marks in the text of a paragraph into the elements ``italic`` and ``bold``."""
    if not node.text or MARKS.search(node.text) is None:
        return
    text, node.text = node.text, None
    last: etree._Element | None = None
    for part, slanted, heavy in runs(text):
        names = [name for name, wanted in ((bold, heavy), (italic, slanted)) if wanted]
        if not names:
            if last is None:
                node.text = (node.text or "") + part
            else:
                last.tail = (last.tail or "") + part
            continue
        inner = last = etree.SubElement(node, names[0])
        for name in names[1:]:
            inner = etree.SubElement(inner, name)
        inner.text = part


# A book that is mostly in italics or in bold type has it for the look of the page.
_MOSTLY = 0.5


def sparing(lines: list[str]) -> list[tuple[str, str]]:
    """The kinds of emphasis that most of the book has, which therefore emphasise nothing."""
    whole_length = slanted = heavy = 0
    for line in lines:
        for part, italic, bold in runs(line):
            whole_length += len(part)
            slanted += len(part) * italic
            heavy += len(part) * bold
    return [kind for kind, amount in ((ITALIC, slanted), (BOLD, heavy)) if amount > whole_length * _MOSTLY]
