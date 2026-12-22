"""One form for the chapter headings of a book: chapters translated apart from each other word them differently."""

import re
from collections import Counter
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

    @property
    def form(self) -> tuple:
        return self.unit, bool(self.title), self.word, self.digits, self.joint

    def text(self) -> str:
        number = str(self.number) if self.digits else self.written
        return f"{self.word} {number}{_JOINTS[self.joint] if self.title else self.joint}{self.title}"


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
    return Heading(original[2], number, found[1], digits, found[2], "—" if joint in ("–", "-") else joint, title)


def uniform_headings(headings: list[Heading | None]) -> list[str | None]:
    """The text of every heading in the form that is by far the most common in the book; None where it stays as it is."""
    kinds: dict[tuple, Counter[tuple]] = {}
    for heading in headings:
        if heading is not None:
            kinds.setdefault(heading.form[:2], Counter())[heading.form] += 1
    result: list[str | None] = []
    for heading in headings:
        if heading is None:
            result.append(None)
            continue
        forms = kinds[heading.form[:2]]
        (form, count), *others = forms.most_common(2)
        if form == heading.form or count < ENOUGH or others and others[0][1] * 2 > count:
            result.append(None)
            continue
        _, _, word, digits, joint = form
        if heading.digits and not digits:
            # Digits are not spelled out: the ordinal would have to agree with the word.
            digits = True
        title = heading.title
        if joint in (".", "") and heading.joint not in (".", ""):
            title = title[:1].upper() + title[1:]
        result.append(replace(heading, word=word, digits=digits, joint=joint, title=title).text())
    return result
