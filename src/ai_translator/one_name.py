"""One name for a place, a school or a sword in the whole book, though no glossary has it: 青云门 is «секта Лазурных Облаков» everywhere."""

import re
from collections import Counter, defaultdict
from collections.abc import Container, Iterator
from functools import cache
from typing import Generic, NamedTuple, TypeVar

from .markup import HAN
from .names import SURNAMES, SYLLABLES, surname_spelling
from .numerals import _simplified

Place = TypeVar("Place")

# A capital letter that no beginning of a sentence explains.
_CAPITAL = re.compile(r"(?<=[а-яё,;)»] )[А-ЯЁ][а-яё]{2,}")
_WORD = re.compile(r"[а-яё]{3,}")
_HAN = re.compile(f"(?:{HAN.pattern})+")
# A name of so many paragraphs is settled, if nearly all of them have it; so few may write it in another way.
_SETTLED, _USUAL, _RARER = 5, 0.8, 4
_LONGEST = 5
# 青云门的 and 到青云门 hold a name and are none.
_EDGES = frozenset("的了着是在他她它我你们这那就都也不没和跟到被把让对向说道去来从一有个里上中下与很又还只再回进出见")
# Every man of the book may be named by these.
_FORMS = re.compile("Бог|Небес|Господ|Госпож|Ваш|Вам|Вас|Его|Ее|Земл|Солнц|Кита")


class OtherName(NamedTuple, Generic[Place]):
    term: str
    usual: str
    times: int
    written: str
    place: Place


@cache
def _person() -> re.Pattern[str]:
    """«Ли Мин», who may be named where the original speaks of the place beside him."""
    surnames = "|".join(sorted({name for sign in SURNAMES if (name := surname_spelling(sign)) is not None}, key=len, reverse=True))
    return re.compile(rf"(?<!\w)(?:{surnames})\w{{0,2}} (?=[А-ЯЁ])(?i:{SYLLABLES.pattern})(?!\w)")


def _stem(word: str) -> str:
    word = word.lower().replace("ё", "е")
    return word[:3 if len(word) <= 5 else 4 if len(word) <= 7 else 5]


def _capitals(text: str) -> dict[str, str]:
    """The stems of the words that have a capital letter inside a sentence, and the words."""
    return {_stem(found[0]): found[0] for found in _CAPITAL.finditer(text) if _FORMS.match(found[0]) is None}


class NamedThings(Generic[Place]):
    def __init__(self) -> None:
        self.texts: list[tuple[str, str, Place]] = []
        self.stems: dict[str, list[int]] = defaultdict(list)

    def read(self, text: str, source: str, place: Place) -> None:
        for stem in _capitals(text):
            self.stems[stem].append(len(self.texts))
        self.texts.append((_simplified(source), text, place))

    def _term(self, places: list[int]) -> str:
        """The characters that these paragraphs share and hardly any other has."""
        together: Counter[str] = Counter()
        for place in places[:40]:
            together.update({run[start:stop] for run in _HAN.findall(self.texts[place][0]) for start in range(len(run))
                             for stop in range(start + 2, min(len(run), start + _LONGEST) + 1)
                             if run[start] not in _EDGES and run[stop - 1] not in _EDGES})
        wanted = min(len(places), 40) * _USUAL
        return max((term for term, amount in together.items() if amount >= wanted), key=lambda term: (together[term], len(term)), default="")

    def others(self, known: Container[str]) -> Iterator[OtherName[Place]]:
        """The paragraphs that name a thing otherwise than the rest of the book. Those that do not name it are left alone."""
        renderings: dict[str, set[str]] = defaultdict(set)
        for stem, places in self.stems.items():
            term = self._term(places) if len(places) >= _SETTLED else ""
            if term and term not in known:
                renderings[term].add(stem)
        if not renderings:
            return
        found: dict[str, list[int]] = defaultdict(list)
        terms = re.compile("|".join(map(re.escape, sorted(renderings, key=len, reverse=True))))
        explained: list[set[str]] = []
        for place, (source, _, _) in enumerate(self.texts):
            here = set(terms.findall(source))
            explained.append(here)
            for term in here:
                found[term].append(place)
        owners: dict[str, set[str]] = defaultdict(set)
        for term, stems in renderings.items():
            for stem in stems:
                owners[stem].add(term)
        for term, places in found.items():
            stems = renderings[term]
            usual = [place for place in places if any(_stem(word) in stems for word in _WORD.findall(self.texts[place][1].lower()))]
            if len(usual) < _SETTLED or len(usual) < len(places) * _USUAL:
                continue
            words = Counter(" ".join(word for stem, word in _capitals(self.texts[place][1]).items() if stem in stems) for place in usual)
            del words[""]
            for place in sorted(set(places) - set(usual)):
                strange = [word for stem, word in _capitals(_person().sub("", self.texts[place][1])).items()
                           if len(self.stems[stem]) * _RARER <= len(usual) and not owners[stem] & explained[place]]
                if strange and words:
                    written = words.most_common(1)[0][0]
                    # «Лоян» rather than «Лояне», the form that the book has most.
                    if " " not in written:
                        written = min((word for word in words if _stem(word) == _stem(written)), key=len)
                    yield OtherName(term, written, len(usual), " ".join(strange), self.texts[place][2])
