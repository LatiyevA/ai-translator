"""Checks a translation made by anyone against its original: the paragraphs are paired by chapters, lengths and signs, no model is asked."""

import re
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from difflib import SequenceMatcher
from functools import cached_property
from itertools import count, pairwise
from math import sqrt
from pathlib import Path

from .added_lines import added_lines, left_out, told_once
from .chapter_order import as_translated
from .chapter_pairs import Likeness, numbers_lie, paired_by_words
from .contents import disguised
from .ebook import Novel, Original, Picture
from .footnotes import without_marks
from .formats import Unit, read_book
from .gender import GenderUse
from .glosses import explained, plain
from .lexicon import things_here, things_there
from .markup import HAN
from .mending import MENDABLE
from .numerals import NUMBER, _integer, _simplified
from .own_words import slips_beside
from .people import People
from .joining import chapters_of, is_archive, number_of
from .learning import learned_glossary
from .pairs import TABLES, read_pairs, table_cells, write_pairs, write_text_table, write_workbook
from .pagination import without_pages
from .paths import book_suffix
from .places_page import Doubt, write_page
from .pipeline import Glossary, Piece, _GroupResult, expand_glossary, glossary_notes, load_glossary, paragraph_doubts
from .proofreading import Proofreading, same_title
from .rearrange import novel_from_epub, novel_from_fb2, novel_from_fb2_zip
from .sentence_numbers import russian_numbers
from .site_words import russian_site_line
from .term_table import write_glossary
from .titles import Titles
from .together import for_each
from .txt_reading import MAX_TXT_BYTES, read_txt_document, russian_text
from .txt_structure import SIGNED_HEADING, txt_auto_title, txt_auto_titles
from .webpage import DOCUMENTS, PAGE_SUFFIXES, signed_lines, story_lines
from .wrapped import whole_paragraphs

_SOURCE_HEADING = re.compile(rf"第({NUMBER})[章回節节話话]")
_VOLUME = r"(?:(?:том|книга|часть|volume|vol\.?|book)\s+№?\s*(?:[0-9]{1,3}|[ivxlc]{1,7}|[а-яё]+)\s*[.,:;—–-]?\s+)?"
_HEADING = re.compile(rf"\W*{_VOLUME}(?:глава|гл\.|chapter|ch\.|часть|раздел|эпизод)\s*№?\s*([0-9]{{1,5}}|[ivxlc]{{1,7}}(?!\w)|(?<=\s)[а-яё]+(?:\s+[а-яё]+){{0,3}})", re.IGNORECASE)
# «Пятая глава», «5 глава. Снег», «5-я глава».
_TURNED = re.compile(r"\W*([0-9]{1,5}|[а-яё]+(?:\s+[а-яё]+){0,2})(?:-?[а-я]{1,2})?\s+глава\s*(?=$|[.:—–\])-])", re.IGNORECASE)
# «5. Снег» and 5、雪, only where the book itself says that it is a heading.
_NUMBERED = re.compile(r"\W*(?:0*([0-9]{1,5})\s*(?=[.、:：)）—–-]|$)|0+([0-9]{1,4})(?=\s))")
_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}
_LONGEST_HEADING, _SHORT_HEADING = 160, 80
_CYRILLIC = re.compile("[А-Яа-яЁё]")
_LETTER = re.compile("[А-Яа-яЁё\u3400-\u9fff]")
# How far from the straight line between two chapters the pairs may go.
_BAND, _NEAR = 40, 10
# How much the same things in both paragraphs weigh.
_THINGS = 4.0
# What it costs to leave a paragraph alone, to join two, and what a sign that only one side has adds.
_ALONE, _JOINED, _SIGN = 3.5, 2.5, 1.6
_THREE, _MIXED = 3.5, 4.5
# What it costs to say that the translation stops before the end of the original, however much is left.
_STOPPED = 3.0
# So many characters show how many letters this translation has for each.
_MEASURED = 100
_RATIOS = 2.6, 3.2, 4.0, 5.0, 6.0
# A longer book without chapters has enough to measure by, and every try takes its time.
_BRIEF = 1000
# Russian letters for a Chinese character: from a terse translation to a wordy one.
_LEAST_RATIO, _USUAL_RATIO, _MOST_RATIO = 1.5, 3.2, 6.0
# A paragraph of so many characters whose translation has less than this share of the usual letters has lost something.
_LONG, _SHORT_SHARE, _ENOUGH = 20, 0.4, 5
# Another translation of the same book leaves few paragraphs without a pair.
_SAME_BOOK = 0.5
# With less of the original paired, the two books hardly belong together.
_POOR_MATCH = 0.6
# So many paragraphs in a row are told of once.
_MISSING = 8
# A shorter line without an original, «***» or «12», says nothing.
_LEAST_ADDED = 10
# A shorter line, «Он кивнул.», may well come twice.
_TWICE = 25
# What a paragraph speaks of may be named in the paragraphs of the same batch.
_BATCH = 8
# So many remarks in one chapter say something about the chapter itself.
_CROWD = 5
KIND_NAMES = Proofreading.ATTENTION | {"not_translated": "абзацы без перевода", "not_in_original": "абзацы без оригинала", "chapters": "номера глав", "site_lines": "строки сайта", "spelling": "опечатки"}
PLACES = (".txt", ".html", ".xlsx", ".csv")
PLACE_COLUMNS = ("Глава", "Абзац", "Замечание", "Перевод", "Оригинал")


@dataclass(frozen=True)
class Paragraph:
    text: str
    # The number of the chapter for a line that opens one.
    opens: int | None = None
    # How deep a heading it is, also of a chapter without a number: 1 for the outermost ones and 0 for the text.
    heading: int = 0

    @property
    def begins(self) -> bool:
        return self.opens is not None or self.heading > 0


@dataclass(frozen=True)
class Pair:
    """Paragraphs that stand for each other; one side is empty when the other has nothing to match."""
    source: str
    translation: str
    # The last heading above, as the translation or the original has it, and the number of the paragraph of the translation.
    chapter: str
    place: int
    # Whether a chapter of the original begins here.
    opens: bool = False
    # A line of one side that the other has no need of: a plea for votes there or a note of the translator here.
    aside: bool = False
    # A line that the site or an advertiser has put into the translation.
    added: bool = False


