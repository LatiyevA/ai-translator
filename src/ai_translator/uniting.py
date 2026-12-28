"""Several finished books in one: the volumes of a series, or the parts of a novel that were translated apart."""

import re
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from functools import partial
from pathlib import Path

from .contents import disguised
from .own_words import two_spellings
from .pairs import TABLES
from .checking import Paragraph, opened_chapter, read_paragraphs
from .commas import russian_commas
from .drawn import book_cover, own_pictures, placed
from .ebook import Novel, Original, Picture, Section, writer
from .footnotes import _CLOSE, _MARK, _OPEN, without_marks
from .joining import _order, chapter_files
from .markup import HAN
from .paths import BOOK_FORMATS, book_suffix
from .pipeline import _tidy
from .rearrange import novel_from_epub, novel_from_fb2, novel_from_fb2_zip
from .renaming import Renames
from .site_words import russian_site_line
from .together import for_each
from .webpage import PAGE_SUFFIXES, word_credits

# «Снежная ночь, главы 1–50», «Снежная ночь. Том 2», «Снежная ночь (часть 1)»: the name of a part ends with its place in the whole.
_PLACE = re.compile(r"[\s,.:;—–-]*[(\[]?\s*(?:том|часть|книга|глав[аы]|т\.|ч\.|кн\.)\s*(?:№\s*)?(?:[0-9]+|[IVXLC]+)(?:\s*[–—-]\s*[0-9]+)?\s*[)\]]?\s*$", re.IGNORECASE)
_BARE_PLACE = re.compile(r"[\s,.:;—–-]+[(\[]?(?:[0-9]+|[IVXLC]+)(?:\s*[–—-]\s*[0-9]+)?[)\]]?\s*$")
_CYRILLIC = re.compile("[А-Яа-яЁё]")
_PART_OF_FILE = re.compile(r"(?:\.part|\.[0-9]+-[0-9]+)?(?:\.(?:zh-)?ru)?$", re.IGNORECASE)


def _named(path: Path) -> str:
    if path.is_dir():
        return path.name
    return _PART_OF_FILE.sub("", path.name.removesuffix(path.suffix).removesuffix(".fb2"))


def _original(line: str) -> bool:
    return HAN.search(line) is not None and _CYRILLIC.search(line) is None


def read_novel(path: Path, moment: datetime) -> Novel:
    """A book of any format that the program reads, with its chapters, pictures and notes where the format has them."""
    if path.is_file() and (advice := disguised(path)) is not None:
        raise ValueError(advice)
    suffix = book_suffix(path)
    if suffix == ".epub":
        return novel_from_epub(path, _named(path), moment)
    if suffix == ".fb2":
        return novel_from_fb2(path.read_bytes(), _named(path), moment)
    if suffix == ".fb2.zip":
        return novel_from_fb2_zip(path, _named(path), moment)
    sections = [Section()]
    paragraphs: list[Paragraph] = read_paragraphs(path)
    title, author = word_credits(path) if suffix == ".docx" else ("", "")
    # The title page of a DOCX: its lines are the credits of the book and no part of its text.
    named = bool(title and paragraphs and paragraphs[0].text == title and not paragraphs[0].begins)
    signed = bool(named and author and len(paragraphs) > 1 and paragraphs[1].text == author and not paragraphs[1].begins)
    paragraphs = paragraphs[named + signed:]
    cover = book_cover(path)
    pictures = placed(own_pictures(path, cover), ((number, item.text) for number, item in enumerate(paragraphs)))
    beside: Paragraph | None = None
    for number, item in enumerate(paragraphs):
        sections[-1].paragraphs += [Picture("", image) for image in pictures.pop(number - 1, ())]
        if item.begins:
            heading, last = _original(item.text), sections[-1]
            if beside is not None and not last.paragraphs and beside.opens == item.opens and _original(beside.text) != heading:
                # A bilingual book names every chapter twice, and the reader has one contents.
                sections[-1] = Section(beside.text if heading else item.text, max(1, item.heading), [Original(item.text if heading else beside.text)])
                beside = None
            else:
                sections.append(Section(item.text, max(1, item.heading)))
                beside = item
        else:
            beside = None
            # A bilingual book keeps the original under its translation, set apart from it.
            sections[-1].paragraphs.append(Original(item.text) if _original(item.text) else item.text)
    sections[-1].paragraphs += [Picture("", image) for images in pictures.values() for image in images]
    return Novel(title if named else _named(path), author if signed else "", [section for section in sections if section.title or section.paragraphs], moment, cover)


