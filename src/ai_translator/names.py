"""Slips in the names of a collected glossary, which the model gathers batch by batch without seeing the whole."""

import re
from collections import Counter, defaultdict
from collections.abc import Container, Iterable, Iterator, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Generic, TypeVar

from .markup import HAN
from .numerals import TRADITIONAL, _simplified
from .palladius import DOUBLE_SURNAMES, from_english, full_spelling, surname_spelling, syllable_counts, transcription, usual_spelling

Place = TypeVar("Place")

# The most common surnames, in Simplified characters; two thirds of all Chinese names begin with one of them.
SURNAMES = frozenset(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭"
    "陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤温康施文牛樊葛邢安齐易乔伍"
    "庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁"
    "萧楚云沐墨洛苍独百"
)
_TRADITIONAL = str.maketrans("張劉陳楊黃趙吳孫馬鄭謝許韓馮鄧蕭葉蘇呂盧鍾譚陸賈韋鄒閻龍賀顧龔錢嚴萬喬龐顏莊聶魯歐關蘭寧單畢駱藍靳華雲蒼齊閆譚湯孔羅",
                             "张刘陈杨黄赵吴孙马郑谢许韩冯邓萧叶苏吕卢钟谭陆贾韦邹阎龙贺顾龚钱严万乔庞颜庄聂鲁欧关兰宁单毕骆蓝靳华云苍齐闫谭汤孔罗")
# «Чен» and «Чэнь» are one surname heard twice; «Чжан» and «Старик» are a name and a word.
_ALIKE = 0.5


@dataclass(frozen=True)
class NameDoubt:
    """Two entries of the glossary: one surname written in two ways, or two people under one Russian name.

    With ``misspelled`` it is one entry, and ``second`` has its usual spelling.
    """

    same_name: bool
    first: tuple[str, str]
    second: tuple[str, str]
    misspelled: bool = False

    def __str__(self) -> str:
        (term, ru), (other, other_ru) = self.first, self.second
        if self.misspelled:
            return f"{term} «{ru}», обычно пишут «{other_ru}»"
        return (f"{term} и {other} — оба «{ru}»" if self.same_name else f"{term} «{ru}», но {other} «{other_ru}»")


def _person(term: str, ru: str) -> tuple[str, str] | None:
    """The surname in Chinese and in Russian of 张伟 «Чжан Вэй»; a title such as 张大人 «господин Чжан» gives none."""
    words = ru.split()
    surname = term[:2] if len(term) > 2 and term[:2] in DOUBLE_SURNAMES else term[:1]
    if not (surname in SURNAMES or surname in DOUBLE_SURNAMES) or not 1 <= len(term) - len(surname) <= 2:
        return None
    if len(words) != 2 or not all(word[:1].isupper() for word in words):
        return None
    return surname, words[0].casefold()


def name_doubts(glossary: Mapping[str, str], approved: Container[str] = ()) -> list[NameDoubt]:
    """The doubtful pairs, the usual spelling of a surname first in each. A pair that the user ``approved`` is right."""
    surnames: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    people: dict[str, tuple[str, str]] = {}
    doubts = []
    persons = {term: _person(_simplified(term).translate(_TRADITIONAL), ru) for term, ru in glossary.items()}
    # Another spelling than the usual one may be the choice of the user, who has the same surname in the glossary.
    chosen = {person for term, person in persons.items() if term in approved}
    for term, ru in glossary.items():
        plain = _simplified(term).translate(_TRADITIONAL)
        person = persons[term]
        if person is None:
            continue
        if person not in chosen and (usual_name := full_spelling(plain, ru) or usual_spelling(person[0], ru)) is not None:
            doubts.append(NameDoubt(False, (term, ru), (term, usual_name), misspelled=True))
            if usual_name.split()[0].casefold() != person[1]:
                continue
        # 白龙 «Белый Дракон» beside 白小纯 «Бай Сяочунь» is a translation, not another spelling.
        if transcription(person[1].replace("ё", "е")) is not None:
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


# «Е Фань»: the only surname of one letter that is no Russian word.
CAPITALISED = re.compile(r"(?<!\w)(?:Е )?[А-ЯЁ][а-яё]+(?:[ -][А-ЯЁ][а-яё]+)*(?!\w)")
WORDS = re.compile(r"[ -]")
# Чжан, Циньюнь, Сяо: Chinese syllables in Cyrillic. «Синий Клинок» has endings of its own and is left alone.
SYLLABLES = re.compile(r"(?:(?:чж|цз|дз|[бпмфдтнлгкхчшжцсв])?[аоеэёуюяыи]{1,3}(?:нь|[нйр])?ъ?)+", re.IGNORECASE)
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


def declined(word: str, name: str) -> bool:
    stem, forms = _stem(name)
    return word.startswith(stem) and word[len(stem):] in forms