def read_paragraphs(path: Path, encoding: str | None = None, *, originals: bool = False) -> list[Paragraph]:
    """Every paragraph of a book in either language; a line that opens a chapter knows its number.

    The original that a bilingual EPUB or FB2 sets apart from its translation is given only on request.
    """
    if path.is_file() and (advice := disguised(path)) is not None:
        raise ValueError(advice)
    if path.is_dir() or is_archive(path):
        return _of_chapters(path, encoding)
    suffix = book_suffix(path)
    if suffix == ".txt":
        return [item for item in _numbered([line.strip() for line in _chapter_lines(path, encoding)]) if item.text]
    if suffix in TABLES:
        # The pairs of --save-pairs or of a translator's memory.
        rows = read_pairs(path)
        return [item for item in _numbered([text.strip() for _, source, translation in rows for text in ((source, translation) if originals else (translation,))]) if item.text]
    if path.suffix.lower() in PAGE_SUFFIXES:
        # Chinese pages carry a menu of the site, and a page or a document in Russian is taken whole.
        lines = _by_columns(signed_lines(path))
        if any(HAN.search(line) for line in lines) and path.suffix.lower() not in DOCUMENTS and not any(_CYRILLIC.search(line) for line in lines):
            lines = story_lines(path)
        return [item for item in _numbered(lines) if item.text]
    moment = datetime(2000, 1, 1, tzinfo=timezone.utc)
    if suffix == ".epub":
        novel: Novel = novel_from_epub(path, "", moment)
    elif suffix == ".fb2":
        novel = novel_from_fb2(path.read_bytes(), "", moment)
    elif suffix == ".fb2.zip":
        novel = novel_from_fb2_zip(path, "", moment)
    else:
        raise ValueError("Для проверки нужны книги TXT, EPUB, FB2, FB2.ZIP, DOCX, RTF, ODT, MD, HTML, PDF, MOBI или AZW3 или таблица пар CSV, XLSX или TMX.")
    found = []
    for section in novel.sections:
        if section.title:
            found.append(Paragraph(without_marks(section.title), _opens(section.title, True), max(1, section.level)))
        found += [Paragraph(without_marks(line)) for line in section.paragraphs if line and not isinstance(line, Picture if originals else (Original, Picture))]
    return found


def _of_chapters(source: Path, encoding: str | None) -> list[Paragraph]:
    """The same for a folder or an archive where every chapter is a file, in the original or as a team of translators puts them on its site."""
    lines: list[str] = []
    with chapters_of(source) as files:
        for path in files:
            chapter = [line.strip() for line in _chapter_lines(path, encoding)]
            opening = [line for line in chapter if line][:5]
            if not any(txt_auto_title(line) is not None or _opens(line, False) is not None for line in opening) and (number := number_of(path)) is not None:
                # The file names the chapter that its text does not.
                chapter.insert(0, f"第{number}章" if any(HAN.search(line) for line in opening) and not any(_CYRILLIC.search(line) for line in opening) else f"Глава {number}")
            lines += chapter
    if not lines:
        raise ValueError(f"В папке нет файлов TXT, страниц HTML или документов Word: {source}")
    return [item for item in _numbered(lines) if item.text]


def _chapter_lines(path: Path, encoding: str | None) -> list[str]:
    if path.suffix.lower() == ".txt":
        # A translation of twenty years ago is seldom in UTF-8.
        russian = _old_russian(path) if encoding is None else None
        return whole_paragraphs(_by_columns(without_pages(russian.splitlines()) if russian is not None else list(read_txt_document(path, encoding, fingerprint=False).lines)))
    if path.suffix.lower() in DOCUMENTS:
        return _by_columns(signed_lines(path))
    return _by_columns(story_lines(path) or story_lines(path, lambda line: _opens(line, False) is not None))


def _by_columns(lines: list[str]) -> list[str]:
    """A text with the original and the translation on one line, as in two columns of a table, with a line to each of them."""
    parts = [_two_columns(line) for line in lines]
    told = sum(bool(line.strip()) for line in lines)
    if told < 2 or sum(part is not None for part in parts) < 0.8 * told:
        return lines
    return [text for line, part in zip(lines, parts, strict=True) for text in (part or (line,))]


def _two_columns(line: str) -> tuple[str, str] | None:
    chinese, russian = [place.start() for place in HAN.finditer(line)], [place.start() for place in _CYRILLIC.finditer(line)]
    if not chinese or not russian:
        return None
    if chinese[-1] < russian[0]:
        gap = re.compile(r"[\s|]").search(line, chinese[-1], russian[0])
        cut = gap.start() if gap is not None else None
    elif russian[-1] < chinese[0]:
        cut = max((place.start() for place in re.compile(r"[\s|]").finditer(line, russian[-1], chinese[0])), default=None)
    else:
        return None
    return (line[:cut].strip(" \t|"), line[cut:].strip(" \t|")) if cut is not None else None


def _old_russian(path: Path) -> str | None:
    if path.stat().st_size > MAX_TXT_BYTES:
        return None
    data = path.read_bytes()
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return None if data.startswith((b"\xff\xfe", b"\xfe\xff")) else russian_text(data)
    return None


def _in_two_languages(found: Sequence[Paragraph]) -> bool:
    chinese = sum(HAN.search(item.text) is not None and _CYRILLIC.search(item.text) is None for item in found)
    russian = sum(_CYRILLIC.search(item.text) is not None for item in found)
    return min(chinese, russian) * 5 >= len(found) > 0


def read_original(path: Path, encoding: str | None = None) -> list[Paragraph]:
    """The paragraphs of a book in Chinese; of a bilingual one only those in Chinese."""
    found = read_paragraphs(path, encoding, originals=True)
    return [item for item in found if not _CYRILLIC.search(item.text)] if _in_two_languages(found) else read_paragraphs(path, encoding)


def bilingual(path: Path) -> bool:
    """Whether the book has the original beside its translation."""
    return _in_two_languages(read_paragraphs(path, originals=True))


