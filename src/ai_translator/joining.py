"""One TXT from a folder where every chapter is a file of its own, as many downloaders save a web novel."""

import errno
import glob
import lzma
import re
import shutil
import zipfile
import zlib
from collections.abc import Collection, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .contents import disguised
from .drawn import Drawn, letters_in, own_pictures
from .ebook import LARGEST_COVER, Cover, cover_of
from .formats import MAX_EPUB_EXPANDED, _checked_zip, _legacy_name
from .markdown import MARKDOWN
from .markup import HAN
from .together import told
from .txt_reading import read_txt_document
from .txt_structure import TXT_NUMBER, _heading_numbers, paged_headings, txt_auto_title, txt_auto_titles
from .numerals import DIGITS, UNITS, _integer, _simplified
from .webpage import DOCUMENTS, EBOOKS, PAGE_SUFFIXES, PAGES, story_lines

_PARTS = re.compile(rf"([0-9]+|[{TXT_NUMBER}]+)")
_OPENING = re.compile(r"(?:序|楔子|引子|引言|前言|简介|簡介|内容简介|內容簡介|作品[简簡]介|作品相[关關]|封面)")
# The end of the story, the extra chapters, the words of the author.
_CLOSING = tuple(map(re.compile, ("尾声|尾聲|终章|終章|大结局|大結局", "番外", "后记|後記|后序|後序|完本")))
# 0001_第一章 雪 and 12. 雪: the number that a downloader puts before the name of a chapter.
_COUNTER = re.compile(r"\s*[\[【(（]?([0-9]+)[\]】)）]?[\s_.、．:：-]*")
# A heading may follow the title of the book or an address.
_HEAD_LINES = 5
_COPIED_LEAST = 100
# More files than a shelf holds are chapters, and a book has more chapters than a file of a few.
_SHELF, _OWN_CHAPTERS = 30, 5
_NOT_IN_NAMES = re.compile(r'[<>:"|?*\x00-\x1f]')


# The picture that a downloader saves beside the chapters.
_COVER = re.compile(r"(?:^|[/\\])(?:cover|folder|封面|обложка)\.(?:jpe?g|png)$", re.IGNORECASE)

_SIGN = re.compile(r"^#{1,3} (?=\S)", re.MULTILINE)


def _written(book: Path) -> str:
    """The text of a joined book. An editor of Windows that has saved it again changes only the ends of its lines."""
    return book.read_bytes().decode("utf-8-sig", "replace").replace("\r\n", "\n").rstrip()


@dataclass(frozen=True)
class Joined:
    text: str
    files: list[Path]
    # The files with no Chinese in them, such as a translation or a note of the downloader.
    skipped: list[Path]
    # The files with the text of another one, such as 第5章(1).txt.
    copies: list[Path]
    # The text of each of the files with its heading.
    chapters: list[str] = field(default_factory=list)

    def write(self, path: Path) -> None:
        path.write_text(self.text, encoding="utf-8", newline="")

    def like(self, book: Path) -> "Joined":
        """The same without the signs of headings, if the book was joined before they were written: its translation stays as it is."""
        plain = _SIGN.sub("", self.text)
        if plain == self.text or not book.is_file():
            return self
        before = _written(book)
        return replace(self, text=plain) if before and (plain.rstrip() == before or plain.startswith(before + "\n")) else self

    def growth(self, book: Path) -> str | None:
        """What was added since the book was joined: "" for nothing, None when it differs in the middle or was corrected by hand."""
        before = _written(book) if book.is_file() else ""
        if before == self.text.rstrip():
            return ""
        return self.text[len(before):] if before and self.text.startswith(before + "\n") else None


def whole_books(files: Sequence[Path], encoding: str | None = None) -> bool:
    """Whether the files are books of their own rather than the chapters or the volumes of one.

    Each has a name of its own, without a number that orders it, and its own chapters from the first one.
    """
    if not 2 <= len(files) <= _SHELF:
        return False
    names = [_simplified(path.stem).strip() for path in files]
    plain = {re.sub(rf"[{TXT_NUMBER}\s上中下()（）]", "", name) for name in names}
    if len(plain) < len(names) or any(_COUNTER.match(name) or txt_auto_title(name) is not None for name in names):
        return False
    for path in files:
        try:
            lines = read_txt_document(path, encoding, fingerprint=False).lines
        except (ValueError, OSError):
            return False
        numbers = [number for title in txt_auto_titles(lines).values() for number, kind in _heading_numbers(title) if kind in "章节回"]
        if len(set(numbers)) < _OWN_CHAPTERS or 1 not in numbers[:2]:
            return False
    return True


