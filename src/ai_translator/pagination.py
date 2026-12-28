"""A text made from the pages of a PDF or a paper book: the numbers and the headers of the pages stand among its lines."""

import re
from collections import Counter

_LETTER = re.compile("[\u3400-\u9fffА-Яа-яЁё]")
# 12 · - 12 - · 第12页 · 第 12 页 共 300 页 · 12/300
_PAGE_NUMBER = re.compile(r"[\s\f]*[-—–·•\[(（]*\s*第?\s*(\d{1,4})\s*[页頁]?\s*(?:[/／,，]?\s*共?\s*\d{1,4}\s*[页頁]?)?\s*[-—–·•\])）]*[\s\f]*")
_ENDS = tuple("。！？!?…”」』\"'）)》】～~：:.»")
# So many pages show that the numbers count pages, and this part of them stops in the middle of a sentence. The number
# of a chapter stands after a finished one.
_PAGES, _CUT = 5, 0.1
_LONGEST_HEADER = 40


def _plain(line: str) -> str:
    return re.sub(r"[\d\s\f]+", "", line)


def _numbered(lines: list[str]) -> list[int]:
    """The lines with the numbers of the pages, where they count one after another."""
    places = [(index, int(match[1])) for index, line in enumerate(lines)
              if len(line) <= 200 and (match := _PAGE_NUMBER.fullmatch(line.strip()))]
    kept = [place for place, *near in zip(places, [None, *places], [*places[1:], None])
            if any(other is not None and abs(other[1] - place[1]) == abs(step) and (other[1] - place[1]) * step > 0
                   for other, step in zip(near, (-1, 1)))]
    return [index for index, _ in kept] if len(kept) >= _PAGES and len(kept) >= 0.8 * len(places) else []


def _beside(lines: list[str], index: int, step: int) -> int | None:
    """The nearest line with text, no more than a few empty ones away."""
    for place in range(index + step, index + 5 * step, step):
        if not 0 <= place < len(lines):
            return None
        if lines[place].strip():
            return place
    return None


def without_pages(lines: list[str]) -> list[str]:
    """The lines without the numbers and the running headers of the pages, or the same lines when there are no pages."""
    dropped = page_lines(lines)
    return [line.lstrip("\f") for index, line in enumerate(lines) if index not in dropped] if dropped is not None else lines


def page_lines(lines: list[str]) -> set[int] | None:
    """The numbers and the running headers of the pages, with the empty lines where a sentence goes on, or None without pages."""
    numbers = _numbered(lines)
    breaks = sorted({*numbers, *(index for index, line in enumerate(lines) if line.startswith("\f"))})
    if len(breaks) < _PAGES:
        return None
    dropped = set(numbers)
    # What stands next to the breaks on many pages is a header or a footer: 雪夜 · 第一章 初见 · www.example.com
    around: Counter[str] = Counter()
    beside: dict[int, str] = {}
    # The first page has no break before it.
    for index in (-1, *breaks):
        starts = [index] if index >= 0 and index not in dropped and lines[index].strip() else []
        for place in (*starts, _beside(lines, index, 1), _beside(lines, index, -1)):
            if place is not None and place not in dropped and place not in beside and len(text := _plain(lines[place])) <= _LONGEST_HEADER:
                if text and not lines[place].rstrip().endswith(("。", "，", "”", "！", "？", ".", ",", "!", "?", "»")):
                    beside[place] = text
                    around[text] += 1
    everywhere = Counter(text for line in lines if len(line) <= 2 * _LONGEST_HEADER and (text := _plain(line)) in around)
    seen: set[str] = set()
    for place, text in sorted(beside.items()):
        # A sentence that the story likes to repeat stands inside the pages as well.
        if around[text] >= 3 and everywhere[text] <= around[text] + 1:
            # 第一章 初见 as a header repeats the heading, which stands first.
            if text in seen or not re.match("第.{1,6}[章节節回卷]", text):
                dropped.add(place)
            seen.add(text)
    cut = 0
    empty: set[int] = set()
    for index in breaks:
        before = next((place for place in range(index - 1, max(-1, index - 12), -1) if lines[place].strip() and place not in dropped), None)
        if before is None or not _LETTER.search(lines[before]) or lines[before].rstrip().endswith(_ENDS):
            continue
        cut += 1
        # The sentence goes on after the break.
        after = next((place for place in range(before + 1, min(len(lines), before + 24)) if lines[place].strip() and place not in dropped), None)
        if after is not None:
            empty.update(range(before + 1, after))
    if cut < max(2, _CUT * len(breaks)):
        return None
    return dropped | empty