def _numbers(book: Novel) -> list[int]:
    return [number for section in book.sections if section.title and (number := opened_chapter(section.title)) is not None]


def books_in(folder: Path) -> list[Path]:
    """The finished books of a folder in the order of their numbers."""
    return in_order([path for path in folder.iterdir() if path.is_file() and not path.name.startswith(".") and book_suffix(path) in BOOK_FORMATS[:-1]])


def holds_chapters(folder: Path) -> bool:
    """Whether the files of a folder are the chapters of one book, as a team of translators puts them on its site."""
    files = chapter_files(folder)
    if len(files) < 2 or any(book_suffix(path) in (".epub", ".fb2", ".fb2.zip") for path in folder.iterdir() if path.is_file()):
        return False
    return all(sum(item.begins for item in read_paragraphs(path)) <= 1 for path in files)


def in_order(paths: list[Path]) -> list[Path]:
    """Volume 2 before volume 10."""
    return sorted(paths, key=lambda path: (*_order(_named(path)), path.name))


def unite(books: Sequence[Novel], title: str = "", author: str = "") -> Novel:
    """One book of several in the given order; a single one only gets the title and the author.

    Every volume that counts its chapters from the beginning gets a heading of its own; the parts of one novel only go on.
    """
    if not books:
        raise ValueError("Готовых книг не нашлось.")
    if len(books) == 1:
        # The same book in another format.
        return replace(books[0], title=title or books[0].title, author=author or books[0].author)
    numbers = [_numbers(book) for book in books]
    volumes = any(not after or not before or after[0] <= before[0] for before, after in zip(numbers, numbers[1:]))
    first = books[0]
    shorter = _PLACE.sub("", first.title).strip()
    if shorter == first.title and first.title != books[1].title and (bare := _BARE_PLACE.sub("", first.title)) == _BARE_PLACE.sub("", books[1].title):
        # «Путь меча 1» and «Путь меча 2», but «Комната 9» twice is the name of the book.
        shorter = bare
    sections: list[Section] = []
    notes: dict[int, str] = {}
    seen: set[tuple[str, tuple[str, ...]]] = set()
    for place, book in enumerate(books):
        # The numbers of the notes go on from book to book.
        places = {number: len(notes) + step for step, number in enumerate(sorted(book.notes), 1)}
        notes |= {places[number]: text for number, text in book.notes.items()}

        def renumbered(line: str, places: dict[int, int] = places) -> str:
            return _MARK.sub(lambda mark: f"{_OPEN}{places[int(mark[1])]}{_CLOSE}" if int(mark[1]) in places else "", line) if _OPEN in line else line

        if volumes:
            pictures: list[str] = [Picture(f"Обложка: {book.title}", book.cover)] if place and book.cover is not None and book.cover != first.cover else []
            sections.append(Section(book.title or f"Книга {place + 1}", 1, pictures))
        for section in book.sections:
            lines = [renumbered(line) for line in section.paragraphs]
            told = section.title, tuple(section.paragraphs)
            # The parts of a novel may both have the chapter where one ends and the other begins.
            if not volumes and section.title and told in seen:
                continue
            seen.add(told)
            if volumes and not section.title and lines and sections and not sections[-1].paragraphs:
                sections[-1].paragraphs += lines
                continue
            sections.append(replace(section, title=renumbered(section.title), level=section.level + 1 if volumes and section.level else section.level, paragraphs=lines))
    return Novel(title or shorter or first.title, author or next((book.author for book in books if book.author), ""), sections, first.moment,
                 next((book.cover for book in books if book.cover is not None), None), notes)


def volumes(paths: Sequence[Path]) -> list[Novel]:
    moment = datetime.now(timezone.utc)
    for path in paths:
        if not path.is_dir() and book_suffix(path) not in BOOK_FORMATS[:-1] and path.suffix.lower() not in (*PAGE_SUFFIXES, *TABLES):
            raise ValueError(f"Соединить можно книги TXT, EPUB, FB2, FB2.ZIP, DOCX, HTML, PDF и других читаемых форматов и таблицы пар, а не {path.name}.")
    return [read_novel(path, moment) for path in paths]


def united(paths: Sequence[Path], title: str = "", author: str = "") -> Novel:
    return unite(volumes(paths), title, author)


