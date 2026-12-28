"""The numbers that Word puts before a paragraph by itself: «第一章» of a heading is not in the text of the document."""

import re
from collections.abc import Callable
from dataclasses import dataclass

from lxml import etree

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_VALUE = f"{_W}val"
_DIGITS = "零一二三四五六七八九"
_ROMAN = ((1000, "m"), (900, "cm"), (500, "d"), (400, "cd"), (100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i"))
# A document that numbers more is damaged.
_LARGEST = 100_000


def chinese(number: int) -> str:
    """12 is 十二 and 105 is 一百零五."""
    if not 0 < number < 10_000:
        return str(number)
    text, lacking = "", False
    for unit, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
        digit = number // unit % 10
        if digit:
            text += ("零" if lacking and text else "") + _DIGITS[digit] + name
        lacking = not digit
    return text.removeprefix("一") if 10 <= number < 20 else text


def _roman(number: int) -> str:
    text = ""
    for value, name in _ROMAN:
        text, number = text + name * (number // value), number % value
    return text


def _letter(number: int) -> str:
    return chr(ord("a") + (number - 1) % 26) * ((number - 1) // 26 + 1)


def _circle(number: int) -> str:
    return chr(ord("①") + number - 1) if number <= 20 else str(number)


_KINDS: dict[str, Callable[[int], str]] = {
    "none": lambda number: "", "decimalZero": lambda number: f"{number:02}", "lowerRoman": _roman, "upperRoman": lambda number: _roman(number).upper(),
    "lowerLetter": _letter, "upperLetter": lambda number: _letter(number).upper(), "decimalEnclosedCircle": _circle, "decimalEnclosedCircleChinese": _circle,
    "ideographDigital": lambda number: "".join("〇" if digit == "0" else _DIGITS[int(digit)] for digit in str(number)),
    **dict.fromkeys(("chineseCounting", "chineseCountingThousand", "japaneseCounting", "taiwaneseCounting", "taiwaneseCountingThousand", "koreanCounting"), chinese)}


@dataclass
class _Level:
    start: int = 1
    kind: str = "decimal"
    text: str = ""
    after: str = " "
    style: str | None = None


def _number(node: etree._Element | None, otherwise: int = 0) -> int:
    value = node.get(_VALUE, "") if node is not None else ""
    return int(value) if re.fullmatch(r"[0-9]{1,9}", value) else otherwise


def _level(node: etree._Element) -> _Level:
    # A kind that only newer programs know stands in a choice of its own.
    kind, text, after, style = (node.find(f".//{_W}{name}") for name in ("numFmt", "lvlText", "suff", "pStyle"))
    return _Level(_number(node.find(f"{_W}start"), 1), kind.get(_VALUE, "decimal") if kind is not None else "decimal", text.get(_VALUE, "") if text is not None else "",
                  "" if after is not None and after.get(_VALUE) == "nothing" else " ", style.get(_VALUE) if style is not None else None)


class Numbers:
    """Counts the paragraphs of a document as Word does."""

    def __init__(self, numbering: etree._Element | None, styles: etree._Element | None) -> None:
        lists = {node.get(f"{_W}abstractNumId"): {_number_of(level): _level(level) for level in node.findall(f"{_W}lvl")}
                 for node in (numbering.findall(f"{_W}abstractNum") if numbering is not None else ())}
        # The list of a number, its levels and the numbers that it begins anew with.
        self.lists: dict[str, tuple[str, dict[int, _Level], dict[int, int]]] = {}
        for node in numbering.findall(f"{_W}num") if numbering is not None else ():
            named = node.find(f"{_W}abstractNumId")
            name = named.get(_VALUE, "") if named is not None else ""
            levels, anew = dict(lists.get(name, {})), {}
            for change in node.findall(f"{_W}lvlOverride"):
                if (own := change.find(f"{_W}lvl")) is not None:
                    levels[_number_of(change)] = _level(own)
                if (start := change.find(f"{_W}startOverride")) is not None:
                    anew[_number_of(change)] = _number(start, 1)
            self.lists[node.get(f"{_W}numId", "")] = name, levels, anew
        self.styles = {node.get(f"{_W}styleId"): node for node in (styles.findall(f"{_W}style") if styles is not None else ())}
        self.counts: dict[str, dict[int, int]] = {}
        self.begun: set[str] = set()
        self.usual = next((name for name, node in self.styles.items() if node.get(f"{_W}type") == "paragraph" and node.get(f"{_W}default") in ("1", "true")), None)

    def _place(self, paragraph: etree._Element) -> tuple[str, int] | None:
        """The number of the list and the level, which the paragraph has itself or takes from its style."""
        found, level = None, None
        own = paragraph.find(f"{_W}pPr/{_W}numPr")
        if own is not None:
            found, level = own.find(f"{_W}numId"), own.find(f"{_W}ilvl")
        named = paragraph.find(f"{_W}pPr/{_W}pStyle")
        style = named.get(_VALUE) if named is not None else self.usual
        first, seen = style, set()
        while found is None and style in self.styles and style not in seen:
            seen.add(style)
            node = self.styles[style]
            if (given := node.find(f"{_W}pPr/{_W}numPr")) is not None:
                found = given.find(f"{_W}numId")
                level = level if level is not None else given.find(f"{_W}ilvl")
            above = node.find(f"{_W}basedOn")
            style = above.get(_VALUE) if above is not None else None
        name = found.get(_VALUE, "") if found is not None else ""
        if name not in self.lists:
            return None
        if level is not None:
            return name, _number(level)
        return name, next((place for place, one in self.lists[name][1].items() if one.style is not None and one.style in (first, *seen)), 0)

    def level_of(self, paragraph: etree._Element) -> int:
        """1 for the outermost headings of the document and 0 for its text."""
        named = paragraph.find(f"{_W}pPr/{_W}pStyle")
        look, style = paragraph.find(f"{_W}pPr/{_W}outlineLvl"), named.get(_VALUE) if named is not None else None
        seen: set[str | None] = set()
        while look is None and style in self.styles and style not in seen:
            seen.add(style)
            node = self.styles[style]
            title = node.find(f"{_W}name")
            if title is not None and (found := re.fullmatch(r"(?:heading|标题)\s*([1-6])", title.get(_VALUE, ""), re.IGNORECASE)) is not None:
                return int(found[1])
            look, above = node.find(f"{_W}pPr/{_W}outlineLvl"), node.find(f"{_W}basedOn")
            style = above.get(_VALUE) if above is not None else None
        level = _number(look, 9)
        return level + 1 if level < 6 else 0

    def of(self, paragraph: etree._Element) -> str:
        """What Word prints before the paragraph, or an empty text. The marks of a list without numbers are left out."""
        if (place := self._place(paragraph)) is None:
            return ""
        number, level = place
        name, levels, anew = self.lists[number]
        counts = self.counts.setdefault(name, {})
        if number not in self.begun:
            self.begun.add(number)
            for changed in anew:
                counts.pop(changed, None)
        if (own := levels.get(level)) is None:
            return ""
        counts[level] = min(_LARGEST, counts[level] + 1 if level in counts else anew.get(level, own.start))
        for deeper in [other for other in counts if other > level]:
            del counts[deeper]
        if own.kind == "bullet" or "%" not in own.text:
            return ""

        def shown(match: re.Match[str]) -> str:
            above = int(match[1]) - 1
            one = levels.get(above, own)
            return _KINDS.get(one.kind, str)(max(1, counts.get(above, one.start)))

        return re.sub(r"%([1-9])", shown, own.text) + own.after


def _number_of(level: etree._Element) -> int:
    value = level.get(f"{_W}ilvl", "0")
    return int(value) if re.fullmatch(r"[0-9]{1,2}", value) else 0
