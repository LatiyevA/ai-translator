"""A sentence of a paragraph that the translation leaves out, told by the plain words of which it has no trace."""

import re
from collections.abc import Sequence
from functools import cache
from math import log

from .glosses import meanings, words_with_meaning
from .lexicon import WEAK, anything, places_of, told_of
from .numerals import _simplified
from .sentences import chinese_sentences, paired_sentences, russian_sentences

_CHANCE = 0.25
_LEAST, _SHOWN, _LONGEST = 1.4, 40, 1500
# So many words without a trace tell that the text is another one, and so many strange ones that a sentence is.
_SURE, _STRANGE = 3.0, 4
# So many letters of Russian come for a character of Chinese in a full translation at the most; a longer one leaves nothing out.
_FULL, _USUAL, _MUCH = 3.6, 2.8, 3.4
_HAN, _LETTER = re.compile("[㐀-鿿]"), re.compile(r"[^\W\d_]")


def _cut(sentence: str) -> str:
    sentence = sentence.strip()
    return sentence if len(sentence) <= _SHOWN else sentence[:_SHOWN].rstrip() + "…"


def omitted_sentence(source: str, translation: str) -> str | None:
    """The first sentence of which the translation says nothing, though it speaks of the others."""
    if len(source) > _LONGEST or len(parts := chinese_sentences(source)) < 2 or len(_LETTER.findall(translation)) > _FULL * len(_HAN.findall(source)):
        return None
    told = [told_of(_simplified(part)) for part in parts]
    # Where the translation has a trace of each word.
    places = [[{match.start() for match in trace.finditer(translation)} for _, trace in words] for words in told]
    silent: list[str] = []
    said = known = 0
    for number, (part, words) in enumerate(zip(parts, told, strict=True)):
        # What another sentence speaks of as well is no trace of this one.
        others = set().union(*(place for row, found in enumerate(places) if row != number for place in found))
        weights = [0.4 if word in WEAK else 1 for word, _ in words]
        own = sum(weight for weight, place in zip(weights, places[number], strict=True) if place - others)
        if own <= _CHANCE * sum(weights) and sum(weights) >= _LEAST:
            silent.append(part)
        else:
            said, known = said + sum(map(bool, places[number])), known + len(words)
    if len(silent) != 1 or known < 2 or said < 0.5 * known:
        return None
    # Every sentence has one of its own, so this one is only told in other words.
    if len(pairs := paired_sentences(source, translation)) == len(parts) == len(russian_sentences(translation)) and all(one.strip() for one, _ in pairs):
        return None
    lost = silent[0].strip()
    # Without the sentence the lengths have to agree better than with it.
    here, there = len(_HAN.findall(source)), len(_LETTER.findall(translation))
    if (rest := here - len(_HAN.findall(lost))) < 1 or abs(log(there / rest / _USUAL)) > abs(log(there / here / _USUAL)) if there else True:
        return None
    return _cut(lost)


_CLAUSES = re.compile("[，。！？；：…,.!?;:“”]+[”’」』]*")
_RUSSIAN_CLAUSES = re.compile(r"[,.!?;:—…«»]+|\s(?:и|а|но)\s", re.IGNORECASE)
_WORD = re.compile(r"[а-яё]{3,}")
_PLAIN = frozenset("это что как так была был были было его она они ему все всё уже ещё тоже там тут где когда если себя себе сам сама нет для при под над без тот та те той том них ним них чем кто".split())
# A translation with fewer letters for a character than the first number is short enough to look for a loss in, and with fewer than the others it has surely lost something.
_SHORT, _TOO_SHORT, _FAR_TOO_SHORT, _WHOLE = 2.7, 2.12, 1.5, 3.0


def _traces(clause: str) -> list[tuple[list[re.Pattern[str]], float]]:
    """How the words of the ``clause`` that are known look in Russian, and what each of them weighs."""
    found: dict[tuple[int, int], tuple[list[re.Pattern[str]], float]] = {}
    for place, length, trace in places_of(clause):
        found[place, length] = [trace], 0.4 if clause[place:place + length] in WEAK else 1.0
    for place, length, meaning in words_with_meaning(clause):
        if stems := [word[:max(4, len(word) - 4)] for word in _WORD.findall(meaning.lower()) if len(word) > 3][:3]:
            known, weight = found.get((place, length), ([], 0.8))
            found[place, length] = [*known, re.compile(rf"(?<!\w)(?:{'|'.join(stems)})", re.IGNORECASE)], max(weight, 0.8)
    # The longer word holds the shorter ones in it, and they are traces of it as well.
    whole = [span for span in found if not any(other[1] > span[1] and other[0] <= span[0] and sum(span) <= sum(other) for other in found)]
    return [([trace for inner, (traces, _) in found.items() if span[0] <= inner[0] and sum(inner) <= sum(span) for trace in traces], found[span][1]) for span in whole]