def names_apart(books: Sequence[Novel]) -> dict[str, str]:
    """The names that volumes of different translators spell in two ways: the rarer spelling → the usual one."""
    return two_spellings([[line for section in book.sections for line in section.paragraphs if type(line) is str] for book in books]) if len(books) > 1 else {}


def divided(book: Novel, amount: int) -> list[tuple[int, int, Novel]]:
    """The book in files of so many chapters, each with the numbers of its first and last one: a reader chokes on three thousand at once."""
    parts: list[list[Section]] = [[]]
    places: list[tuple[int, int]] = []
    first = count = 0
    for section in book.sections:
        if section.title and section.paragraphs:
            if count - first == amount:
                # The heading of a volume goes with the chapter after it.
                start = len(parts[-1])
                while start and not parts[-1][start - 1].paragraphs:
                    start -= 1
                parts.append(parts[-1][start:])
                del parts[-2][start:]
                places.append((first + 1, count))
                first = count
            count += 1
        parts[-1].append(section)
    places.append((first + 1, count))
    if len(parts) == 1:
        return [(1, count, book)]
    found = []
    for (start, end), sections in zip(places, parts):
        used = {int(mark[1]) for section in sections for line in (section.title, *section.paragraphs) for mark in _MARK.finditer(line)}
        found.append((start, end, replace(book, title=f"{book.title}, {f'глава {start}' if start == end else f'главы {start}–{end}'}", sections=sections,
                                          notes={number: note for number, note in book.notes.items() if number in used})))
    return found


def chapters_in(book: Novel) -> int:
    return sum(bool(section.title and section.paragraphs) for section in book.sections)


# «--Привет» and «-Привет» open a speech, and a quotation stands apart from the colon before it.
_SPOKEN, _QUOTED = re.compile(r"^([\uf8f2-\uf8f5]*)(?:--+|[–—-])\s*(?=[«\"“„]?[А-ЯЁ])"), re.compile(r"(?<=[а-яё][:,])(?=[«\"“„][А-ЯЁа-яё])")
# A line this long that ends with a letter has been cut by a page or a site.
_CUT = 60


# «сло- во» of a scan and «кто- то», but not «одно- и двухэтажный».
_BROKEN_WORD = re.compile(r"(?<![а-яёА-ЯЁ-])([а-яёА-ЯЁ]{2,})- ([а-яё]{2,})(?![а-яё-])")
_APART, _FIRST, _LAST = frozenset("и или либо да а но".split()), frozenset("кое по во в из еле чуть давным точь".split()), frozenset("то нибудь либо ка таки за под".split())
_COLOURED = re.compile(r".+(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его|ому|ему|ую|юю|ым|им|ых|их)")
# Slips of typing that have one right form.
_TYPED = [(re.compile(pattern), right) for pattern, right in (
    (r"(?<=[а-яё]) ([.!?…])(?=[А-ЯЁ])", r"\1 "),
    (r"(?<![а-яёА-ЯЁ.])((?:[Оо]н|[Яя]|[Дд]а|[Тт]ы|[Мм]ы|[Вв]ы|[Её]ё|[Ии]х|[Ии]м|[Ее]й|[Нн]у)[.!?…])(?=[А-ЯЁ][а-яё])", r"\1 "),
    (r"(?<=[а-яё]:)\s?[-–—]\s?(?=[А-ЯЁ])", " — "),
    (r"(?<=[0-9])(?=(?:км/ч|км|кг|см|мм|мин|сек|руб|юаней|юаня|лет|года?|раз|человек|метр(?:ов|а)?|минут|час(?:ов|а)?|дней|дня)(?![а-яё]))", " "),
    (r"^((?:Глава|Том|Часть|Книга))(?=[0-9])", r"\1 "), (r"(?<![\w’'])'(?=[^'\n]*[а-яё])([^'\n]+)'(?![\w’'])", r"«\1»"),
    (r"(?<=[:,] )«([^«»]+[^«»?!….])\.»$", r"«\1»."))]


_TAB = re.compile(r"(?<=\S)\t+ *(?=\S)")


def _whole_word(match: re.Match[str]) -> str:
    first, second = match[1].lower(), match[2].lower()
    if second in _APART and first != second:
        return match[0]
    hyphened = second in _LAST or first in _FIRST or first == second or first.endswith("о") and len(first) > 3 and _COLOURED.fullmatch(second) is not None
    return f"{match[1]}{'-' if hyphened else ''}{match[2]}"


