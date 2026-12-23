"""One rendering for everything that the book itself names in brackets: 《九阳真经》, 【系统提示】."""

import re
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

from .formats import HAN

Place = TypeVar("Place")

# The innermost quotes of both texts. A title inside a speech stands in the speech, so only the title is counted.
_SOURCE = re.compile(r"《(?P<title>[^《》〈〉]*)》|【(?P<sign>[^【】]*)】|“[^“”‘’《》【】]*”|「[^「」『』《》【】]*」|『[^「」『』《》【】]*』|‘[^‘’《》【】]*’")
_TRANSLATION = re.compile(r"«([^«»„“]*)»|„([^«»„“]*)“|【([^【】]*)】|\[([^\[\]]*)\]|《([^《》]*)》")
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

    def read(self, source: str, translation: str, place: Place) -> None:
        spans = list(_SOURCE.finditer(source))
        if not any(match["title"] or match["sign"] for match in spans):
            return
        written = [next(part for part in match.groups() if part is not None) for match in _TRANSLATION.finditer(translation)]
        # A speech with dashes has no quotes in Russian; the titles are paired by their order when only they have.
        named = [match for match in spans if match.lastgroup is not None]
        pairs = zip(spans, written) if len(spans) == len(written) else zip(named, written) if len(named) == len(written) else ()
        for match, text in pairs:
            original = match["title"] or match["sign"]
            text = " ".join(text.split()).strip(" .,!…")
            if original and len(HAN.findall(original)) > 1 and len(original) <= _LONGEST and text and not HAN.search(text):
                self.found[original.strip()].append((text, place))

    def others(self) -> Iterator[OtherTitle[Place]]:
        for original, places in self.found.items():
            kinds: list[list[tuple[str, Place]]] = []
            for text, place in places:
                kind = next((kind for kind in kinds if self.same(kind[0][0], text)), None)
                if kind is None:
                    kinds.append([(text, place)])
                else:
                    kind.append((text, place))
            kinds.sort(key=len, reverse=True)
            if len(kinds) < 2 or len(kinds[0]) < _SETTLED:
                continue
            spelled = [text for text, _ in kinds[0]]
            # The form that stands most often, the first of equals.
            usual = max(dict.fromkeys(spelled), key=spelled.count)
            for kind in kinds[1:]:
                if len(kind) * _RARER <= len(kinds[0]):
                    for text, place in kind:
                        yield OtherTitle(original, usual, len(kinds[0]), text, place)