def read_translation(path: Path) -> list[Paragraph]:
    """The paragraphs of a book in Russian. A bilingual one has the original under every paragraph, and an unfinished one after the last: they are left out."""
    found = read_paragraphs(path)
    russian = [item for item in found if _CYRILLIC.search(item.text) or not HAN.search(item.text)]
    if not any(_CYRILLIC.search(item.text) for item in russian):
        return found
    # A paragraph that stayed in Chinese among the others is told of as such.
    return russian if (len(found) - len(russian)) * 5 >= len(found) else found


def _numbered(lines: list[str]) -> list[Paragraph]:
    signed = {place: match for place, line in enumerate(lines) if (match := SIGNED_HEADING.fullmatch(line)) is not None and _LETTER.search(match[2])}
    if len(signed) >= 2:
        # «# Первый снег»: the sign says that it is a heading and is no part of it.
        found = _numbered([signed[place][2] if place in signed else line for place, line in enumerate(lines)])
        ranks = {depth: rank for rank, depth in enumerate(sorted({len(match[1]) for match in signed.values()}), 1)}
        return [replace(item, heading=ranks[len(signed[place][1])]) if place in signed else item for place, item in enumerate(found)]
    titles = set(txt_auto_titles(lines))
    found = [Paragraph(line, _opens(line, index in titles)) for index, line in enumerate(lines, 1)]
    if any(item.opens is not None for item in found):
        return found
    # «5. Снег»: a list has its items one after another, and chapters stand far apart.
    counted = {place: number for place, item in enumerate(found) if len(item.text) <= _SHORT_HEADING and (number := _opens(item.text, True)) is not None}
    if len(counted) < 2 or len(found) < len(counted) * 4 or list(counted.values()) != list(range(1, len(counted) + 1)):
        return found
    return [Paragraph(item.text, counted.get(place)) for place, item in enumerate(found)]


def _opens(line: str, heading: bool) -> int | None:
    if len(line) > _LONGEST_HEADING:
        return None
    if heading and (numbers := _SOURCE_HEADING.findall(_simplified(line))):
        return _integer(numbers[-1])
    for pattern in (_HEADING, _TURNED):
        if (match := pattern.match(line)) is not None and (number := _number(match[1])) is not None:
            return number
    if heading and (match := _NUMBERED.match(_simplified(line))) is not None:
        return int(match[1] or match[2])
    return None


def _number(text: str) -> int | None:
    """The number that a heading begins with: 5, V or «двадцать первая»."""
    text = text.lower()
    if text.isdecimal():
        return int(text)
    if set(text) <= _ROMAN.keys():
        values = [_ROMAN[sign] for sign in text]
        return sum(-value if value < max(values[place:]) else value for place, value in enumerate(values))
    words = text.split()
    for amount in range(len(words), 0, -1):
        if len(numbers := russian_numbers(" ".join(words[:amount]))) == 1 and russian_numbers(words[0]):
            return int(numbers[0][0])
    return None


def opened_chapter(title: str) -> int | None:
    """The number of the chapter that a heading names."""
    return _opens(title, True)


def _size(text: str) -> int:
    return len(HAN.findall(text)) or len(re.findall(r"\w", text)) // 3 or 1


def _signs(text: str, source: bool) -> tuple[bool, bool, frozenset[str]]:
    spoken = text.lstrip().startswith(("“", "「", "『", '"') if source else ("—", "–", "- ", "«", "“", '"'))
    return "？" in text or "?" in text, spoken, frozenset(re.findall(r"[0-9]+", text))


