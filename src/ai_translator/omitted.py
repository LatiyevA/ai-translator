"""A sentence of a paragraph that the translation leaves out, told by the plain words of which it has no trace."""

import re
from collections.abc import Sequence
from math import log

from .lexicon import WEAK, anything, told_of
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
        if _weight(words) >= _SURE and not any(trace.search(translation) for _, trace in words):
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