def one_letter_apart(first: str, second: str) -> bool:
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
        word[cut:] in _ENDINGS and one_letter_apart(word[:cut], known)
        for known in {stem, name} for cut in range(max(2, len(word) - 3), len(word) + 1))


def misspelled(name: str, text: str, others: Iterable[str]) -> str | None:
    """What the text has in place of a name that it lacks: a spelling one letter apart that is no other name of the book."""
    words = WORDS.split(name.replace("ё", "е"))
    if not all(word[:1].isupper() and SYLLABLES.fullmatch(word) for word in words) or len(words) == 1 and len(name) < _LONE_WORD:
        return None
    written = None
    for match in CAPITALISED.finditer(text):
        run = WORDS.split(match[0].replace("ё", "е"))
        for start in range(len(run) - len(words) + 1):
            found = run[start:start + len(words)]
            wrong = [(word, right) for word, right in zip(found, words) if not declined(word, right)]
            if not wrong:
                return None
            if written is None and len(wrong) == 1 and _misheard(*wrong[0]) and not any(
                    len(known) == len(found) and all(map(declined, found, known))
                    for known in (WORDS.split(other.replace("ё", "е")) for other in others)):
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
        for match in CAPITALISED.finditer(text):
            run = WORDS.split(match[0].replace("ё", "е"))
            for surname, given in zip(run, run[1:]):
                for known, (name, signs) in self.people.get(surname, {}).items():
                    if declined(given, known) and signs.isdisjoint(source):
                        found.setdefault(name, f"{surname} {given}")
        return list(found.items())


# 王经理 and 李小姐: a surname right before a title. In 李青云先生 the title goes after the whole name.
_TITLED = re.compile("(?:^|[^\u4e00-\u9fff]|[的是和跟对向把被给叫请找见问让])(?P<surname>[{}])(?:先生|小姐|女士|太太|夫人|经理|老师|医生|大夫|局长|队长|主任|教授|律师|警官|师傅|老板|公子|姑娘|大人|将军|员外|掌柜|大爷|大妈|大婶|叔|伯|总(?!是|共|算|得|在|要|想|会))"
                     .format("".join(sorted(SURNAMES))))
_AFTER_TITLE = re.compile(r"(?<!\w)(?i:господ|госпож|директор|менеджер|управляющ|учител|доктор|врач|професс|капитан|начальник|инспектор|генерал|мастер|хозя|адвокат|мисс|мистер|барышн|девиц|дяд|т[её]т|молод)\w*\s+"
                          r"(?P<name>[А-ЯЁ][а-яё]+)(?![\w-]|\s+[А-ЯЁ])")


def wrong_surname(source: str, translation: str) -> tuple[str, str, str] | None:
    """The surname with its title in the simplified original, how Russian writes it and the other surname in the translation."""
    source = source.translate(_TRADITIONAL)
    titled = list(_TITLED.finditer(source))
    if len(titled) != 1:
        return None
    surname = titled[0]["surname"]
    usual = surname_spelling(surname)
    words = [word.replace("ё", "е") for word in re.findall(r"(?<!\w)[А-ЯЁ][а-яё]+", translation)]
    if usual is None or any(declined(word, form) for word in words for form in (usual, *(usual.replace("э", "е"),))):
        return None
    for found in _AFTER_TITLE.finditer(translation):
        name = found["name"]
        if (other := next((sign for sign in SURNAMES if sign not in source and (spelled := surname_spelling(sign)) is not None
                                                 and declined(name.replace("ё", "е"), spelled)), None)) is not None and other != surname:
            return source[titled[0].start("surname"):titled[0].end()], usual, name
    return None


# So many paragraphs with a name settle how it is written, and this many times fewer look like a slip.
_SETTLED_NAME, _RARER = 5, 4
# The share of these paragraphs whose original must have the characters that are taken for the name.
_SAME_CHARACTERS = 0.8
# Words that begin a sentence before a name and look like a Chinese syllable: «Но Сюй Фэн молчал».
OPENING = frozenset("А Во Вы Да До Же За И К Ко Мы На Не Ни Но Ну О Он Она Они Оно По Со Та Там Те То Ту Тут Ты У Уж Чей Чья Эй Эта Эти Это Я".split())


@dataclass(frozen=True)
class NameSlip(Generic[Place]):
    place: Place
    term: str
    name: str
    written: str
    # Paragraphs with the usual spelling.
    usual: int


