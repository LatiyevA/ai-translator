"""A sentence of a paragraph that the translation leaves out, told by the plain words of which it has no trace."""

import re
from math import log

from .lexicon import told_of
from .numerals import _simplified
from .sentences import chinese_sentences

# Words that Russian leaves unsaid or says in many ways prove less.
_WEAK = frozenset("来去走说人打头看想给心手放带拿家做花水路高长老快新")
_CHANCE = 0.25
_LEAST, _SHOWN, _LONGEST = 1.4, 24, 1500
# So many letters of Russian come for a character of Chinese in a full translation at the most; a longer one leaves nothing out.
_FULL, _USUAL = 3.6, 2.8
_HAN, _LETTER = re.compile("[㐀-鿿]"), re.compile(r"[^\W\d_]")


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
        weights = [0.4 if word in _WEAK else 1 for word, _ in words]
        own = sum(weight for weight, place in zip(weights, places[number], strict=True) if place - others)
        if own <= _CHANCE * sum(weights) and sum(weights) >= _LEAST:
            silent.append(part)
        else:
            said, known = said + sum(map(bool, places[number])), known + len(words)
    if len(silent) != 1 or known < 2 or said < 0.5 * known:
        return None
    lost = silent[0].strip()
    # Without the sentence the lengths have to agree better than with it.
    here, there = len(_HAN.findall(source)), len(_LETTER.findall(translation))
    if (rest := here - len(_HAN.findall(lost))) < 1 or abs(log(there / rest / _USUAL)) > abs(log(there / here / _USUAL)) if there else True:
        return None
    return lost if len(lost) <= _SHOWN else lost[:_SHOWN] + "…"