def _tidied(text: str, _: str = "") -> str:
    if not _CYRILLIC.search(text):
        return text
    text = _BROKEN_WORD.sub(_whole_word, _TAB.sub(" ", text))
    for pattern, right in _TYPED:
        text = pattern.sub(right, text)
    # Nobody knows whether «не смотря на него» is about the eyes, so the original is taken to have a look in it.
    return russian_commas(_tidy(_QUOTED.sub(" ", _SPOKEN.sub(r"\1— ", text)), "看", []))


def _goes_on(text: str, after: str) -> bool:
    text, after = without_marks(text), without_marks(after)
    ending = text.rstrip("»“”\"’)） ")[-1:]
    return len(text) >= _CUT and (ending.isalpha() and ending.islower() or ending == ",") and after.lstrip("«„“\"(")[:1].islower()


def tidied(book: Novel) -> tuple[Novel, int]:
    """The book with the dashes, quotation marks and spaces that Russian has, and with its torn paragraphs whole; how many of them have changed."""
    changed, sections = 0, []
    lines = [line for section in book.sections for line in section.paragraphs if type(line) is str and line]
    ready = dict(zip(lines, for_each(_tidied, [(line, "") for line in lines])))
    for section in book.sections:
        paragraphs: list[str] = []
        for line in section.paragraphs:
            if type(line) is not str or not line:
                paragraphs.append(line)
                continue
            if paragraphs and type(paragraphs[-1]) is str and _goes_on(paragraphs[-1], line):
                paragraphs[-1] = _tidied(f"{paragraphs[-1].rstrip()} {line.lstrip()}")
                changed += 1
                continue
            paragraphs.append(ready[line])
            changed += paragraphs[-1] != line
        title = _tidied(section.title)
        changed += title != section.title
        sections.append(replace(section, title=title, paragraphs=paragraphs))
    return replace(book, sections=sections, notes={number: _tidied(note) for number, note in book.notes.items()}), changed


def untidy(path: Path) -> int:
    """How many paragraphs of the translation ``--tidy`` would set in order or leave out."""
    book, gone = without_site_lines(united([path]))
    return tidied(book)[1] + len(gone)


def without_original(book: Novel) -> tuple[Novel, int]:
    """A bilingual book in Russian only, and how many paragraphs in Chinese it had."""
    sections = [replace(section, paragraphs=[line for line in section.paragraphs if not isinstance(line, Original)]) for section in book.sections]
    gone = sum(len(section.paragraphs) for section in book.sections) - sum(len(section.paragraphs) for section in sections)
    return replace(book, sections=sections) if gone else book, gone


def without_site_lines(book: Novel) -> tuple[Novel, list[str]]:
    """The book without the lines of the site that it was read on, and these lines."""
    gone: list[str] = []

    def kept(line: str) -> bool:
        if type(line) is str and russian_site_line(without_marks(line)):
            gone.append(line.strip())
            return False
        return True

    sections = [replace(section, paragraphs=[line for line in section.paragraphs if kept(line)]) for section in book.sections]
    return replace(book, sections=sections) if gone else book, gone


def renamed(book: Novel, renames: Renames) -> Novel:
    """The book with the names that the reader wants, in the titles, the text and the notes."""
    if not renames.pairs:
        return book
    sections = [replace(section, title=renames.apply(section.title), paragraphs=[renames.apply(line) if type(line) is str else line for line in section.paragraphs])
                for section in book.sections]
    return replace(book, title=renames.apply(book.title), sections=sections, notes={number: renames.apply(note) for number, note in book.notes.items()})


def _the_same(book: Novel, name: str) -> Novel:
    return book


def files_of(book: Novel, output: Path, amount: int | None) -> list[tuple[Path, Callable[[Path], None]]]:
    """What writes the book, whole or in files of ``amount`` chapters: книга.1-200.epub, книга.201-400.epub."""
    parts = divided(book, amount) if amount else [(1, 0, book)]
    if len(parts) == 1:
        return [(output, writer(output, partial(_the_same, book)))]
    suffix = output.name[-len(book_suffix(output)):]
    paths = [output.with_name(f"{output.name[:-len(suffix)]}.{start}-{end}{suffix}") for start, end, _ in parts]
    return [(path, writer(path, partial(_the_same, part))) for path, (_, _, part) in zip(paths, parts)]
