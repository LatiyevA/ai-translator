"""Which chapter of a translation stands for which of its original, when the numbers of the two do not agree."""

from collections import Counter
from collections.abc import Sequence
from math import log, sqrt

# A pair of chapters is worth its likeness above this; two chapters of one novel share some words anyway.
_USUAL = 0.25
# So far from the place that the lengths of the books suggest a chapter is looked for.
_NEAR = 30
# The same number speaks for a pair of short chapters that share little.
_SAME_NUMBER = 0.06
# With so many chapters nearer to another one than to that of their number, the numbers lie.
_WRONG_SHARE, _NEARER = 0.05, 1.25
_ASKED = 12
# One chapter for two is like both of them together more than like either.
_JOINED = 0.01
# A translation a fifth longer or shorter than usual is still usual.
_LENGTH, _FREE = 0.15, 0.2

Vector = dict[str, float]


class Likeness:
    """How much the chapters of both books speak of the same things; a thing of every chapter says little."""

    def __init__(self, source: Sequence[Counter[str]], translation: Sequence[Counter[str]], lengths: tuple[Sequence[float], Sequence[float]]):
        # As many letters as each chapter of the original should have in Russian, and as many as those of the translation have.
        self.lengths = lengths
        amounts = [Counter(thing for chapter in side for thing in chapter) for side in (source, translation)]
        # A thing must be known in both books, and it is worth the more, the fewer chapters have it.
        worth = {thing: log(1 + len(source) / amounts[0][thing]) * log(1 + len(translation) / amounts[1][thing]) for thing in amounts[0].keys() & amounts[1].keys()}
        self.source, self.translation = ([{thing: sqrt(count) * worth[thing] for thing, count in chapter.items() if thing in worth} for chapter in side] for side in (source, translation))
        self._sizes = [[sum(value * value for value in chapter.values()) for chapter in side] for side in (self.source, self.translation)]

    def of(self, one: Sequence[int], other: Sequence[int]) -> float:
        """The cosine between some chapters of the original and some of the translation."""
        common = sum(_dot(self.source[left], self.translation[right]) for left in one for right in other)
        sizes = [sum(self._sizes[side][place] for place in places) + (2 * _dot(vectors[places[0]], vectors[places[1]]) if len(places) == 2 else 0.0)
                 for side, (places, vectors) in enumerate(((one, self.source), (other, self.translation)))]
        return common / sqrt(sizes[0] * sizes[1]) if all(sizes) else 0.0


    def worth(self, one: Sequence[int], other: Sequence[int]) -> float:
        """The same with the lengths: half a chapter is no translation of a whole one, however many rare things it names."""
        ours, theirs = (sum(side[place] for place in places) + 1 for side, places in zip(self.lengths, (one, other), strict=True))
        return self.of(one, other) - _LENGTH * max(0.0, abs(log(theirs / ours)) - _FREE)


def _dot(one: Vector, other: Vector) -> float:
    if len(one) > len(other):
        one, other = other, one
    return sum(value * other[thing] for thing, value in one.items() if thing in other)


def numbers_lie(like: Likeness, pairs: Sequence[tuple[int, int]]) -> bool:
    """Whether chapters of one number speak of other things than their neighbours do."""
    amount = len(like.translation)
    if len(pairs) < 2:
        return False
    wrong = 0
    for one, other in pairs:
        own = like.of((one,), (other,))
        wrong += any(like.of((one,), (place,)) > max(own, _USUAL) * _NEARER for place in range(other - 2, other + 3) if place != other and 0 <= place < amount)
    if wrong > max(1, _WRONG_SHARE * len(pairs)) or 2 * len(pairs) < min(len(like.source), amount):
        return True
    # The translation may begin in the middle of the original and count from one: a few chapters are looked for everywhere.
    some = pairs[::max(1, len(pairs) // _ASKED)]
    elsewhere = sum(max(like.of((place,), (other,)) for place in range(len(like.source))) > max(like.of((one,), (other,)), _USUAL) * _NEARER for one, other in some)
    return elsewhere > len(some) / 3


def paired_by_words(like: Likeness, source: Sequence[int | None], translation: Sequence[int | None]) -> list[tuple[int, int]]:
    """The chapters that begin together, found by what they speak of. One of either book may stand for two of the other.

    ``source`` and ``translation`` are the numbers that the chapters have.
    """
    rows, columns = len(like.source), len(like.translation)
    best: list[dict[int, tuple[float, int, int]]] = [{} for _ in range(rows + 1)]
    for row in range(rows + 1):
        # The translation goes along with the original, or its chapters are longer or shorter throughout, or it stops early.
        middles = {row, row * columns // rows, row + columns - rows}
        for column in sorted({place for middle in middles for place in range(max(0, middle - _NEAR), min(columns, middle + _NEAR) + 1)}):
            chosen = (0.0, 0, 0)
            for take, give in ((1, 0), (0, 1), (1, 1), (1, 2), (2, 1)):
                before = best[row - take].get(column - give) if row >= take and column >= give else None
                if before is None:
                    continue
                price = before[0]
                if take and give:
                    first, second = range(row - take, row), range(column - give, column)
                    price += like.worth(first, second) - _USUAL - (_JOINED if take + give == 3 else 0.0) + _SAME_NUMBER * (source[first[0]] is not None and source[first[0]] == translation[second[0]])
                if price > chosen[0] or not chosen[1] + chosen[2]:
                    chosen = price, take, give
            best[row][column] = chosen
    pairs = []
    row, column = rows, max(best[rows], key=lambda place: (best[rows][place][0], place))
    while row and column:
        _, take, give = best[row][column]
        row, column = row - take, column - give
        if take and give:
            pairs.append((row, column))
    return pairs[::-1]
