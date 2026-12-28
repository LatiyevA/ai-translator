"""One person says «ты» to another in one chapter and «вы» in the next: Chinese has a single 你 for both."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

from .pipeline import _FAMILIAR, _POLITE, _SEVERAL

Place = TypeVar("Place")

_SAID = r"(?:сказал|спросил|ответил|прошептал|воскликнул|крикнул|закричал|пробормотал|добавил|возразил|буркнул|вздохнул|продолжил|проговорил|позвал|окликнул|улыбнул|усмехнул|рассмеял|нахмурил|кивнул)(?:а|ся|ась)?|произн[её]с(?:ла)?"
# So many replies settle the way of these two, and the other way must be this many times rarer.
_SETTLED, _RARER = 4, 3


@dataclass(frozen=True)
class OtherWay(Generic[Place]):
    speaker: str
    listener: str
    familiar: bool
    usual: int
    total: int
    written: str
    place: Place


class Familiarity(Generic[Place]):
    """Who says «ты» to whom, from the replies that name both: «— Ли Мэй, ты устала? — спросил Чжан Вэй»."""

    def __init__(self, names: Iterable[str]) -> None:
        either = "|".join(map(re.escape, sorted({name for name in names if name[:1].isupper()}, key=lambda name: (-len(name), name))))
        self.speaker = re.compile(rf"[—–»]\s*(?:{_SAID})\s+({either})(?=\s*(?:[.,:;!?…—–]|$|и\s))|(?:^|[.!?…]\s+)({either})\s+(?:\w+\s+){{0,2}}(?:{_SAID})\b[^.!?«—]*:") if either else None
        self.listener = re.compile(rf"(?:(?:^|\n)\s*[—–-]\s*|[«„,.!?…]\s*)({either})(?=\s*[,!?.…])") if either else None
        self.replies: dict[tuple[str, str], list[tuple[bool, str, Place]]] = defaultdict(list)

    def read(self, source: str, translation: str, place: Place) -> None:
        if self.speaker is None or self.listener is None or _SEVERAL.search(source):
            return
        familiar, polite = _FAMILIAR.search(translation), _POLITE.search(translation)
        if (familiar is None) == (polite is None):
            return
        speakers = {match[1] or match[2] for match in self.speaker.finditer(translation)}
        if len(speakers) != 1:
            return
        (speaker,) = speakers
        listeners = {match[1] for match in self.listener.finditer(translation)} - speakers
        if len(listeners) == 1:
            written = familiar or polite
            assert written is not None
            self.replies[speaker, listeners.pop()].append((familiar is not None, written[0].lower(), place))

    def others(self) -> Iterator[OtherWay[Place]]:
        for (speaker, listener), replies in self.replies.items():
            ways = [familiar for familiar, _, _ in replies]
            usual = ways.count(True) * 2 > len(ways)
            often = ways.count(usual)
            if often < _SETTLED or (len(ways) - often) * _RARER > often:
                continue
            for index, (familiar, written, place) in enumerate(replies):
                # When all the replies after some moment are the other way, the two have become closer, or strangers.
                if familiar is not usual and usual in ways[:index] and usual in ways[index + 1:]:
                    yield OtherWay(speaker, listener, familiar, often, len(ways), written, place)
