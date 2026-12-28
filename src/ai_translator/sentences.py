"""Which sentence of a translation says which sentence of the original, so that each is judged by its own words."""

import re
from functools import lru_cache

from .lexicon import things_here, things_there
from .numerals import _simplified

_CHINESE = re.compile(r"[^。！？!?…；;]*[。！？!?…；;]+[”」』’）)》]*|[^。！？!?…；;]+$")
_RUSSIAN = re.compile(r".*?[.!?…]+[»”\")]*(?=\s|$)|.+$", re.DOTALL)
# “别去！”他说。 is one sentence, as «— Не ходи! — сказал он.» is.
_SPEAKER = re.compile("^[^，。！？“「]{0,12}(?:说|道|问|喊|叫|答|笑|骂|哼|嚷|吼|叹|想)")
_GOES_ON = re.compile(r"^\s*(?:[—–-]\s*)?[а-яё]")
_LONGEST, _MOST = 2000, 40
_LETTERS = re.compile(r"[^\W\d_]|\d")
# Merging two sentences into one is less likely than keeping them; a pair of other lengths is less likely still.
_MERGED = 0.35
_UNLIKE = 2.2
# How much the same things in both weigh at the most.
_THINGS = 0.9


def _split(text: str, sentence: re.Pattern[str], goes_on: re.Pattern[str], closing: str) -> list[str]:
    parts: list[str] = []
    for part in sentence.findall(text):
        if not part.strip():
            continue
        if parts and goes_on.search(part) and (not closing or parts[-1].rstrip()[-1] in closing):
            parts[-1] += part
        else:
            parts.append(part)
    return parts


def chinese_sentences(text: str) -> list[str]:
    return _split(text, _CHINESE, _SPEAKER, "”」』")


def russian_sentences(text: str) -> list[str]:
    return _split(text, _RUSSIAN, _GOES_ON, "")


def _length(text: str) -> int:
    return len(_LETTERS.findall(text)) + 1


@lru_cache(maxsize=64)
def paired_sentences(source: str, translation: str) -> tuple[tuple[str, str], ...]:
    """The sentences of a paragraph side by side, one or two to a pair. Empty when they cannot be told apart for sure."""
    if len(source) > _LONGEST or len(translation) > 4 * _LONGEST:
        return ()
    ours, theirs = chinese_sentences(source), russian_sentences(translation)
    if not 2 <= len(ours) <= _MOST or not 2 <= len(theirs) <= _MOST or not len(ours) <= 2 * len(theirs) <= 4 * len(ours):
        return ()
    here, there = [_length(part) for part in ours], [_length(part) for part in theirs]
    # A character of Chinese makes so many letters of Russian in this paragraph.
    rate = sum(there) / sum(here)

    our_things, their_things = [things_here(_simplified(part)) for part in ours], [things_there(part) for part in theirs]

    def cost(first: int, down: int, second: int, across: int) -> float:
        wanted, other = sum(here[first:first + down]) * rate, sum(there[second:second + across])
        common = frozenset().union(*our_things[first:first + down]) & frozenset().union(*their_things[second:second + across])
        return abs(wanted - other) / (wanted + other + 6) - min(_THINGS, 0.3 * len(common))

    best: dict[tuple[int, int], tuple[float, tuple[int, int]]] = {(0, 0): (0.0, (0, 0))}
    for row in range(len(ours) + 1):
        for column in range(len(theirs) + 1):
            if (told := best.get((row, column))) is None:
                continue
            for down, across in ((1, 1), (1, 2), (2, 1)):
                if (end := (row + down, column + across)) and end[0] <= len(ours) and end[1] <= len(theirs):
                    total = told[0] + cost(row, down, column, across) + (_MERGED if down != across else 0)
                    if end not in best or total < best[end][0]:
                        best[end] = total, (row, column)
    place = len(ours), len(theirs)
    if place not in best:
        return ()
    pairs: list[tuple[str, str]] = []
    while place != (0, 0):
        before = best[place][1]
        one, other = sum(here[before[0]:place[0]]) * rate, sum(there[before[1]:place[1]])
        if max(one, other) > _UNLIKE * min(one, other) + 12:
            return ()
        pairs.append(("".join(ours[before[0]:place[0]]), "".join(theirs[before[1]:place[1]]).strip()))
        place = before
    return tuple(reversed(pairs))


def said_near(source: str, translation: str, start: int, word: re.Pattern[str]) -> bool:
    """Whether the word stands in the translation of the sentence with this place: another sentence may well speak of something else."""
    end = 0
    for one, other in paired_sentences(source, translation):
        end += len(one)
        if start < end:
            return word.search(other) is not None
    return True
