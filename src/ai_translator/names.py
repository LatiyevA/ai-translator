"""Slips in the names of a collected glossary, which the model gathers batch by batch without seeing the whole."""

import re
from collections import Counter, defaultdict
from collections.abc import Container, Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher

from .numerals import _simplified

# The most common surnames, in Simplified characters; two thirds of all Chinese names begin with one of them.
SURNAMES = frozenset(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭"
    "陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤温康施文牛樊葛邢安齐易乔伍"
    "庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁"
    "萧楚云沐墨洛苍独百"
)
_TRADITIONAL = str.maketrans("張劉陳楊黃趙吳孫馬鄭謝許韓馮鄧蕭葉蘇呂盧鍾譚陸賈韋鄒閻龍賀顧龔錢嚴萬喬龐顏莊聶魯歐關蘭寧單畢駱藍靳華雲蒼齊閆譚湯孔羅",
                             "张刘陈杨黄赵吴孙马郑谢许韩冯邓萧叶苏吕卢钟谭陆贾韦邹阎龙贺顾龚钱严万乔庞颜庄聂鲁欧关兰宁单毕骆蓝靳华云苍齐闫谭汤孔罗")
# «Чжан» and «Чжань» are one surname heard twice; «Чжан» and «Старик» are a name and a word.
_ALIKE = 0.6


@dataclass(frozen=True)
class NameDoubt:
    """Two entries of the glossary: one surname written in two ways, or two people under one Russian name."""

    same_name: bool
    first: tuple[str, str]
    second: tuple[str, str]

    def __str__(self) -> str:
        (term, ru), (other, other_ru) = self.first, self.second
        return (f"{term} и {other} — оба «{ru}»" if self.same_name else f"{term} «{ru}», но {other} «{other_ru}»")


def _person(term: str, ru: str) -> tuple[str, str] | None:
    """The surname in Chinese and in Russian of 张伟 «Чжан Вэй»; a title such as 张大人 «господин Чжан» gives none."""
    words = ru.split()
    if not (2 <= len(term) <= 3 and term[0] in SURNAMES and len(words) == 2 and all(word[:1].isupper() for word in words)):
        return None
    return term[0], words[0].casefold()


def name_doubts(glossary: Mapping[str, str], approved: Container[str] = ()) -> list[NameDoubt]:
    """The doubtful pairs, the usual spelling of a surname first in each. A pair that the user ``approved`` is right."""
    surnames: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    people: dict[str, tuple[str, str]] = {}
    doubts = []
    for term, ru in glossary.items():
        plain = _simplified(term).translate(_TRADITIONAL)
        person = _person(plain, ru)
        if person is None:
            continue
        surnames[person[0]][person[1]].append((term, ru))
        earlier = people.setdefault(ru.casefold(), (term, ru))
        if _simplified(earlier[0]).translate(_TRADITIONAL) != plain:
            doubts.append(NameDoubt(True, earlier, (term, ru)))
    for spellings in surnames.values():
        usual, *others = [word for word, _ in Counter({word: len(entries) for word, entries in spellings.items()}).most_common()]
        for word in others:
            if SequenceMatcher(None, usual, word, autojunk=False).ratio() >= _ALIKE:
                doubts.extend(NameDoubt(False, spellings[usual][0], entry) for entry in spellings[word])
    return [doubt for doubt in doubts if doubt.first[0] not in approved or doubt.second[0] not in approved]


_CAPITALISED = re.compile(r"(?<!\w)[А-ЯЁ][а-яё]+(?:[ -][А-ЯЁ][а-яё]+)*(?!\w)")
_WORDS = re.compile(r"[ -]")
# Чжан, Циньюнь, Сяо: Chinese syllables in Cyrillic. «Синий Клинок» has endings of its own and is left alone.
_SYLLABLES = re.compile(r"(?:(?:чж|цз|дз|[бпмфдтнлгкхчшжцсв])?[аоеэёуюяыи]{1,3}(?:нь|[нйр])?)+", re.IGNORECASE)
# What the letters after the stem become when a name is declined, by the last letter of the name. A name in another
# vowel, Ли or Сяо, never changes.
_HARD, _SOFT, _SHORT_I = ((frozenset(forms.split()) | extra) for forms, extra in (
    ("а у ом ем е ы и ов ам ами ах", {""}), ("ь я ю ем ём е и ью ей ям ями ях", set()), ("й я ю ем ём е и ев ям ями ях", set())))
