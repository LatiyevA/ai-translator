"""Forms of address that a book either translates or keeps: 师兄 is «старший брат» or «шисюн», but not both by turns."""

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Generic, TypeVar

Place = TypeVar("Place")

_BROTHER, _SISTER = r"брат\w*|братец|братц\w*", r"сестр\w*|сест[её]р\w*"
# The original | the Chinese word in Russian letters | what it is translated with.
_FORMS = {
    "师兄 師兄": (r"шисюн\w*", rf"старш\w+\s+(?:{_BROTHER}|соучени\w*|собрат\w*|товарищ\w*)|собрат\w*|соучени\w*"),
    "师姐 師姐": (r"шицзе", rf"старш\w+\s+(?:{_SISTER}|соучени\w*)|соучениц\w*"),
    "师弟 師弟": (r"шиди", rf"младш\w+\s+(?:{_BROTHER}|соучени\w*|собрат\w*|товарищ\w*)|собрат\w*|соучени\w*"),
    "师妹 師妹": (r"шимэй", rf"младш\w+\s+(?:{_SISTER}|соучени\w*)|соучениц\w*"),
    "师父 師父 师傅 師傅": (r"шифу", r"учител\w*|наставни\w*|мастер\w*"),
    "师尊 師尊": (r"шицзун\w*", r"учител\w*|наставни\w*"),
    "前辈 前輩": (r"цяньбэ[йяюе]\w*", r"старш\w+|почтенн\w+|уважаем\w+"),
    "公子": (r"гунцзы", r"господин\w*|юнош\w*"),
    "姑娘": (r"гунян\w*", r"девушк\w*|барышн\w*|госпож\w*|девиц\w*"),
    "少爷 少爺": (r"шаое", r"господин\w*|хозяин\w*|барич\w*"),
    "道友": (r"даою", r"собрат\w*|друг\w*|друзья\w*|даос\w*"),
    "王爷 王爺": (r"ванъе|ванье", r"княз\w*|принц\w*"),
    "哥哥": (r"гэгэ", _BROTHER),
    "姐姐": (r"цзецзе|цзе-цзе", _SISTER),
    "妹妹": (r"мэймэй|мэй-мэй", _SISTER),
    "弟弟": (r"диди", _BROTHER),
    "大哥": (r"дагэ|да-гэ", _BROTHER),
}
_TERMS = [(re.compile("|".join(originals.split())), *(re.compile(rf"(?<!\w)(?:{forms})(?!\w)", re.IGNORECASE) for forms in both))
          for originals, both in _FORMS.items()]
# So many places settle the way of the book, and the other way must be this many times rarer.
_SETTLED, _RARER = 4, 3


@dataclass(frozen=True)
class OtherAddress(Generic[Place]):
    original: str
    usual: str
    times: int
    written: str
    place: Place


class Addresses(Generic[Place]):
    def __init__(self) -> None:
        # The number of the form → its places: the original, whether the Chinese word is kept, how it is written.
        self.found: dict[int, list[tuple[str, bool, str, Place]]] = defaultdict(list)

    def read(self, source: str, translation: str, place: Place) -> None:
        for number, (original, kept, translated) in enumerate(_TERMS):
            if (term := original.search(source)) is None:
                continue
            here, there = kept.search(translation), translated.search(translation)
            # With both in one paragraph the word may be explained, or another person is meant.
            if (here is None) != (there is None):
                written = here or there
                assert written is not None
                self.found[number].append((term[0], here is not None, written[0].lower(), place))

    def others(self) -> Iterator[OtherAddress[Place]]:
        for places in self.found.values():
            kept = [place for place in places if place[1]]
            translated = [place for place in places if not place[1]]
            many, few = (kept, translated) if len(kept) >= len(translated) else (translated, kept)
            if not few or len(many) < _SETTLED or len(few) * _RARER > len(many):
                continue
            forms = [written for _, _, written, _ in many]
            usual = max(dict.fromkeys(forms), key=forms.count)
            for term, _, written, place in few:
                yield OtherAddress(term, usual, len(many), written, place)
