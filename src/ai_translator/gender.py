"""A character who «сказал» in one chapter and «сказала» in another: Chinese often leaves the gender to the reader."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from typing import Generic, NamedTuple, TypeVar

from .excerpts import snippet

Place = TypeVar("Place")

# Fewer mentions than this do not tell which gender the book has settled on.
SETTLED = 4
# Every place needs a look of its own, but a character of two genders would fill the whole list.
PLACES_SHOWN = 10

_NAME = re.compile(r"[А-ЯЁ][а-яё]+(?:[ -][А-ЯЁ][а-яё]+){0,3}")
# The name opens a clause, so it is the subject: «За Ли Мэй пришёл отец» says nothing about Ли Мэй.
_CLAUSE = r"(?:^|(?<=[.!?…»”\":;,—–«„\n])|(?<=[.!?…»”\":;,—–]\s))(?:(?:а|но)\s+)?"
_BETWEEN = (r"(?:(?:не|же|уже|ещё|еще|вдруг|тоже|также|снова|опять|вновь|лишь|только|тут|там|сначала|сразу|потом|затем|теперь|тогда|"
            r"едва|чуть|почти|совсем|даже|всё|все|сам|сама|всегда|никогда|\w{2,}о)\s+){0,3}")
# «Ли Мин сначала подумал», «Ли Мэй пол подмела»: words that only look like a verb in the past.
_NO_VERB = (r"(?!(?:сначала|дотла|добела|догола|стол|пол|зал|угол|узел|смысл|вокзал|журнал|бокал|канал|сигнал|котёл|котел|чехол|"
            r"сила|стрела|скала|школа|игла|пила|метла|кукла|пчела|мила|мала|мал)(?!\w))")
_PAST = _NO_VERB + r"(?P<did>\w+(?:л|лся|ла|лась)|произн[её]с|прин[её]с|помог|смог)(?!\w)"
# Verbs that take no person as an object: in «спросил Ли Мэй» she may be the one who was asked.
_SAID = (r"(?P<said>(?:сказал|ответил|прошептал|воскликнул|крикнул|пробормотал|добавил|заметил|возразил|буркнул|"
         r"вздохнул|продолжил|проговорил|согласил|усмехнул|рассмеял)(?:а|ся|ась)?|произн[её]с(?:ла)?)")

# «девушка, говорит язвительно»: the note of a glossary entry may settle the gender for the whole book.
_WOMAN = re.compile(r"(?<!\w)(?:женщин[аы]|девушк[аи]|девочк[аи]|старух[аи]|старушк[аи]|женск(?:ий|ого)\s+пол\w*|пол\W{1,3}ж(?:ен\w*)?)(?!\w)", re.IGNORECASE)
_MAN = re.compile(r"(?<!\w)(?:мужчин[аы]|юнош[аи]|парень|парня|мальчика?|старика?|старичок|мужско(?:й|го)\s+пол\w*|пол\W{1,3}м(?:уж\w*)?)(?!\w)", re.IGNORECASE)


def noted_gender(note: str) -> bool | None:
    """Whether the note is about a woman; None when it does not say so or names both, «юноша, любит девушку»."""
    woman, man = _WOMAN.search(note) is not None, _MAN.search(note) is not None
    return None if woman == man else woman


class GenderDoubt(NamedTuple, Generic[Place]):
    place: Place
    name: str
    verb: str
    feminine: bool
    # Mentions in the other gender and all mentions.
    usual: int
    total: int
    noted: bool = False
    # The words around the name in the translation.
    excerpt: str = ""

    def __str__(self) -> str:
        here, usually = ("женском", "мужском") if self.feminine else ("мужском", "женском")
        if self.noted:
            return (f"О персонаже «{self.name}» здесь сказано в {here} роде («{self.verb}»), а пояснение в глоссарии требует "
                    f"{usually[:-2]}ого. Проверьте, о ком речь.")
        return (f"О персонаже «{self.name}» здесь сказано в {here} роде («{self.verb}»), а в книге обычно в {usually}: "
                f"{self.usual} из {self.total}. Проверьте, о ком речь.")


class GenderUse(Generic[Place]):
    """The past tense beside every name of the glossary, in the order of the book."""

    def __init__(self, names: Iterable[str], noted: Mapping[str, bool] | None = None) -> None:
        """``noted`` says of some names whether they belong to a woman."""
        self.noted = noted or {}
        known = sorted({name for name in names if _NAME.fullmatch(name)}, key=lambda name: (-len(name), name))
        either = "|".join(map(re.escape, known))
        self.pattern = re.compile(
            rf"{_CLAUSE}(?P<before>{either})\s+{_BETWEEN}{_PAST}"
            rf"|[—–,»]\s*{_SAID}\s+(?P<after>{either})(?=\s*(?:[.,:;!?…—–]|$))", re.MULTILINE) if known else None
        self.mentions: dict[str, list[tuple[bool, str, Place, str]]] = defaultdict(list)

    def read(self, text: str, place: Place) -> None:
        if self.pattern is None:
            return
        for match in self.pattern.finditer(text):
            verb = match["did"] or match["said"]
            self.mentions[match["before"] or match["after"]].append(
                (verb.endswith(("ла", "лась")), verb, place, snippet(text, *match.span())))

    def doubts(self) -> Iterator[GenderDoubt[Place]]:
        for name, mentions in self.mentions.items():
            women = sum(feminine for feminine, *_ in mentions)
            rare = women * 2 < len(mentions)
            usual = max(women, len(mentions) - women)
            if (known := self.noted.get(name)) is not None:
                rare = not known
                usual = women if known else len(mentions) - women
            elif len(mentions) < SETTLED or usual * 2 == len(mentions):
                continue
            unusual = [mention for mention in mentions if mention[0] is rare]
            for _, verb, place, excerpt in unusual[:PLACES_SHOWN]:
                yield GenderDoubt(place, name, verb, rare, usual, len(mentions), known is not None, excerpt)