_CLASSES = {"ь": _SOFT, "й": _SHORT_I, "а": frozenset("а ы и е у ой ою ам ами ах".split()) | {""},
            "я": frozenset("я и е ю ей ёй ею й ям ями ях".split()) | {"", "ь"}}
_ENDINGS = _HARD | _SOFT | _SHORT_I
# «Чжань» for «Чжан» and «Чжаном» for «Чжань»: the ending of the other kind shows another name.
_HEARD_SOFT, _HEARD_HARD = frozenset(("ь", "я", "ю", "ём", "ью")), frozenset(("", "а", "у", "ом", "ы"))
# A shorter word is one letter away from too many others.
_LONE_WORD = 5


def _stem(name: str) -> tuple[str, frozenset[str]]:
    """The part of the name that stays and what may follow it."""
    # Юй becomes Юя, but Ма and Ся are too short to tell a stem from an ending.
    if len(name) > (1 if name[-1] in "йь" else 2) and (forms := _CLASSES.get(name[-1])) is not None:
        return name[:-1], forms
    return name, _HARD if name[-1] not in "еиоуыэю" else frozenset(("",))


def _declined(word: str, name: str) -> bool:
    stem, forms = _stem(name)
    return word.startswith(stem) and word[len(stem):] in forms


def _one_letter_apart(first: str, second: str) -> bool:
    if abs(len(first) - len(second)) > 1 or first == second:
        return False
    start = next((index for index, pair in enumerate(zip(first, second)) if pair[0] != pair[1]), min(len(first), len(second)))
    if len(first) == len(second):
        return first[start + 1:] == second[start + 1:]
    longer, shorter = (first, second) if len(first) > len(second) else (second, first)
    return longer[start + 1:] == shorter[start:]


def _misheard(word: str, name: str) -> bool:
    """«Чжаня» for «Чжан»: another first letter would make it another name."""
    stem, forms = _stem(name)
    if word.startswith(stem) and word[len(stem):] in (_HEARD_SOFT if forms is _HARD else _HEARD_HARD if forms is _SOFT else ()):
        return True
    return word[0] == name[0] and any(
        word[cut:] in _ENDINGS and _one_letter_apart(word[:cut], known)
        for known in {stem, name} for cut in range(max(2, len(word) - 3), len(word) + 1))


def misspelled(name: str, text: str, others: Iterable[str]) -> str | None:
    """What the text has in place of a name that it lacks: a spelling one letter apart that is no other name of the book."""
    words = _WORDS.split(name.replace("ё", "е"))
    if not all(word[:1].isupper() and _SYLLABLES.fullmatch(word) for word in words) or len(words) == 1 and len(name) < _LONE_WORD:
        return None
    written = None
    for match in _CAPITALISED.finditer(text):
        run = _WORDS.split(match[0].replace("ё", "е"))
        for start in range(len(run) - len(words) + 1):
            found = run[start:start + len(words)]
            wrong = [(word, right) for word, right in zip(found, words) if not _declined(word, right)]
            if not wrong:
                return None
            if written is None and len(wrong) == 1 and _misheard(*wrong[0]) and not any(
                    len(known) == len(found) and all(map(_declined, found, known))
                    for known in (_WORDS.split(other.replace("ё", "е")) for other in others)):
                written = " ".join(found)
    return written


class Strangers:
    """Finds the people of the glossary in a translation whose original does not speak of them."""

    def __init__(self, glossary: Mapping[str, str]) -> None:
        # The surname in Russian → the given name, the whole name and the characters of all its spellings.
        self.people: dict[str, dict[str, tuple[str, set[str]]]] = defaultdict(dict)
        signs: dict[str, set[str]] = defaultdict(set)
        for term, ru in glossary.items():
            signs[ru].update(term, _simplified(term), term.translate(_TRADITIONAL))
        for term, ru in glossary.items():
            if _person(_simplified(term).translate(_TRADITIONAL), ru) is not None:
                surname, given = ru.replace("ё", "е").split()
                self.people[surname][given] = ru, signs[ru]

    def find(self, text: str, source: str) -> list[tuple[str, str]]:
        """The names that ``text`` has and ``source`` gives no reason for, each with its form in the text.

        A character of the name is reason enough: 梅姐 may well be «Ли Мэй».
        """
        found: dict[str, str] = {}
        for match in _CAPITALISED.finditer(text):
            run = _WORDS.split(match[0].replace("ё", "е"))
            for surname, given in zip(run, run[1:]):
                for known, (name, signs) in self.people.get(surname, {}).items():
                    if _declined(given, known) and signs.isdisjoint(source):
                        found.setdefault(name, f"{surname} {given}")
        return list(found.items())
