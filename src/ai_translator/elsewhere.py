"""The contrary word of a remark may stand for something else in the same sentence.

In 冰冷的水砸在肩上，他就是不肯起来 the word «подниматься» is that of 起来 and says nothing against 砸在.
"""

import re
from collections.abc import Iterator
from functools import cache

from .axes import ends
from .glosses import words_with_meaning
from .lexicon import places_of
from .numerals import Rows

_WORD = re.compile("[а-яё]{4,}")
# «Под» begins too many words to be the word itself.
_LEAST = 4


@cache
def _signs() -> Rows[tuple[re.Pattern[str], str]]:
    """The words of the original and the beginnings of the Russian ones: both ends of every quality."""
    return Rows((here, (re.compile(here), words)) for here, words in ends())


@cache
def _begun(words: str) -> re.Pattern[str]:
    return re.compile(rf"(?:{words})")


def _alike(word: str, other: str) -> bool:
    """The same word in another form: «поднялся» and «подняться»."""
    length = max(_LEAST, min(len(word), len(other)) - 2)
    return min(len(word), len(other)) >= _LEAST and word[:length] == other[:length]


def _long_enough(found: re.Match[str] | None) -> bool:
    return found is not None and found.end() >= _LEAST


def _named(source: str, word: str) -> Iterator[int]:
    """Where the original has a word of two characters or more for the Russian one."""
    for place, length, stem in places_of(source):
        if length > 1 and _long_enough(stem.match(word)):
            yield place
    for here, words in _signs().of(source):
        if _long_enough(_begun(words).match(word)):
            yield from (found.start() for found in here.finditer(source))
    for place, _, meaning in words_with_meaning(source):
        if any(_alike(word, other) for other in _WORD.findall(meaning)[:1]):
            yield place


def said_elsewhere(source: str, translation: str, start: int, end: int, written: str) -> bool:
    """Whether another word of the simplified ``source`` is the one that is ``written``, and stands more like it than the place of the remark."""
    words = _WORD.findall(written.lower())
    at = translation.lower().find(written.lower())
    if not words or at < 0 or words[0].startswith("не"):
        return False
    # What is said last is told last: the order of a sentence is mostly kept.
    share = at / len(translation)
    away = abs(start / len(source) - share)
    rest = f"{source[:start]}{'，' * (end - start)}{source[end:]}"
    return all(any(abs(place / len(source) - share) < away for place in _named(rest, word)) for word in words)