def joined_name(folder: Path) -> Path:
    """Beside the folder: inside it the next run would take the book for a chapter."""
    return folder.with_suffix(".txt") if is_archive(folder) or folder.suffix.lower() in PAGE_SUFFIXES and folder.is_file() else folder.with_name(folder.name + ".txt")


def _order(name: str) -> tuple:
    """第2章 before 第10章 and 第十章 after 第九章; a preface comes first and an afterword last."""
    name = _simplified(name)
    rank = 0 if _OPENING.match(name) else next((place for place, last in enumerate(_CLOSING, 2) if last.match(name)), 1)
    key: list[tuple[int, int, str]] = []
    for part in _PARTS.split(name):
        if part and all(character in DIGITS or character in UNITS or character.isdecimal() for character in part):
            key.append((0, _integer(part), ""))
        elif part:
            key.append((1, 0, part.casefold()))
    return rank, key


def _heading(stem: str) -> str:
    """The line that opens the chapter, from the name of its file."""
    if txt_auto_title(stem) is not None:
        return stem.strip()
    counter = _COUNTER.match(stem)
    if counter is None:
        return stem.strip() if HAN.search(stem) else ""
    rest = stem[counter.end():].strip()
    if rest[:1].isdigit() and re.match(r"\s*[0-9]+\s*[-–—~～至到]", stem):
        # 1-10.txt holds ten chapters, and they have headings of their own.
        return stem.strip()
    return rest if txt_auto_title(rest) is not None else f"第{int(counter[1])}章 {rest}".rstrip()


def named_by(patterns: Sequence[Path]) -> list[Path]:
    """The files that Том*.epub stands for. The shell of Windows hands such a name over as it is, and others put 10 before 2."""
    found: list[Path] = []
    for path in patterns:
        if "*" not in str(path) and "?" not in str(path) or path.exists():
            found.append(path)
            continue
        named = [Path(name) for name in glob.glob(str(path))]
        found += sorted(named, key=lambda name: (_order(name.stem), name.name)) or [path]
    return found


def is_archive(path: Path) -> bool:
    """A ZIP that may hold the chapters of a book; book.fb2.zip is a book itself."""
    return path.suffix.lower() == ".zip" and not path.name.lower().endswith(".fb2.zip") and path.is_file() and disguised(path) is None


def join_archive(archive: Path, encoding: str | None = None) -> Joined:
    """The same for the files of a ZIP, which are read without unpacking the archive beside it."""
    with _unpacked(archive) as folder:
        try:
            joined = join_folder(folder, encoding)
        except ValueError as exc:
            raise ValueError(str(exc).replace(str(folder), str(archive)).replace("В папке нет", "В архиве нет")) from exc.__cause__
        files, skipped, copies = ([archive / path.relative_to(folder) for path in paths] for paths in (joined.files, joined.skipped, joined.copies))
        return Joined(joined.text, files, skipped, copies, joined.chapters)


def _unpack(archive: Path, folder: Path) -> None:
    with archive.open("rb") as stream, _checked_zip(stream, "ZIP") as source:
        entries = source.infolist()
        if any(entry.flag_bits & 1 for entry in entries):
            raise RuntimeError("password")
        wanted = [entry for entry in entries if not entry.is_dir() and (
            Path(entry.filename).suffix.lower() in {".txt", *PAGE_SUFFIXES - EBOOKS} or _is_cover(entry.filename if entry.flag_bits & 0x800 else _legacy_name(entry.filename)))]
        if sum(entry.file_size for entry in wanted) > MAX_EPUB_EXPANDED:
            raise ValueError("Файлы архива занимают больше 512 МиБ.")
        # A note of the site beside the book is no book.
        largest = max((entry for entry in entries if entry.filename.lower().endswith((".epub", ".fb2", *EBOOKS))), key=lambda entry: entry.file_size, default=None)
        if largest is not None and largest.file_size > sum(entry.file_size for entry in wanted):
            book = largest.filename if largest.flag_bits & 0x800 else _legacy_name(largest.filename)
            raise ValueError(f"В архиве лежит книга {book}. Распакуйте архив и выберите её.")
        # A page and a file of Markdown have their pictures beside them.
        names = {entry.filename for entry in wanted}
        drawn = [entry for entry in entries if entry.filename not in names and entry.filename.lower().endswith((".png", ".jpg", ".jpeg"))] if any(
            Path(entry.filename).suffix.lower() in PAGES | MARKDOWN for entry in wanted) else []
        if sum(entry.file_size for entry in (*wanted, *drawn)) > MAX_EPUB_EXPANDED:
            drawn = []
        for entry in (*wanted, *drawn):
            name = entry.filename if entry.flag_bits & 0x800 else _legacy_name(entry.filename)
            # A name from the archive must not lead out of the folder, and Windows takes fewer characters than others.
            parts = [_NOT_IN_NAMES.sub("_", part)[-120:].strip() for part in re.split(r"[/\\]", name)]
            target = folder.joinpath(*(part for part in parts if part.strip(". ")))
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(entry) as packed, target.open("wb") as unpacked:
                shutil.copyfileobj(packed, unpacked)


