"""The names that a ready translation uses, found by where they stand in the original: a glossary for the next volume without a model."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping

from .markup import HAN
from .names import CAPITALISED, OPENING, SYLLABLES, WORDS, declined
from .numerals import _simplified
from .palladius import syllable_counts, transcription

_SENTENCE_START = re.compile(r"(?:^|[.!?…:]|[—–«„“\"(\[【《*])\s*$")
# A name in so many paragraphs is not a chance, and the original must have the characters in this share of them.
_OFTEN, _TOGETHER = 3, 0.75
# The translation may say «он», but a word that it leaves out nearly everywhere is another word.
_NAMED = 0.3
_LONGEST_TERM = 4


# No name has these: 了洛 is a half of 到了洛阳.
_NO_NAME = "的了着是在他她它我你们这那就都也不没和跟到被把让对向说道去来"


def _characters(words: tuple[str, ...]) -> frozenset[int]:
    """How many characters the name may have in the original."""
    counts = frozenset((0,))
    for word in words:
        plain = word.casefold()
        counts = frozenset(before + here for before in counts for here in syllable_counts(transcription(plain) or plain))
    return counts


def _written(text: str) -> dict[tuple[str, ...], bool]:
    """The words that may be a Chinese name → whether they stand inside a sentence."""
    found: dict[tuple[str, ...], bool] = {}
    for match in CAPITALISED.finditer(text):
        words = WORDS.split(match[0].replace("ё", "е"))
        inside = _SENTENCE_START.search(text[max(0, match.start() - 8):match.start()]) is None
        if not inside and len(words) > 1 and words[0] in OPENING:
            words, inside = words[1:], True
        if len(words) <= 3 and all(map(SYLLABLES.fullmatch, words)):
            found[tuple(words)] = found.get(tuple(words), False) or inside
    return found


def _terms(source: str) -> set[str]:
    return {run[start:stop] for run in re.findall(f"(?:(?![{_NO_NAME}]){HAN.pattern})+", source) for start in range(len(run))
            for stop in range(start + 2, min(len(run), start + _LONGEST_TERM) + 1)}


def learned_glossary(pairs: Iterable[tuple[str, str]], known: Mapping[str, object]) -> dict[str, str]:
    """Characters → the name as the translation writes it, for every name that ``known`` lacks, the most frequent first."""
    places: dict[tuple[str, ...], list[int]] = defaultdict(list)
    inside: set[tuple[str, ...]] = set()
    sources: list[set[str]] = []
    texts: list[tuple[str, str]] = []
    amounts: Counter[str] = Counter()
    for source, translation in pairs:
        for words, sure in _written(translation).items():
            places[words].append(len(sources))
            if sure:
                inside.add(words)
        plain = _simplified(source)
        sources.append(_terms(plain))
        texts.append((source, plain))
        amounts.update(sources[-1])
    alike: dict[tuple[int, str], list[tuple[str, ...]]] = defaultdict(list)
    for words in places:
        alike[len(words), words[0][0]].append(words)
    forms = {words: [other for other in alike[len(words), words[0][0]] if all(map(declined, other, words))] for words in places}
    used = {words: {place for form in forms[words] for place in places[form]} for words in places}
    found: dict[str, tuple[int, str]] = {}
    taken: set[tuple[str, ...]] = set()
    # «Сюй Фэн» has all its forms with it, so it comes before «Сюй Фэна», and the shorter of two is the name itself.
    for words in sorted(places, key=lambda words: (-len(used[words]), sum(map(len, words)), words)):
        here = used[words]
        if words in taken or len(here) < _OFTEN or not inside.intersection(forms[words]):
            continue
        taken.update(forms[words])
        together = Counter(term for place in here for term in sources[place])
        lengths = _characters(words)
        best = sorted(((amount, -amounts[term], term) for term, amount in together.items() if len(term) in lengths
                       and amount >= max(_OFTEN, len(here) * _TOGETHER) and amount >= amounts[term] * _NAMED), reverse=True)
        # Two terms that always stand together leave no way to tell which is the name.
        if best and (len(best) == 1 or best[0][:2] != best[1][:2]):
            amount, _, term = best[0]
            if amount > found.get(term, (0, ""))[0]:
                found[term] = amount, " ".join(words)
    def as_in_book(term: str) -> str:
        source, plain = next(text for text in texts if term in text[1])
        return source[plain.index(term):plain.index(term) + len(term)] if len(source) == len(plain) else term

    skipped = {_simplified(term) for term in known}
    return {as_in_book(term): name for term, (_, name) in sorted(found.items(), key=lambda item: (-item[1][0], item[0])) if term not in skipped}
