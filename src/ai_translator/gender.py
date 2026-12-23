"""A character who «сказал» in one chapter and «сказала» in another: Chinese often leaves the gender to the reader."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator
from typing import Generic, NamedTuple, TypeVar

Place = TypeVar("Place")

# Fewer mentions than this do not tell which gender the book has settled on.
SETTLED = 4
# Every place needs a look of its own, but a character of two genders would fill the whole list.
PLACES_SHOWN = 10

_NAME = re.compile(r"[А-ЯЁ][а-яё]+(?:[ -][А-ЯЁ][а-яё]+){0,3}")
# The name opens a clause, so it is the subject: «За Ли Мэй пришёл отец» says nothing about Ли Мэй.
_CLAUSE = r"(?:^|(?<=[.!?…»”\":;,—–«„\n])|(?<=[.!?…»”\":;,—–]\s))(?:(?:а|но)\s+)?"
_BETWEEN = r"(?:(?:не|же|уже|ещё|еще|вдруг|тоже|снова|опять|лишь|только|тут|\w{2,}о)\s+){0,2}"
_PAST = r"(?P<{0}>\w+(?:л|лся|ла|лась)|произн[её]с|прин[её]с|помог|смог)(?!\w)"
# Verbs that take no person as an object: in «спросил Ли Мэй» she may be the one who was asked.
_SAID = (r"(?P<said>(?:сказал|ответил|прошептал|воскликнул|крикнул|пробормотал|добавил|заметил|возразил|буркнул|"
         r"вздохнул|продолжил|проговорил|согласил|усмехнул|рассмеял)(?:а|ся|ась)?|произн[её]с(?:ла)?)")


class GenderDoubt(NamedTuple, Generic[Place]):
    place: Place
    name: str
    verb: str
    feminine: bool
    # Mentions in the other gender and all mentions.
    usual: int
    total: int

    def __str__(self) -> str:
        here, usually = ("женском", "мужском") if self.feminine else ("мужском", "женском")
        return (f"О персонаже «{self.name}» здесь сказано в {here} роде («{self.verb}»), а в книге обычно в {usually}: "
                f"{self.usual} из {self.total}. Проверьте, о ком речь.")


class GenderUse(Generic[Place]):
    """The past tense beside every name of the glossary, in the order of the book."""

    def __init__(self, names: Iterable[str]) -> None:
        known = sorted({name for name in names if _NAME.fullmatch(name)}, key=lambda name: (-len(name), name))
        either = "|".join(map(re.escape, known))
        self.pattern = re.compile(
            rf"{_CLAUSE}(?P<before>{either})\s+{_BETWEEN}{_PAST.format('did')}"
            rf"|[—–,»]\s*{_SAID}\s+(?P<after>{either})(?=\s*(?:[.,:;!?…—–]|$))", re.MULTILINE) if known else None
        self.mentions: dict[str, list[tuple[bool, str, Place]]] = defaultdict(list)

    def read(self, text: str, place: Place) -> None:
        if self.pattern is None:
            return
        for match in self.pattern.finditer(text):
            verb = match["did"] or match["said"]
            self.mentions[match["before"] or match["after"]].append((verb.endswith(("ла", "лась")), verb, place))

    def doubts(self) -> Iterator[GenderDoubt[Place]]:
        for name, mentions in self.mentions.items():
            women = sum(feminine for feminine, *_ in mentions)
            rare = women * 2 < len(mentions)
            usual = max(women, len(mentions) - women)
            if len(mentions) < SETTLED or usual * 2 == len(mentions):
                continue
            unusual = [(verb, place) for feminine, verb, place in mentions if feminine is rare]
            for verb, place in unusual[:PLACES_SHOWN]:
                yield GenderDoubt(place, name, verb, rare, usual, len(mentions))