def _is_cover(name: str) -> bool:
    return _COVER.search(name) is not None


@contextmanager
def _unpacked(archive: Path) -> Iterator[Path]:
    with TemporaryDirectory(prefix="ai-translator-join-") as directory:
        folder = Path(directory).resolve()
        try:
            _unpack(archive, folder)
        except (zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, NotImplementedError, RuntimeError, UnicodeDecodeError, OSError) as exc:
            # BZIP2 calls damaged data an OSError without a number, and a wrong offset in the archive is EINVAL.
            if isinstance(exc, OSError) and exc.errno not in (None, errno.EINVAL):
                raise
            raise ValueError(f"Архив {archive.name} повреждён или закрыт паролем. Распакуйте его и соберите книгу из папки.") from exc
        yield folder


def chapter_files(folder: Path) -> list[Path]:
    """The files of a folder with chapters in the order of their numbers: TXT ones, or else pages and documents."""
    def inside(suffixes: Collection[str]) -> list[Path]:
        # A browser puts what belongs to a page into a folder of its own: «Глава 1_files».
        return [path for path in folder.rglob("*") if path.suffix.lower() in suffixes and path.is_file()
                and not any(part.startswith(".") for part in path.relative_to(folder).parts)
                and not any(part.endswith(("_files", ".files")) for part in path.relative_to(folder).parts[:-1])]

    return _in_order(folder, inside({".txt"}) or inside(PAGE_SUFFIXES - EBOOKS))


def _in_order(folder: Path, files: list[Path]) -> list[Path]:
    def place(path: Path) -> list[tuple]:
        # A preface beside the folders of the volumes comes before them, and an afterword after them.
        *folders, _ = path.relative_to(folder).parts
        rank, key = _order(path.stem)
        return [*((1, *_order(part), part) for part in folders), (2 if rank > 1 else 0, rank, key, path.name)]

    return sorted(files, key=place)


@contextmanager
def _opened(source: Path) -> Iterator[Path]:
    if is_archive(source):
        with _unpacked(source) as folder:
            yield folder
    else:
        yield source


@contextmanager
def chapters_of(source: Path) -> Iterator[list[Path]]:
    """The files with the chapters of a folder or an archive while they are read."""
    with _opened(source) as folder:
        yield chapter_files(folder)


def pictures_of(source: Path) -> tuple[Cover | None, list[Drawn]]:
    """The cover that lies beside the chapters of a folder or an archive, and the pictures of the chapters that are documents."""
    with _opened(source) as folder:
        cover = next((picture for path in sorted(folder.rglob("*"), key=lambda path: (len(path.parts), path.name))
                      if _is_cover(path.name) and path.is_file() and path.stat().st_size <= LARGEST_COVER and (picture := cover_of(path.read_bytes())) is not None), None)
        if not any(path.suffix.lower() in DOCUMENTS | PAGES for path in chapter_files(folder)):
            return cover, []
        joined = join_folder(folder)
        found: list[Drawn] = []
        before: list[str] = []
        for path, text in zip(joined.files, joined.chapters, strict=True):
            lines = [letters for line in text.split("\n") if (letters := letters_in(line))]
            # A picture above all the text of a chapter goes under its heading.
            found += [((*before, *(said or lines[:1])), picture) for said, picture in own_pictures(path)]
            before = lines[-3:]
        return cover, found