def omitted_clause(source: str, translation: str) -> str | None:
    """A part of a sentence of which a translation that is too short says nothing."""
    simple = _simplified(source)
    here = len(_HAN.findall(simple))
    if not 16 <= here <= _LONGEST or (share := len(_LETTER.findall(translation)) / here) > _SHORT:
        return None
    clauses = [(clause, len(_HAN.findall(clause)), _traces(clause)) for clause in _CLAUSES.split(simple) if len(_HAN.findall(clause)) > 2]
    if len(clauses) < 2:
        return None
    least = 1.8 if share > 2.6 else 1.2 if share > 2.2 else 0.6 if share > 1.8 else 0
    lost, most = "", -1.0
    for clause, size, traces in clauses:
        weight, told = sum(weight for _, weight in traces), sum(weight for words, weight in traces if any(trace.search(translation) for trace in words))
        if weight >= least and told <= _CHANCE * weight and size < 0.75 * here and weight - told > most \
                and abs(log(share * here / (here - size) / _WHOLE)) < abs(log(max(share, 0.1) / _WHOLE)) + 0.1:
            lost, most = clause, weight - told
    if not lost:
        return None
    if here < 18 or share > _TOO_SHORT:
        # Words that nothing in the original explains may be those of the clause.
        known = [trace for _, _, traces in clauses for words, _ in traces for trace in words]
        for part in _RUSSIAN_CLAUSES.split(translation):
            if any(word not in _PLAIN for word in _WORD.findall(part.lower())) and not any(trace.search(part) for trace in known):
                return None
    start = simple.find(lost)
    return _cut(source[start:start + len(lost)] if len(simple) == len(source) else lost)


_PIECES = re.compile(r"(?<=[,.!?;:…])»?\s+(?:—\s)?|\s—\s")
_COUNTING = re.compile("перв|втор|трет|четв|четыр|пят|шест|сем|восем|вось|девят|десят|сорок|сто|тысяч|двадц|тридц|одинн|двен|раз")
_LONG = 3.2


@cache
def _meant() -> frozenset[str]:
    """How the Russian words begin that are the meaning of some Chinese one."""
    return frozenset(word[:max(4, len(word) - 3)] for meaning in meanings() for word in _WORD.findall(meaning.lower()) if len(word) > 3)


def _is_meant(word: str) -> bool:
    return any(word[:length] in _meant() for length in range(4, len(word) + 1)) or anything().match(word) is not None


_SMALL = re.compile("[的了是在我你他她它们这那有和与就都也还又把被让给对从到上下里中一二三四五六七八九十两几个只不没无过着地得很太最更再才刚已会能要想说道来去起出进回开之其而但却所以于可若则且或吗呢吧啊大小多少好人天年月日时候后前面头子儿些样种次点向往跟比等每各某此自己位名条件块口张把根座间家]")
_MAY_BE_UNKNOWN = 3


def _unknown(source: str) -> str:
    """The ``source`` without the words of which the meaning is known."""
    left = list(source)
    for place, length, _ in [*places_of(source), *words_with_meaning(source)]:
        left[place:place + length] = " " * length
    return "".join(left)


_YEARS = re.compile(r"(?<!\w)(?:год\w*|лет|раз\w?|дн[яеёй]\w*|сут\w+|час\w*|два|две|три|четыре|пять|шесть|семь|восемь|девять|десять)(?!\w)")
_NUMERAL = re.compile("[0-9一二三四五六七八九十百千万两半几]")


