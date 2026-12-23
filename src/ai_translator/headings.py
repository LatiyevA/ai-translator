"""One form for the chapter headings of a book: chapters translated apart from each other word them differently."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from .numerals import NUMBER, _integer, _simplified
from .sentence_numbers import russian_numbers

_SOURCE = re.compile(rf"第({NUMBER})([章卷回节集部篇话幕])(?:\s*[:：.．、·—–-]+\s*|\s+|$)(.*)", re.DOTALL)
_TARGET = re.compile(r"([А-ЯЁ][а-яё]+) ([0-9]+|[а-яё]+(?: [а-яё]+){0,3})(?:(\.)|(?: ?([.:]) ?| ([—–-]) | )(\S.*))?")
_JOINTS = {".": ". ", ":": ": ", "—": " — ", "": " "}
# Fewer headings, or a second form half as common, say nothing about the form the book should have.
ENOUGH = 3


@dataclass(frozen=True)
class Heading:
    unit: str
    number: int
    word: str
    digits: bool
    written: str
    # The mark before the title, or after the number of a heading without a title.
    joint: str
    title: str
    # «Глава 5. „Ветер“» though the original has the title bare.
    quoted: bool
    # The heading as the translation has it.
    shown: str

    @property
    def form(self) -> tuple:
        return self.unit, bool(self.title), self.word, self.digits, self.joint

    def text(self) -> str:
        number = str(self.number) if self.digits else self.written
        title = self.title
        if self.joint in (".", ""):
            title = title[:1].upper() + title[1:]
        if self.quoted:
            title = f"«{title}»"
        return f"{self.word} {number}{_JOINTS[self.joint] if title else self.joint}{title}"


def parse_heading(source: str, translation: str) -> Heading | None:
    """«Глава 5. Ветер» for 第五章 风, or None when either text is not a plain numbered heading."""
    original = _SOURCE.fullmatch(_simplified(source).strip())
    found = _TARGET.fullmatch(translation.strip())
    if original is None or found is None or len(original[1]) > 12:
        return None
    number, title = _integer(original[1]), found[6] or ""
    digits = found[2].isdecimal()
    joint = found[3] or found[4] or found[5] or ""
    if bool(title) != bool(original[3].strip()) or not digits and title and not joint:
        # «Глава первая ветер»: where the number ends is a guess.
        return None
    if [value for value, _ in russian_numbers(found[2])] != [number]:
        return None
    bare = re.search("[《》“”「」『』]", source) is None
    quoted = bare and re.fullmatch("«[^«»]+»", title) is not None
    if quoted:
        title = title[1:-1]
    elif bare and re.search(r"[а-яё]{4}\.$", title) and not source.rstrip().endswith(("。", ".")):
        # A heading has no full stop at its end.
        title = title[:-1]
    return Heading(original[2], number, found[1], digits, found[2], "—" if joint in ("–", "-") else joint, title, quoted, translation.strip())


def uniform_headings(headings: list[Heading | None]) -> list[str | None]:
    """The text of every heading in the form that is by far the most common in the book; None where it stays as it is."""
    kinds: dict[tuple, Counter[tuple]] = {}
    for heading in headings:
        if heading is not None:
            kinds.setdefault(heading.form[:2], Counter())[heading.form] += 1
    quotes: dict[str, Counter[bool]] = defaultdict(Counter)
    for heading in headings:
        if heading is not None and heading.title and "«" not in heading.title:
            quotes[heading.unit][heading.quoted] += 1
    result: list[str | None] = []
    for heading in headings:
        if heading is None:
            result.append(None)
            continue
        forms = kinds[heading.form[:2]]
        (form, count), *others = forms.most_common(2)
        if count >= ENOUGH and not (others and others[0][1] * 2 > count):
            _, _, word, digits, joint = form
            # Digits are not spelled out: the ordinal would have to agree with the word.
            heading = replace(heading, word=word, digits=digits or heading.digits, joint=joint)
        # Titles that hold a quotation or are one in the original say nothing about the others.
        quoted, bare = quotes[heading.unit][True], quotes[heading.unit][False]
        if max(quoted, bare) >= ENOUGH and 2 * min(quoted, bare) <= max(quoted, bare) and "«" not in heading.title:
            heading = replace(heading, quoted=quoted > bare)
        text = heading.text()
        result.append(None if text == heading.shown else text)
    return result