def number_of(path: Path) -> int | None:
    """The number of the chapter by the name of its file: «012 Снег.txt», «Глава 12.html»."""
    found = _COUNTER.match(path.stem) or re.search(r"(?:глава|chapter|ch|гл)[\s_.-]*([0-9]+)", path.stem, re.IGNORECASE)
    return int(found[1]) if found else None


# 1-10.txt holds ten chapters with headings of their own.
_TEN = re.compile(r"\s*[0-9]")

# What the program itself writes beside a book: книга.ru.epub, книга.1-20.zh-ru.fb2.
_RESULT = re.compile(r"\.(?:zh-)?ru(?:\.fb2)?$", re.IGNORECASE)


def shelf(folder: Path, encoding: str | None = None) -> list[Path]:
    """The books of a folder, when its files are books of their own rather than chapters of one."""
    found = [path for path in folder.iterdir() if path.is_file() and not path.name.startswith(".") and not _RESULT.search(path.stem)]
    books = [path for path in found if path.suffix.lower() in {".epub", ".fb2", *EBOOKS} or path.name.lower().endswith(".fb2.zip")]
    # The TXT of a PDF lies beside it.
    texts = [path for path in found if path.suffix.lower() == ".txt" and path.stem not in {book.stem for book in books}]
    if len(texts) > 1:
        if not whole_books(texts, encoding):
            return []
        books += texts
    return sorted(books, key=lambda path: (*_order(path.stem), path.name))


def join_folder(folder: Path, encoding: str | None = None, only: Sequence[Path] | None = None) -> Joined:
    """The TXT files of the folder and its subfolders, or some of them, in the order of their numbers.

    A folder without TXT may hold saved pages of a site.
    """
    found = chapter_files(folder) if only is None else _in_order(folder, list(only))
    if not found and (books := [path.name for path in shelf(folder)]):
        raise ValueError(f"В папке {folder.name} лежат готовые книги: {', '.join(books[:3])}{' и другие' if len(books) > 3 else ''}. Соединять в них нечего.")
    if not found:
        raise ValueError(f"В папке нет файлов TXT, страниц HTML или документов Word: {folder}")

    chapters, files, skipped, copies = [], [], [], []
    known: set[str] = set()
    volume = folder
    for number, path in enumerate(found):
        told(number, len(found))
        try:
            lines = story_lines(path) if path.suffix.lower() in PAGE_SUFFIXES else [
                line.rstrip("\r\n") for line in read_txt_document(path, encoding, fingerprint=False).lines]
        except ValueError as exc:
            # The message of a reader may name the file itself.
            raise ValueError(str(exc) if path.name in str(exc) else f"{path.relative_to(folder)}: {exc}") from exc
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not any(HAN.search(line) for line in lines):
            skipped.append(path)
            continue
        # Two short chapters may say the same, a whole one does not.
        text = "".join("".join(lines).split())
        if text in known and len(text) >= _COPIED_LEAST:
            copies.append(path)
            continue
        known.add(text)
        opening = [line for line in lines if line.strip()][:_HEAD_LINES]
        # The name of a single file is that of the book.
        if (only is None or len(found) > 1) and not any(txt_auto_title(line) is not None for line in opening) and (heading := _heading(path.stem)):
            # «初雪» is a name that only the sign makes a heading.
            named = txt_auto_title(heading) is None and HAN.search(heading) is not None and _TEN.match(heading) is None and not txt_auto_titles(lines)
            if named and _SIGN.sub("", lines[0].strip()) == heading:
                lines.pop(0)
            lines.insert(0, f"# {heading}" if named else heading)
        if path.parent != volume:
            volume = path.parent
            if volume != folder and txt_auto_title(volume.name) is not None:
                lines.insert(0, volume.name.strip())
        chapters.append("\n".join(lines))
        files.append(path)
    if not files:
        raise ValueError(f"В файлах нет китайского текста: {folder}")
    # The pages of one chapter, 第12章 初见(2/3), go on where the one before ended.
    book = ("\n\n".join(chapters) + "\n").split("\n")
    pages = paged_headings(book)
    kept = [pages.get(index, line) for index, line in enumerate(book)
            if pages.get(index) != "" and not (not line and pages.get(index + 1) == "")]
    return Joined("\n".join(kept), files, skipped, copies, chapters)
