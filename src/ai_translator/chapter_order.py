"""Chapters that a ready translation has in another order than its original."""

from bisect import bisect_left
from collections.abc import Sequence
from itertools import pairwise

# With more chapters out of place the numbers mean something else.
_MOVED_SHARE = 0.3


def _chapters(numbers: Sequence[int | None]) -> dict[int, range] | None:
    """The number of every chapter and its paragraphs, None when a number comes twice."""
    starts = [place for place, number in enumerate(numbers) if number is not None]
    found = {number: range(start, end) for start, end in pairwise([*starts, len(numbers)]) if (number := numbers[start]) is not None}
    return found if len(found) == len(starts) else None


def _in_place(places: Sequence[int]) -> set[int]:
    """The longest part of the places that goes up."""
    least: list[int] = []
    behind: list[int] = []
    longest: list[int] = []
    for number, place in enumerate(places):
        size = bisect_left([places[other] for other in least], place)
        behind.append(least[size - 1] if size else -1)
        least[size:size + 1] = [number]
    number = least[-1] if least else -1
    while number >= 0:
        longest.append(number)
        number = behind[number]
    return {places[number] for number in longest}


def as_translated(source: Sequence[int | None], translation: Sequence[int | None]) -> tuple[list[int], dict[int, tuple[int | None, int | None]]] | None:
    """The places of the paragraphs of the original in the order of the translation, and the chapters out of place
    with the ones before them in the translation and in the original.

    Both sides are given by the numbers of the chapters that their paragraphs open. None when the order is the same.
    """
    ours, theirs = _chapters(source), _chapters(translation)
    if ours is None or theirs is None:
        return None
    order = {number: place for place, number in enumerate(ours)}
    common = [number for number in theirs if number in ours]
    kept = _in_place([order[number] for number in common])
    moved = [number for number in common if order[number] not in kept]
    if not moved or len(moved) > _MOVED_SHARE * len(common):
        return None
    before, earlier = ({number: after for after, number in pairwise([None, *side]) if number is not None} for side in (common, ours))
    numbers: list[int] = [number for number in ours if number not in moved]
    # Every chapter that has moved goes behind the one that it follows in the translation.
    for number in moved:
        after = before[number]
        numbers.insert(numbers.index(after) + 1 if after is not None else 0, number)
    first = min(chapter.start for chapter in ours.values())
    return [*range(first), *(place for number in numbers for place in ours[number])], {number: (before[number], earlier[number]) for number in moved}