class LearnedNames(Generic[Place]):
    """How the book itself writes the people whom its glossary lacks: «Сюй Фэн» in thirty places, «Сюй Фэнь» in one."""

    def __init__(self, glossary: Mapping[str, str]) -> None:
        self.glossary = glossary
        self.known = {ru.replace("ё", "е") for ru in glossary.values()}
        # The surname and the given name as written → the originals and the places of their paragraphs.
        self.written: dict[tuple[str, str], list[tuple[str, Place]]] = defaultdict(list)
        self.sources: list[str] = []
        # The names that the whole book has in an English spelling, «Чен Вей», and how Russian books write them.
        self.unusual: list[tuple[str, str, str]] = []

    def read(self, text: str, source: str, place: Place) -> None:
        self.sources.append(source)
        here: set[tuple[str, str]] = set()
        for match in CAPITALISED.finditer(text):
            run = WORDS.split(match[0].replace("ё", "е"))
            here.update(pair for pair in zip(run, run[1:]) if pair[0] not in OPENING
                        and all(SYLLABLES.fullmatch(word) or from_english(word.casefold()) is not None for word in pair))
        for pair in here:
            self.written[pair].append((source, place))

    def _characters(self, sources: list[str], pair: tuple[str, str]) -> str | None:
        """The Chinese name that these originals share."""
        found: Counter[str] = Counter()
        for source in sources:
            plain = source.translate(TRADITIONAL).translate(_TRADITIONAL)
            found.update({source[start:start + length] for start, char in enumerate(plain)
                          for length in ((3, 4) if plain[start:start + 2] in DOUBLE_SURNAMES
                                         else (2, 3) if char in SURNAMES and plain[max(0, start - 1):start + 1] not in DOUBLE_SURNAMES else ())
                          if start + length <= len(source) and all(map(HAN.fullmatch, source[start:start + length]))})
        # What the rest of the book has as often is a companion of this person or a common word.
        best = [term for term, amount in found.items() if amount >= len(sources) * _SAME_CHARACTERS
                and amount * 2 >= sum(term in source for source in self.sources)]
        # 徐峰 is in every place that has 徐峰说, and 徐子峰 says more than 徐子. «Е Фань» is two characters, not 叶凡走.
        surname, given = (syllable_counts(from_english(word) or word) for word in map(str.casefold, pair))
        lengths = {first + second for first in surname for second in given}
        # 龙走 of 王龙走了 is as frequent as 王龙, but nobody of the name is «Ван»; the first one in the text is the likelier.
        written = from_english(pair[0].casefold()) or transcription(pair[0].casefold())

        def rank(term: str) -> tuple[int, bool, bool, int, int]:
            plain = _simplified(term).translate(_TRADITIONAL)
            usual = surname_spelling(plain[:2] if plain[:2] in DOUBLE_SURNAMES else plain[0])
            return found[term], len(term) in lengths, usual is not None and usual.casefold() == written, len(term), -sources[0].find(term)

        return max(best, key=rank) if best else None

    def slips(self) -> Iterator[NameSlip[Place]]:
        names = sorted(self.written, key=lambda pair: (-len(self.written[pair]), pair))
        families: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for pair in names:
            families[pair[0]].append(pair)
        # «Чена Вея» beside «Чен Вей» as well as «Чен Вея».
        alike: dict[str, list[str]] = defaultdict(list)
        for surname in families:
            alike[surname[0]].append(surname)
        surnames = {surname: [other for other in alike[surname[0]] if declined(other, surname)] for surname in families}
        forms = {pair: [other for surname in surnames[pair[0]] for other in families[surname] if declined(other[1], pair[1])]
                 for pair in names}
        amounts = {pair: sum(len(self.written[form]) for form in forms[pair]) for pair in names}
        # «Сюй Фэна» could be a name of its own, but beside «Сюй Фэн» it is one of its forms.
        taken: set[tuple[str, str]] = set()
        for pair in sorted(names, key=lambda pair: (-amounts[pair], -len(self.written[pair]), pair)):
            name = " ".join(pair)
            if amounts[pair] < _SETTLED_NAME or pair in taken:
                continue
            taken.update(forms[pair])
            if name in self.known:
                continue
            rarer = [other for other in names if other not in forms[pair] and amounts[other] * _RARER <= amounts[pair]
                     and (other[0] == pair[0] and _misheard(other[1], pair[1])
                          # «Чжао» is a surname of its own in a book that has it more often.
                          or _misheard(other[0], pair[0]) and declined(other[1], pair[1])
                          and sum(len(self.written[one]) for one in families[other[0]]) < _SETTLED_NAME
                          and not any(ru.startswith(f"{other[0]} ") for ru in self.known))]
            term = self._characters([source for form in forms[pair] for source, _ in self.written[form]], pair)
            if term is None or term in self.glossary:
                continue
            plain = _simplified(term).translate(_TRADITIONAL)
            surname = plain[:2] if plain[:2] in DOUBLE_SURNAMES else plain[0]
            usual = full_spelling(plain, name) or usual_spelling(surname, name)
            # «Сунь Яна» may be the only form that the book has of «Сунь Ян».
            if usual is not None and not all(map(declined, pair, usual.split())):
                self.unusual.append((term, name, usual))
            for other in rarer:
                for source, place in self.written[other]:
                    if term in source:
                        yield NameSlip(place, term, name, " ".join(other), amounts[pair])
