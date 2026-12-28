"""One rendering for everything that the book itself names in brackets, 《九阳真经》 or 【系统提示】, and for the labels of a game: 等级：12."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

from .markup import HAN

Place = TypeVar("Place")

# The innermost quotes of both texts. A title inside a speech stands in the speech, so only the title is counted.
_SOURCE = re.compile(r"《(?P<title>[^《》〈〉]*)》|【(?P<sign>[^【】]*)】|“[^“”‘’《》【】]*”|「[^「」『』《》【】]*」|『[^「」『』《》【】]*』|‘[^‘’《》【】]*’")
_TRANSLATION = re.compile(r"«([^«»„“]*)»|„([^«»„“]*)“|【([^【】]*)】|\[([^\[\]]*)\]|《([^《》]*)》")
_NUMBER = re.compile(r"[0-9]+(?:[ \u00a0\u202f.,/:]?[0-9]+)*")
_COLON = re.compile(r"\s*[：:]\s*(?=\S)")
# 力量：18，敏捷：22
_BETWEEN = re.compile(r"\s*[，,；;|]\s*")
# A line of a status window without brackets. 他说：走 is speech.
_LINE = re.compile(r"[\u4e00-\u9fff]{1,5}[^\W说說道曰问問答喊叫想]\s*[：:]\s*[^“”「」『』‘’。！？!?]{1,24}")
# So many places settle a rendering, and another one must be this many times rarer.
_SETTLED, _RARER = 3, 3
_LONGEST = 30


@dataclass(frozen=True)
class OtherTitle(Generic[Place]):
    original: str
    usual: str
    times: int
    written: str
    place: Place


class Titles(Generic[Place]):
    def __init__(self, same: Callable[[str, str], bool]) -> None:
        """``same`` tells whether two renderings differ only by the case that the sentence asks for."""
        self.same = same
        self.found: dict[str, list[tuple[str, Place]]] = defaultdict(list)

    def _keep(self, original: str, text: str, place: Place) -> None:
        text = " ".join(text.split()).strip(" .,!…")
        if len(HAN.findall(original)) > 1 and len(original) <= _LONGEST and text and not HAN.search(text):
            self.found[original.strip()].append((text, place))

    def _sign(self, original: str, text: str, place: Place) -> None:
        """A message of the game, where the numbers change, or its labels, where what follows them does."""
        lines, written = ([_COLON.split(part, maxsplit=1) for part in _BETWEEN.split(whole)] for whole in (original, text))
        if len(lines) == len(written) and all(len(line) == 2 for line in [*lines, *written]):
            for (label, _), (name, _) in zip(lines, written):
                self._keep(label, name, place)
        else:
            self._keep(_NUMBER.sub("N", original), _NUMBER.sub("N", text), place)

    def read(self, source: str, translation: str, place: Place) -> None:
        spans = list(_SOURCE.finditer(source))
        if not any(match["title"] or match["sign"] for match in spans):
            if _LINE.fullmatch(source.strip()) and _COLON.search(translation):
                self._sign(source.strip(), translation, place)
            return
        written = [next(part for part in match.groups() if part is not None) for match in _TRANSLATION.finditer(translation)]
        # A speech with dashes has no quotes in Russian; the titles are paired by their order when only they have.
        named = [match for match in spans if match.lastgroup is not None]
        pairs = zip(spans, written) if len(spans) == len(written) else zip(named, written) if len(named) == len(written) else ()
        for match, text in pairs:
            if match["title"]:
                self._keep(match["title"], text, place)
            elif match["sign"]:
                self._sign(match["sign"], text, place)

    def _renderings(self) -> Iterator[tuple[str, list[list[tuple[str, Place]]]]]:
        """Every original with the places of its renderings, the most frequent first."""
        for original, places in self.found.items():
            kinds: list[list[tuple[str, Place]]] = []
            for text, place in places:
                kind = next((kind for kind in kinds if self.same(kind[0][0], text)), None)
                if kind is None:
                    kinds.append([(text, place)])
                else:
                    kind.append((text, place))
            kinds.sort(key=len, reverse=True)
            yield original, kinds

    def settled(self) -> Iterator[tuple[str, str]]:
        """What the book names in one way nearly everywhere, with the form that stands most often."""
        for original, kinds in self._renderings():
            if len(kinds[0]) >= _SETTLED and len(kinds[0]) * 4 >= sum(map(len, kinds)) * 3 and all(map(HAN.fullmatch, original)):
                yield original, _usual(kinds[0])

    def others(self) -> Iterator[OtherTitle[Place]]:
        for original, kinds in self._renderings():
            if len(kinds) < 2 or len(kinds[0]) < _SETTLED:
                continue
            for kind in kinds[1:]:
                if len(kind) * _RARER <= len(kinds[0]):
                    for text, place in kind:
                        yield OtherTitle(original, _usual(kinds[0]), len(kinds[0]), text, place)


def _usual(kind: list[tuple[str, Place]]) -> str:
    """The form that stands most often, the first of equals."""
    spelled = [text for text, _ in kind]
    return max(dict.fromkeys(spelled), key=spelled.count)