def _aligned(source: Sequence[str], target: Sequence[str], ratio: float, unfinished: bool = False, heads: tuple[frozenset[int], frozenset[int]] = (frozenset(), frozenset())) -> tuple[float, list[tuple[int, int, int, int]]]:
    """The same as ``_aligned_within``, looked for near the middle first: hardly any chapter wanders far from there."""
    rows, columns = len(source), len(target)
    if not unfinished and min(rows, columns) > 2 * _NEAR:
        band = abs(rows - columns) + _NEAR
        price, steps = _aligned_within(source, target, ratio, False, band, heads)
        # A path along the border may be pressed against it.
        if band >= _BAND or all(abs(column - row * columns // rows) < band - 2 for row, _, column, _ in steps):
            return price, steps
    return _aligned_within(source, target, ratio, unfinished, max(_BAND, abs(rows - columns) + _BAND // 2), heads)


def _holds_heading(heads: tuple[frozenset[int], frozenset[int]], row: int, take: int, column: int, give: int) -> bool:
    """Whether a heading would be taken for a part of a paragraph."""
    ours, theirs = any(place in heads[0] for place in range(row - take, row)), any(place in heads[1] for place in range(column - give, column))
    return (ours or theirs) and not (ours and theirs and take == give == 1)


def _aligned_within(source: Sequence[str], target: Sequence[str], ratio: float, unfinished: bool, band: int,
                    heads: tuple[frozenset[int], frozenset[int]] = (frozenset(), frozenset())) -> tuple[float, list[tuple[int, int, int, int]]]:
    """The cheapest way to pair two runs of paragraphs, one to one or two to one: its price, places and amounts on both sides.

    With ``unfinished`` the translation may stop before the end of the original. ``heads`` are the places of the headings on both sides.
    """
    rows, columns = len(source), len(target)
    if not rows or not columns:
        return 0.0, [*((place, 1, 0, 0) for place in range(rows)), *((rows, 0, place, 1) for place in range(columns))]
    ours, theirs = [_size(text) * ratio for text in source], [float(len(_CYRILLIC.findall(text)) or len(text)) for text in target]
    our_signs, their_signs = [_signs(text, True) for text in source], [_signs(text, False) for text in target]
    our_things, their_things = [things_here(_simplified(text)) for text in source], [things_there(text) for text in target]

    def cost(first: int, take: int, second: int, give: int) -> float:
        wanted = ours[first] if take == 1 else sum(ours[first:first + take])
        got = theirs[second] if give == 1 else sum(theirs[second:second + give])
        price = abs(got - wanted) / sqrt(2.5 * (wanted + 6))
        if price > 6.0:
            price = 6.0
        if take == give == 1 and (left := our_signs[first]) != (right := their_signs[second]):
            price += _SIGN * ((left[0] != right[0]) + (left[1] != right[1]))
            if left[2] and right[2]:
                price += -1.5 if left[2] & right[2] else 1.0
        elif take == give == 1 and our_signs[first][2]:
            price -= 1.5
        if (here := our_things[first] if take == 1 else frozenset().union(*our_things[first:first + take])) \
                and (there := their_things[second] if give == 1 else frozenset().union(*their_things[second:second + give])):
            price += -min(_THINGS, 1.5 * common) if (common := len(here & there)) else _THINGS / 2 * (len(here) > 1)
        return price

    best: list[dict[int, tuple[float, int, int]]] = [{} for _ in range(rows + 1)]
    best[0][0] = 0.0, 0, 0
    moves = ((1, 1, 0.0), (1, 0, _ALONE), (0, 1, _ALONE), (1, 2, _JOINED), (2, 1, _JOINED), (1, 3, _THREE), (3, 1, _THREE), (2, 2, _MIXED))
    # The places after which a group of up to three paragraphs may have a heading in it.
    headed = tuple({place + step for place in side for step in (1, 2, 3)} for side in heads) if any(heads) else None
    for row in range(rows + 1):
        middle = row * columns // rows
        for column in range(max(0, middle - band), min(columns, middle + band) + 1):
            chosen = None
            for take, give, extra in moves:
                before = best[row - take].get(column - give) if row >= take and column >= give else None
                if headed and take and give and (row in headed[0] or column in headed[1]) \
                        and not (take == give == 1 and row - 1 in heads[0] and column - 1 in heads[1]) and _holds_heading(heads, row, take, column, give):
                    continue
                if before is None or chosen is not None and before[0] + extra - 1.5 - _THINGS >= chosen[0]:
                    continue
                price = before[0] + extra + (cost(row - take, take, column - give, give) if take and give else 0.0)
                if chosen is None or price < chosen[0]:
                    chosen = price, take, give
            if chosen is not None and (row or column):
                best[row][column] = chosen
    steps = []
    row, column = rows, columns
    price = best[rows][columns][0]
    if unfinished:
        row = min((place for place in range(1, rows + 1) if columns in best[place]), key=lambda place: best[place][columns][0] + (_STOPPED if place < rows else 0.0), default=rows)
        price = best[row][columns][0]
        steps += [(place, 1, columns, 0) for place in range(rows - 1, row - 1, -1)]
    while row or column:
        _, take, give = best[row][column]
        row, column = row - take, column - give
        steps.append((row, take, column, give))
    return price, steps[::-1]


def _ratio(source: Sequence[Paragraph], translation: Sequence[Paragraph]) -> float:
    """How many Russian letters stand for a Chinese character in these paragraphs."""
    whole = sum(_size(item.text) for item in source)
    return min(_MOST_RATIO, max(_LEAST_RATIO, sum(len(_CYRILLIC.findall(item.text)) for item in translation) / whole)) if whole else _USUAL_RATIO


def _by_order(source: list[Paragraph], translation: list[Paragraph]) -> tuple[list[Paragraph], list[Paragraph]]:
    """Chapters that have names and no numbers stand for each other in their order, if both books have as many."""
    amounts = [sum(item.heading > 0 for item in side) for side in (source, translation)]
    if amounts[0] != amounts[1] or amounts[0] < 2 or any(item.opens is not None for side in (source, translation) for item in side):
        return source, translation
    first, second = ([replace(item, opens=next(counter)) if item.heading else item for item in side] for side, counter in ((source, count(1)), (translation, count(1))))
    return first, second


def _in_one_order(source: list[Paragraph], translation: list[Paragraph]) -> tuple[list[Paragraph], list[Paragraph], dict[int, tuple[int | None, int | None]]]:
    """The original in the order of the chapters of its translation, with the chapters that stand elsewhere."""
    source, translation = _by_order(source, translation)
    changed = as_translated([item.opens for item in source], [item.opens for item in translation])
    return (source, translation, {}) if changed is None else ([source[place] for place in changed[0]], translation, changed[1])


def _by_words(source: Sequence[Paragraph], translation: Sequence[Paragraph], ours: list[tuple[int, int]], theirs: list[tuple[int, int]],
              numbered: list[tuple[int, int]]) -> list[tuple[int, int]] | None:
    """The places where chapters begin in both books, by what the chapters speak of; None when their numbers can be trusted."""
    # What stands before the first chapter may be one itself: «Пролог».
    starts = [[*([] if side[0][0] == 0 else [0]), *(place for place, _ in side)] for side in (ours, theirs)]
    words = [[Counter(thing for place in range(first, last) for thing in told(book[place].text)) for first, last in pairwise([*places, len(book)])]
             for places, book, told in ((starts[0], source, lambda text: things_here(_simplified(text))), (starts[1], translation, things_there))]
    lengths = [[sum(size(book[place].text) for place in range(first, last)) for first, last in pairwise([*places, len(book)])]
               for places, book, size in ((starts[0], source, lambda text: _USUAL_RATIO * len(HAN.findall(text))), (starts[1], translation, lambda text: float(len(_CYRILLIC.findall(text)))))]
    like = Likeness(words[0], words[1], (lengths[0], lengths[1]))
    ahead = [len(places) - len(side) for places, side in zip(starts, (ours, theirs), strict=True)]
    if not numbers_lie(like, [(one + ahead[0], other + ahead[1]) for one, other in numbered]):
        return None
    numbers = [[*([None] if more else []), *(number for _, number in side)] for more, side in zip(ahead, (ours, theirs), strict=True)]
    return [(starts[0][one], starts[1][other]) for one, other in paired_by_words(like, numbers[0], numbers[1])]


def _segments(source: Sequence[Paragraph], translation: Sequence[Paragraph]) -> Iterator[tuple[range, range]]:
    """The parts of both books between chapters with the same number."""
    ours, theirs = ([(place, item.opens) for place, item in enumerate(side) if item.opens is not None] for side in (source, translation))
    numbered = [(block.a + step, block.b + step) for block in SequenceMatcher(None, [number for _, number in ours], [number for _, number in theirs], autojunk=False).get_matching_blocks()
                for step in range(block.size)]
    borders = _by_words(source, translation, ours, theirs, numbered) if ours and theirs else None
    if borders is None:
        borders = [(ours[one][0], theirs[other][0]) for one, other in numbered]
    borders = sorted({(0, 0), *borders})
    parts = [(range(first, last), range(second, end)) for (first, second), (last, end) in zip(borders, [*borders[1:], (len(source), len(translation))])]
    headings = [place for place, _ in ours]
    # Where a chapter of one book stands for a chapter of the other, the length of the translation can be trusted.
    even = [(left, right) for left, right in parts if right and not any(place in left and place != left.start for place in headings)]
    ratio = _ratio([source[place] for left, _ in even for place in left], [translation[place] for _, right in even for place in right])
    for left, right in parts:
        later = next((place for place in headings if place in left and place != left.start), None)
        if later is not None and right:
            letters = sum(len(_CYRILLIC.findall(translation[place].text)) for place in right)
            one, all_of_them = (sum(_size(source[place].text) for place in range(left.start, stop)) * ratio for stop in (later, left.stop))
            if abs(letters - one) < abs(letters - all_of_them):
                # The translation has no other chapter here: those after the first are not translated.
                yield range(left.start, later), right
                yield range(later, left.stop), range(right.stop, right.stop)
                continue
        yield left, right


def _steps(source: Sequence[Paragraph], translation: Sequence[Paragraph]) -> Iterator[tuple[int, int, int, int]]:
    """The places and amounts of the paragraphs that stand for each other. Chapters with the same number hold the two books together."""
    parts = list(_segments(source, translation))
    paired = [(left, right) for left, right in parts if right]
    # The translation may stop in the middle of its last chapter, and the length of what it has says nothing there.
    ended = paired[:-1] if sum(_size(source[place].text) for left, _ in paired[:-1] for place in left) >= _MEASURED else paired
    ratio = _ratio([source[place] for left, _ in ended for place in left], [translation[place] for _, right in ended for place in right])
    # With nothing to measure by, the paragraphs themselves show which length fits them best.
    ratios = (ratio,) if len(ended) < len(paired) or len(source) > _BRIEF else (ratio, *_RATIOS)
    last = max((number for number, (_, right) in enumerate(parts) if right), default=-1)
    # «Снежная ночь — 5» of every chapter may be no heading for the program: then those of the other book say nothing either.
    amounts = [sum(item.opens is not None for item in side) for side in (source, translation)]
    known = 3 * min(amounts) >= max(amounts)
    for number, (left, right) in enumerate(parts):
        ours, theirs = [source[place].text for place in left], [translation[place].text for place in right]
        heads = (frozenset(place - left.start for place in left if known and source[place].opens is not None),
                 frozenset(place - right.start for place in right if known and translation[place].opens is not None))
        _, steps = min((_aligned(ours, theirs, size, number == last, heads) for size in ratios), key=lambda found: found[0])
        for place, take, other, give in steps:
            yield left.start + place, take, right.start + other, give


def pair_up(source: Sequence[Paragraph], translation: Sequence[Paragraph]) -> list[Pair]:
    """The paragraphs of both books side by side."""
    pairs = []
    chapter = ""
    # A line that a site has added would take the place of a paragraph.
    strange = added_lines([item.text for item in source], [item.text for item in translation], sum(item.begins for item in source))
    places = [place for place in range(len(translation)) if place not in strange]
    whole, translation = translation, [translation[place] for place in places]
    added = sorted(strange)
    asides = left_out([item.text for item in source], [item.begins for item in source], [item.text for item in translation])
    lines = [place for place in range(len(source)) if place not in asides]
    unread, original, source = sorted(asides), source, [source[place] for place in lines]
    for first, take, second, give in _steps(source, translation):
        while take and unread and unread[0] < lines[first]:
            pairs.append(Pair(original[unread.pop(0)].text, "", chapter, (places[second] if second < len(places) else len(whole)) + 1, aside=True))
        while give and added and added[0] < places[second]:
            pairs.append(_added(whole, added.pop(0), chapter, strange))
        if take and source[first].begins or give and translation[second].begins:
            chapter = (translation[second] if give else source[first]).text[:80]
        pairs.append(Pair(" ".join(item.text for item in source[first:first + take]), " ".join(item.text for item in translation[second:second + give]),
                          chapter, (places[second] if second < len(places) else len(whole)) + 1, bool(take) and source[first].begins))
    return [*pairs, *(Pair(original[place].text, "", chapter, len(whole) + 1, aside=True) for place in unread), *(_added(whole, place, chapter, strange) for place in added)]


def _added(translation: Sequence[Paragraph], place: int, chapter: str, strange: dict[int, bool]) -> Pair:
    return Pair("", translation[place].text, chapter, place + 1, aside=not strange[place], added=strange[place])


def other_translation(path: Path, originals: Sequence[str]) -> list[tuple[str, str, str]]:
    """Another translation of these paragraphs, from a table of pairs or from a book in Russian of any format."""
    if path.suffix.lower() in TABLES:
        return read_pairs(path)
    source, translation = _numbered([" ".join(text.split()) for text in originals]), read_translation(path)
    strange = added_lines(originals, [item.text for item in translation], sum(item.begins for item in source))
    translation = [item for place, item in enumerate(translation) if place not in strange]
    if not any(_CYRILLIC.search(item.text) for item in translation):
        raise ValueError(f"В книге {path.name} нет русского текста.")
    if (changed := as_translated([item.opens for item in source], [item.opens for item in translation])) is not None:
        source, originals = [source[place] for place in changed[0]], [originals[place] for place in changed[0]]
    found = []
    for first, take, second, give in _steps(source, translation):
        if take and give:
            # The translation of two paragraphs in one stands beside the first of them.
            found.append(("", originals[first], "\n".join(item.text for item in translation[second:second + give])))
    if sum(_size(original) for _, original, _ in found) < sum(map(_size, originals)) * _SAME_BOOK:
        raise ValueError(f"{path.name} не похож на перевод этой книги: большинству абзацев не нашлось пары.")
    return found


def shortened(pairs: Sequence[Pair]) -> set[int]:
    """The places in the list of the long paragraphs whose translation is far shorter than this translation usually is."""
    sizes = [(len(HAN.findall(pair.source)), len(_CYRILLIC.findall(pair.translation))) for pair in pairs]
    usual = sorted(letters / characters for characters, letters in sizes if characters >= _LONG and letters)
    if len(usual) < _ENOUGH:
        return set()
    least = usual[len(usual) // 2] * _SHORT_SHARE
    return {place for place, (characters, letters) in enumerate(sizes) if characters >= _LONG and 0 < letters < characters * least}


def _paragraphs(amount: int) -> str:
    if amount % 10 == 1 and amount % 100 != 11:
        return "абзац"
    return "абзаца" if amount % 10 in (2, 3, 4) and amount % 100 not in (12, 13, 14) else "абзацев"


def untranslated(pairs: Sequence[Pair]) -> list[range]:
    """The long runs of paragraphs without a translation: a chapter or more is missing there."""
    runs = []
    start = 0
    for place in range(len(pairs) + 1):
        if place == len(pairs) or pairs[place].translation or not pairs[place].source or pairs[place].aside:
            if place - start >= _MISSING:
                runs.append(range(start, place))
            start = place + 1
    return runs


_DIVISION_NAMED = re.compile(r"В оригинале 第[^，。]{1,8}([章卷]), а в переводе «(\w+)»\.")
_CUSTOM = 5
_APART = 3
_NO_HEADING, _HEADING_LENGTH = "Заголовка этой главы в переводе нет.", 60


def look_over(pairs: Sequence[Pair], glossary: Glossary, notes: dict[str, str]) -> list[tuple[Pair, str, str]]:
    """Everything that proofreading tells about these paragraphs: the pair, the kind and the words of every doubt, in the order of the book."""
    rows: list[tuple[int, str, str]] = []
    proofreading = Proofreading(lambda row: rows.append((row["block"], row["status"], row["reason"])) if row["attention"] else None)
    pieces: list[Piece] = []
    runs = {run.start: run for run in untranslated(pairs)}
    told = {place for run in runs.values() for place in run}
    for number, pair in enumerate(pairs):
        if pair.aside:
            continue
        if not pair.translation or not pair.source:
            if number in runs:
                rows.append((number, "not_translated", f"Отсюда подряд {len(runs[number])} {_paragraphs(len(runs[number]))} без перевода."))
            elif len(HAN.findall(pair.source)) > 1 and number not in told:
                rows.append((number, "not_translated", _NO_HEADING if pair.opens and len(pair.source) <= _HEADING_LENGTH else "Этому абзацу не нашлось перевода."))
            elif not pair.source and (pair.added or russian_site_line(pair.translation)):
                rows.append((number, "site_lines", "Строка сайта или переводчика, не часть книги."))
            elif not pair.source and _opens(pair.translation, False) is not None:
                rows.append((number, "not_in_original", "Такого заголовка в оригинале нет: перевод делит главы по-своему."))
            elif not pair.source and len(_CYRILLIC.findall(pair.translation)) >= _LEAST_ADDED:
                rows.append((number, "not_in_original", "Этому абзацу не нашлось оригинала: возможно, это вставка сайта или примечание."))
            continue
        if left := "".join(HAN.findall(pair.translation)):
            rows.append((number, "left_untranslated", f"В переводе остались иероглифы: {left[:20]}."))
        pieces.append(Piece(Unit(pair.source, lambda text: None), pair.source, True, True, 0, 0, address=(0, number, 0)))
    told_alone = for_each(paragraph_doubts, [(piece.text, pairs[piece.address[1]].translation) for piece in pieces if piece.address])
    for start in range(0, len(pieces), _BATCH):
        group = pieces[start:start + _BATCH]
        source, texts = [piece.text for piece in group], [pairs[piece.address[1]].translation for piece in group if piece.address]
        doubts = [(key, "translate", doubt) for key, found in enumerate(told_alone[start:start + _BATCH], 1) for doubt in found]
        proofreading.batch(group, _GroupResult(source, texts, None, texts, {}, set(), [], doubts), [None] * len(group), glossary, notes)
    proofreading.finish(glossary)
    both = [(pair.source, pair.translation) for pair in pairs if pair.source and pair.translation]
    named = {term: entry if isinstance(entry, str) else entry["ru"] for term, entry in glossary.items()}
    people = People(learned_glossary(both, named) | named)
    turned = {number for number, _, reason in rows if "всё наоборот" in reason}
    for number, pair in enumerate(pairs):
        if len(_CYRILLIC.findall(pair.translation)) >= _TWICE and (twin := next((other for other in pairs[max(0, number - 3):number]
                                                                              if other.translation == pair.translation and other.source and other.source != pair.source), None)):
            rows.append((number, "meaning_changed", f"Точно так же переведён абзац {twin.place}, хотя оригиналы разные."))
        if pair.source and pair.translation and number not in turned and (confused := people.confused(pair.source, pair.translation)) is not None:
            rows.append((number, "name_unexpected", confused))
    told_of = {(number, reason) for number, _, reason in rows}
    places = [number for number, pair in enumerate(pairs) if pair.translation]
    for place, kind, reason in slips_beside([" ".join(pairs[number].translation.split()) for number in places]):
        if (places[place], reason) not in told_of:
            rows.append((places[place], kind, reason))
    # A long paragraph is judged by the length once, also in a short book.
    short = shortened(pairs) - {number for number, kind, _ in rows if kind == "length_unusual"}
    rows += [(number, "length_unusual", "Перевод намного короче оригинала: возможно, часть пропущена.") for number in short]
    return [(pairs[number], kind, reason) for number, kind, reason in told_once(_once(_numbering(sorted(rows, key=lambda row: row[0]), pairs)), [pair.translation for pair in pairs])]


def _numbering(rows: list[tuple[int, str, str]], pairs: Sequence[Pair]) -> list[tuple[int, str, str]]:
    """The numbers of the chapters went apart at one place: that is one remark and not one for every chapter after it."""
    apart = [row for row in rows if pairs[row[0]].opens and row[1] == "number_changed" and row[2].startswith("Число")]
    if len(apart) < _APART:
        return rows
    gone = set(apart[1:])
    return [(row[0], "chapters", f"Отсюда главы в переводе пронумерованы иначе, чем в оригинале. Таких заголовков {len(apart)}.") if row == apart[0] else row
            for row in rows if row not in gone]


def _once(rows: list[tuple[int, str, str]]) -> list[tuple[int, str, str]]:
    """«Часть 5» for 第5章 is a slip in one place and a custom of the translator when every chapter has it: that is told once."""
    named: dict[str, list[tuple[int, str, str]]] = {}
    for row in rows:
        if (match := _DIVISION_NAMED.fullmatch(row[2])) is not None:
            named.setdefault(match[1] + match[2], []).append(row)
    gone: set[tuple[int, str, str]] = set()
    headings = [row for row in rows if row[2] == _NO_HEADING]
    if len(headings) > 1:
        gone.update(headings[1:])
        rows[rows.index(headings[0])] = (*headings[0][:2], "Заголовков этой и других глав в переводе нет.")
    for same in named.values():
        if len(same) >= _CUSTOM:
            gone.update(same[1:])
            rows[rows.index(same[0])] = (*same[0][:2], f"{same[0][2]} Так названо мест: {len(same)}.")
    return [row for row in rows if row not in gone]


def matched(pairs: Sequence[Pair]) -> float:
    """The share of the original that has a translation beside it."""
    whole = sum(len(HAN.findall(pair.source)) for pair in pairs if not pair.aside)
    return sum(len(HAN.findall(pair.source)) for pair in pairs if pair.translation) / whole if whole else 0.0


def place_text(pair: Pair, reason: str) -> str:
    """One doubtful place as a list has it: where it is, what is wrong and both texts."""
    where = f"{pair.chapter or 'Начало книги'} · абзац {pair.place}"
    return "\n    ".join(filter(None, (where, explained(reason), " ".join(pair.translation.split())[:200], " ".join(pair.source.split())[:100])))


def _known(reason: str, translation: str, source: str) -> tuple[str, str]:
    """What one place is told by from one list to the next: its paragraph may have moved and its number changed."""
    return plain(" ".join(reason.split())), " ".join((translation or source).split())[:100]


def seen_places(path: Path) -> Counter[tuple[str, str]]:
    """The places of a list that a check has saved, as a text or as a table."""
    if path.suffix.lower() == ".txt":
        blocks = [block.splitlines() for block in re.split(r"\n(?=\S)", path.read_text(encoding="utf-8-sig"))]
        places = [[line.strip() for line in lines if line.strip()] for lines in blocks]
        found = Counter(_known(lines[1], *(lines[2:] + ["", ""])[:2]) for lines in places if len(lines) > 1 and " · абзац " in lines[0])
    elif path.suffix.lower() in (".xlsx", ".csv"):
        rows = table_cells(path)
        heading = [cell.strip() for cell in rows[0]] if rows else []
        if not set(PLACE_COLUMNS[2:]) <= set(heading):
            raise ValueError(f"В таблице {path.name} нет столбцов «Замечание», «Перевод» и «Оригинал».")
        reason, translation, source = (heading.index(name) for name in PLACE_COLUMNS[2:])
        found = Counter(_known(*(row[place].strip() if place < len(row) else "" for place in (reason, translation, source))) for row in rows[1:] if any(row))
    else:
        raise ValueError(f"Прежний список мест читается из файла .txt, .xlsx или .csv: {path.name}.")
    if not found:
        raise ValueError(f"В файле {path.name} нет мест из прежней проверки.")
    return found


def with_genders(names: dict[str, str], translation: Iterable[str]) -> Glossary:
    """The names as entries of a glossary, with a note where the translation speaks of the person as a man or as a woman."""
    use: GenderUse[int] = GenderUse(names.values())
    for place, text in enumerate(translation):
        use.read(text, place)
    women = use.settled()
    return {term: {"ru": name, "forms": [], "strict": False, "note": "женщина" if women[name] else "мужчина"} if name in women else name for term, name in names.items()}


class Check:
    """A ready translation beside its original, with everything that can be told and saved about the two."""

    kind_names = KIND_NAMES

    def __init__(self, original: Path, translation: Path, encoding: str | None = None, glossary: Path | None = None):
        self.translation = translation
        self.original, self.encoding = original, encoding
        self.entries = load_glossary(glossary)
        # Nobody held this translation to the required forms, so every term is looked for in the finished text.
        self.terms: Glossary = {term: entry if isinstance(entry, str) else entry["ru"] for term, entry in expand_glossary(self.entries).items()}
        source, target = read_original(original, encoding), read_translation(translation)
        if not any(HAN.search(item.text) for item in source):
            raise ValueError(f"В книге {original.name} нет китайского текста. Первым укажите оригинал, вторым перевод.")
        if not any(_CYRILLIC.search(item.text) for item in target):
            raise ValueError(f"В книге {translation.name} нет русского текста. Первым укажите оригинал, вторым перевод.")
        self.paragraphs, self.translated = len(source), len(target)
        source, target, moved = _in_one_order(source, target)
        self.pairs = pair_up(source, target)
        self.matched = matched(self.pairs)
        self.found = [*self._moved(target, moved), *look_over(self.pairs, self.terms, glossary_notes(self.entries))]
        if moved:
            order = {id(pair): number for number, pair in enumerate(self.pairs)}
            self.found.sort(key=lambda row: order[id(row[0])])
        self.kinds = Counter(kind for _, kind, _ in self.found)

    def _moved(self, translation: Sequence[Paragraph], moved: dict[int, tuple[int | None, int | None]]) -> Iterator[tuple[Pair, str, str]]:
        """The headings of the chapters that the translation has in another place."""
        heading = {item.opens: place for place, item in enumerate(translation, 1) if item.opens is not None}
        by_place = {pair.place: pair for pair in self.pairs if pair.translation}
        for number, around in moved.items():
            here, there = ("первой" if before is None else f"после главы {before}" for before in around)
            if (pair := by_place.get(heading[number])) is not None:
                yield pair, "chapters", f"В переводе глава {number} стоит {here}, а в оригинале {there}."

    # What an earlier list has told already: the places that are still there, and those that are gone.
    left_out: tuple[int, int] | None = None
    _whole: list[tuple[Pair, str, str]] | None = None

    def leave_out(self, seen: Counter[tuple[str, str]]) -> None:
        """Only the places that the earlier list does not have stay."""
        rest, fresh = seen.copy(), []
        for pair, kind, reason in self.found:
            if rest[known := _known(reason, pair.translation, pair.source)] > 0:
                rest[known] -= 1
            else:
                fresh.append((pair, kind, reason))
        self._whole, self.left_out = self._whole or self.found, (len(self.found) - len(fresh), rest.total())
        self.found, self.kinds = fresh, Counter(kind for _, kind, _ in fresh)

    @cached_property
    def names(self) -> dict[str, str]:
        """The names that the glossary lacks, as this translation writes them, then what stands in brackets: 《九阳真经》 and 【系统】."""
        both = [pair for pair in self.pairs if pair.source and pair.translation]
        named: Titles[int] = Titles(same_title)
        for place, pair in enumerate(both):
            named.read(pair.source, pair.translation, place)
        found = learned_glossary(((pair.source, pair.translation) for pair in both), self.terms)
        return found | {term: name for term, name in named.settled() if term not in found and term not in self.terms}

    @cached_property
    def unfinished(self) -> tuple[int, int, str] | None:
        """The first chapter after which nothing more is translated: its number in the list of chapters, their amount and its heading."""
        runs = untranslated(self.pairs)
        # Lines of the translator may follow the last chapter.
        if not runs or any(pair.source for pair in self.pairs[runs[-1].stop:]):
            return None
        first = next((place for place in runs[-1] if self.pairs[place].opens), None)
        if first is None:
            return None
        heading = " ".join(self.pairs[first].source.split())
        if self.original.suffix.lower() in PAGE_SUFFIXES or self.original.is_dir() or is_archive(self.original):
            # The list of chapters is made for the TXT that is translated in its place.
            return sum(pair.opens for pair in self.pairs[:first]) + 1, sum(pair.opens for pair in self.pairs), heading
        # Every volume may have a chapter with the same heading.
        before = sum(pair.opens and " ".join(pair.source.split()) == heading for pair in self.pairs[:first])
        chapters = read_book(self.original, self.encoding, with_chapters=True).chapters
        numbers = [number for number, chapter in enumerate(chapters, 1) if " ".join(chapter.title.split()) == heading]
        return (numbers[before], len(chapters), heading) if before < len(numbers) else None

    @property
    def mendable(self) -> int:
        """How many paragraphs of a whole translation a model can put right by the remark alone, whether an earlier list has them or not."""
        if self.matched < _POOR_MATCH or self.unfinished is not None:
            return 0
        return len({id(pair) for pair, kind, _ in self._whole or self.found if kind in MENDABLE and pair.source and pair.translation})

    def crowded(self) -> list[tuple[str, int]]:
        """The chapters with the most remarks of a long list, when a few stand out."""
        counts = Counter(pair.chapter for pair, _, _ in self.found if pair.chapter)
        usual = len(self.found) / len(counts) if counts else 0
        return [(chapter, count) for chapter, count in counts.most_common(3) if count >= _CROWD and count >= 2 * usual and len(counts) > 3]

    def amounts(self) -> str:
        return f"Абзацев в оригинале {self.paragraphs}, в переводе {self.translated}."

    def summary(self) -> str:
        listed = ", ".join(f"{self.kind_names.get(kind, kind)} {count}" for kind, count in self.kinds.most_common())
        text = (f"{self.amounts()} "
                f"{'Новых мест, которые стоит проверить' if self.left_out else 'Стоит проверить мест'}: {len(self.found)}{f' ({listed})' if listed else ''}.")
        if self.left_out:
            text += f" Из прежнего списка осталось {self.left_out[0]}, ушло {self.left_out[1]}."
        if crowded := self.crowded():
            text += f" Больше всего мест: {', '.join(f'{chapter[:60]} ({count})' for chapter, count in crowded)}."
        if self.matched < _POOR_MATCH:
            text += f" Перевод нашёлся только для {self.matched:.0%} оригинала: похоже, это другая книга, её часть или пересказ."
        return text

    def write_places(self, path: Path, kind: str = ".txt") -> None:
        """A list to read, a page to tick off, or a table to sort by the kind of the remark and to tick off."""
        if kind == ".html":
            write_page(path, f"Что проверить: {self.translation.name}", self.summary(), (
                Doubt(kind, f"{pair.chapter or 'Начало книги'} · абзац {pair.place}", reason, pair.translation, pair.source,
                      reason if pair.translation else "")
                for pair, kind, reason in self.found), self.kind_names)
            return
        if kind != ".txt":
            rows = [(pair.chapter, str(pair.place), explained(reason), pair.translation, pair.source) for pair, _, reason in self.found]
            if kind == ".xlsx":
                write_workbook(path, rows, PLACE_COLUMNS, (24, 9, 45, 70, 50))
            else:
                write_text_table(path, rows, PLACE_COLUMNS)
            return
        path.write_text("\n\n".join([self.summary(), *(place_text(pair, reason) for pair, _, reason in self.found)]) + "\n", encoding="utf-8")

    def write_table(self, path: Path, kind: str) -> None:
        write_pairs(path, ((pair.chapter, pair.source, pair.translation) for pair in self.pairs if pair.source and pair.translation), kind)

    def write_names(self, path: Path, kind: str) -> None:
        """The glossary that was given, with the names found in the translation and whether the person is a man or a woman."""
        write_glossary(path, {**self.entries, **with_genders(self.names, (pair.translation for pair in self.pairs))}, kind)