def added_clause(source: str, translation: str) -> str | None:
    """A part of a sentence of which the original says nothing, in a translation that is longer than usual."""
    simple = _simplified(source)
    here, there = len(_HAN.findall(simple)), len(_LETTER.findall(translation))
    if not 10 <= here <= _LONGEST or there < _LONG * here or len(parts := [part for part in _PIECES.split(translation) if part.strip()]) < 2:
        return None
    clauses = [_traces(clause) for clause in _CLAUSES.split(simple) if len(_HAN.findall(clause)) > 2]
    known = [trace for traces in clauses for words, _ in traces for trace in words]
    # A word that is not known may be the very one that the clause renders: 求 of 都来求她.
    if len(_HAN.findall(_SMALL.sub("", _unknown(simple)))) > _MAY_BE_UNKNOWN:
        return None
    for number, part in enumerate(parts):
        strange = [word for word in _WORD.findall(part.lower()) if len(word) > 3 and word not in _PLAIN and not _COUNTING.match(word)]
        if len(strange) < 3 or _YEARS.search(part.lower()) and _NUMERAL.search(simple) or sum(map(_is_meant, strange)) < 2 or any(trace.search(part) for trace in known):
            continue
        rest = " ".join(parts[:number] + parts[number + 1:])
        # A clause that nothing else stands for is told by this very part in other words.
        if abs(log(max(len(_LETTER.findall(rest)) / here, 0.1) / _WHOLE)) < abs(log(there / here / _WHOLE)) \
                and all(sum(weight for _, weight in traces) >= 0.8 and any(trace.search(rest) for words, _ in traces for trace in words) for traces in clauses):
            return _cut(part.strip(" «»,.:;—"))
    return None


def much_shorter(source: str, translation: str) -> bool:
    """Whether a translation has so few letters that a part of the original is surely missing, though it cannot be told which."""
    signs = _HAN.findall(source)
    # A number is short in figures, and a long laugh is short in any language.
    return len(signs) >= 20 and len(set(signs)) > 0.6 * min(len(signs), 60) and not re.search("[0-9]", translation) \
        and len(_LETTER.findall(translation)) < _FAR_TOO_SHORT * len(signs)


def _weight(words: Sequence[tuple[str, re.Pattern[str]]]) -> float:
    return sum(0.4 if word in WEAK else 1 for word, _ in words)


def _spoken_of(words: Sequence[tuple[str, re.Pattern[str]]], translation: str) -> bool:
    return sum(0.4 if word in WEAK else 1 for word, trace in words if trace.search(translation)) >= max(1, 0.5 * _weight(words))


def another_text(source: str, translation: str) -> str | None:
    """A translation, or a sentence of it, that has not a word of its original: the answer to another paragraph."""
    if len(source) > _LONGEST or not translation:
        return None
    for ours, theirs in ((source, translation), *paired_sentences(source, translation)):
        words = told_of(_simplified(ours))
        if _weight(words) >= _SURE and not any(trace.search(translation) for _, trace in words) \
                and not any(trace.search(translation) for traces, _ in _traces(_simplified(ours)) for trace in traces):
            return _cut(theirs)
    return None


# 没想到 turns into a sentence of its own: «Кто бы мог подумать, что их расхватают за утро».
_SURPRISE = re.compile("没想到|想不到|谁知|谁料|不料|岂料|哪知|哪晓得|谁曾想|不曾想|竟|出乎意料")
_SURPRISED = re.compile(r"кто\s+(?:бы|ж|же|мог)|не\s+тут-то|никто\s+(?:и\s+)?не\s+(?:ожид|дума|предпол)|как\s+оказалось|неожидан|вопреки|к\s+(?:его|её|их|всеобщему)\s+\w*удивл|подумать\s+только|вот\s+только", re.IGNORECASE)


def added_sentence(source: str, translation: str) -> str | None:
    """A sentence of the translation about things of which the original says nothing."""
    if len(source) > _LONGEST or len(parts := russian_sentences(translation)) < 2:
        return None
    here, there = len(_HAN.findall(source)), len(_LETTER.findall(translation))
    if there < _MUCH * here or not here or len(parts) <= len(chinese_sentences(source)):
        return None
    words = told_of(_simplified(source))
    strange: list[str] = []
    explained = 0
    for part in parts:
        # A weak word may be there by chance: «читала» of the letter has nothing to do with 看 of the snow.
        known = sum(0.4 if word in WEAK else 1 for word, trace in words if trace.search(part))
        if known < 0.5 and not (_SURPRISED.search(part) and _SURPRISE.search(source)) and len({match[0].lower() for match in anything().finditer(part)}) >= _STRANGE + 5 * known:
            strange.append(part)
        elif known:
            explained += 1
    if len(strange) != 1 or not explained or explained < len(parts) - 1:
        return None
    # A free translation of one of the sentences looks the same, so each of them has to have a trace of its own among the others.
    others = " ".join(part for part in parts if part != strange[0])
    if not all(_spoken_of(told_of(_simplified(part)), others) for part in chinese_sentences(source)):
        return None
    rest = there - len(_LETTER.findall(strange[0]))
    return _cut(strange[0]) if rest and abs(log(rest / here / _USUAL)) <= abs(log(there / here / _USUAL)) else None
