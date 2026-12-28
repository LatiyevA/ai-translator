"""The chapters, the paragraphs and the notes of a finished EPUB or FB2, to print the book in another format."""

import base64
import binascii
import posixpath
import re
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import cache
from pathlib import Path
from urllib.parse import unquote

from lxml import etree

from .amends import _xhtml_numeric_entities, open_preformatted, respelled, without_stray_signs
from .declared import _decode_declared
from .ebook import LARGEST_COVER, Cover, Novel, Original, Picture, Section, cover_of, picture_size
from .emphasis import Kinds, classes_of, kinds_of, plain, sparing, whole
from .footnotes import _CLOSE, _MARK, _OPEN
from .markup import EPUB_TYPE, HAN, XLINK_HREF, _chinese_language, _name, shifted

_XML_LANG, _XML_ID = ("{http://www.w3.org/XML/1998/namespace}" + name for name in ("lang", "id"))
_CYRILLIC = re.compile("[А-Яа-яЁё]")
_BLOCKS = frozenset("""address article aside blockquote body caption center dd details div dl dt fieldset figcaption figure footer form h1 h2 h3 h4 h5 h6
header hgroup li main menu nav ol p pre section summary table tbody tfoot thead tr ul
annotation cite epigraph poem stanza subtitle text-author title v date""".split())
_NOT_PRINTED = frozenset("script style template head rt rp audio video object iframe math binary".split())
_HEADINGS = {f"h{level}": level for level in range(1, 7)}
# [1], (2), ①, * and «примечание 3»: the text of a link to a note, and of the link back.
_SIGN = re.compile(r"[\s\[({（【〔]*(?:[0-9]{1,4}|[*†‡※↩↑^]+︎?|[①-⑳]|[注註]\s?[0-9]*|прим\w*\.?\s?[0-9]*)[\s\])}）】〕]*")
_NOTE_KINDS = frozenset(("footnote", "endnote", "rearnote", "note"))
_LONGEST_NOTE, _LONGEST_HEADING = 3000, 200
# A picture that stands in so many places, or is smaller than so many pixels, is a line or a sign and no illustration.
_ORNAMENT, _SMALL = 4, 80
# The cover is shown again on the first pages of a book.
_COVER_PAGES = 3
_LARGEST_SHEET = 1024 * 1024
_LONGEST_ABOUT = 5000
_NEW_LINES = frozenset(("stanza", "poem", "cite", "epigraph"))


def _words(text: str) -> str:
    return " ".join(text.replace("\u00a0", " ").split())


def _key(text: str) -> str:
    return re.sub(r"\W+", " ", text).strip().casefold()


@dataclass
class _Piece:
    """A paragraph, a heading, an entry of the contents that points here, or an empty text for a break."""
    text: str
    kind: str = "text"
    level: int = 0
    image: Cover | None = None


@dataclass
class _Reader:
    """What is printed, in order. ``notes`` maps the places of the notes to their elements."""
    notes: dict[tuple[str, str], etree._Element] = field(default_factory=dict)
    entries: dict[tuple[str, str], list[tuple[int, str]]] = field(default_factory=dict)
    texts: dict[int, str] = field(default_factory=dict)
    # Reads an illustration by the page and the link that it stands under.
    image: Callable[[str, str], Cover | None] = lambda page, link: None
    # What the style sheets make of a class: italics or bold type.
    classes: Mapping[str, Kinds] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.blocks = set(self.notes.values())

    def target(self, link: etree._Element, page: str) -> tuple[str, str] | None:
        path, _, fragment = (link.get("href") or link.get(XLINK_HREF) or "").partition("#")
        if not fragment or ":" in path:
            return None
        return posixpath.normpath(posixpath.join(posixpath.dirname(page), unquote(path))) if path else page, unquote(fragment)

    def note(self, element: etree._Element) -> str:
        """The text of a note without its own number and the link back."""
        parts: list[str] = []

        def visit(node: etree._Element) -> None:
            name = _name(node)
            if name in _NOT_PRINTED or name in ("a", "title", "sup") and _SIGN.fullmatch(_words("".join(node.itertext()))):
                return
            apart = " " if name in _BLOCKS or name == "br" else ""
            parts.append(apart + (node.text or ""))
            for child in node:
                if isinstance(child.tag, str):
                    visit(child)
                parts.append(child.tail or "")
            parts.append(apart)

        visit(element)
        return re.sub(r"^[\s.:—–-]+", "", _words("".join(parts)))

    def pieces(self, root: etree._Element, page: str = "") -> Iterator[_Piece]:
        waiting: list[str] = []
        found: list[_Piece] = []
        drawn: list[_Piece] = []
        # The italics and the bold type that the place is in.
        inside: list[tuple[str, str]] = []

        def flush(kind: str = "text", level: int = 0) -> None:
            text = _words(whole("".join([*waiting, *(end for _, end in reversed(inside))])))
            waiting[:] = [start for start, _ in inside]
            if kind != "text":
                text = plain(text)
            if plain(text):
                found.append(_Piece(text, kind, level))
            # A picture inside a paragraph goes under it.
            found.extend(drawn)
            drawn.clear()

        def visit(node: etree._Element, kind: str, level: int) -> None:
            name = _name(node)
            identifier = node.get("id") or node.get(_XML_ID) or ""
            if entries := self.entries.get((page, identifier)) if identifier else None:
                # A mark inside a paragraph belongs to the paragraph.
                place = len(found)
                if not plain(_words("".join(waiting))):
                    waiting[:] = [start for start, _ in inside]
                found[place:place] = [_Piece(label, "entry", depth) for depth, label in entries]
            if name in _NOT_PRINTED or node in self.blocks:
                return
            if name in ("img", "image"):
                if (image := self.image(page, node.get("src") or node.get(XLINK_HREF) or node.get("href") or "")) is not None:
                    drawn.append(_Piece(_words(node.get("alt") or ""), "picture", image=image))
                return
            if name in ("sup", "sub") and not any(_name(inner) == "a" for inner in node.iter("{*}*")):
                text = "".join(node.itertext())
                small = shifted(plain("".join(waiting[-3:]))[-6:], text, lowered=name == "sub")
                if small and small != text:
                    waiting.append(small)
                    return
            block = name in _BLOCKS
            if name in _NEW_LINES or name == "p" and "break" in node.get("class", "").split():
                # A stanza, a letter and a motto stand apart, as does the paragraph after a break in the books of this program.
                flush(kind, level)
                found.append(_Piece(""))
            if block:
                flush(kind, level)
                if _chinese_language(node.get(_XML_LANG) or node.get("lang") or "") and name in ("p", "span"):
                    kind = "original"
                elif name in _HEADINGS:
                    kind, level = "heading", _HEADINGS[name]
            elif name == "span" and _chinese_language(node.get(_XML_LANG) or node.get("lang") or "") and kind == "text":
                flush(kind, level)
                waiting.append("".join(node.itertext()))
                flush("original")
                return
            if name == "br" and kind == "text":
                flush(kind, level)
            elif name == "br":
                waiting.append(" ")
            elif name in ("hr", "empty-line"):
                flush(kind, level)
                found.append(_Piece(""))
            elif name in ("td", "th") and plain(_words("".join(waiting))):
                waiting.append(" | ")
            elif name == "a" and (target := self.target(node, page)) in self.notes and target is not None:
                number = len(self.texts) + 1
                if text := self.note(self.notes[target]):
                    self.texts[number] = text
                    if not _SIGN.fullmatch(_words("".join(node.itertext()))):
                        waiting.append("".join(node.itertext()))
                    waiting.append(f"{_OPEN}{number}{_CLOSE}")
                return
            kinds = [mark for mark in kinds_of(node, self.classes) if mark not in inside]
            for mark in kinds:
                inside.append(mark)
                waiting.append(mark[0])
            waiting.append(node.text or "")
            for child in node:
                if isinstance(child.tag, str):
                    visit(child, kind, level)
                waiting.append(child.tail or "")
            for _ in kinds:
                waiting.append(inside.pop()[1])
            if block:
                flush(kind, level)
            if name in _NEW_LINES:
                found.append(_Piece(""))

        for depth, label in self.entries.get((page, ""), []):
            found.append(_Piece(label, "entry", depth))
        visit(root, "text", 0)
        flush()
        yield from found


def _collect_notes(pages: list[tuple[str, etree._Element]]) -> dict[tuple[str, str], etree._Element]:
    """The elements that the links of the text name as notes, in the order of the links."""
    places: dict[tuple[str, str], etree._Element] = {}
    for page, root in pages:
        for node in root.iter("{*}*"):
            if identifier := node.get("id") or node.get(_XML_ID):
                places.setdefault((page, identifier), node)
    reader, notes, blocks = _Reader(), {}, set()
    for page, root in pages:
        for link in root.iter("{*}a"):
            target = reader.target(link, page)
            if target is None or (node := places.get(target)) is None or target in notes or any(above in blocks for above in link.iterancestors()):
                continue
            named = "noteref" in link.get(EPUB_TYPE, "").split() or link.get("role") == "doc-noteref" or link.get("type") == "note" \
                or bool(_NOTE_KINDS & set(node.get(EPUB_TYPE, "").split()))
            if not named and not _SIGN.fullmatch(_words("".join(link.itertext()))):
                continue
            while _name(node) not in _BLOCKS and node.getparent() is not None:
                node = node.getparent()
            if _name(node) == "body" or _name(node) in _HEADINGS or node in link.iterancestors() or len(_words("".join(node.itertext()))) > _LONGEST_NOTE:
                continue
            notes[target] = node
            blocks.add(node)
    return notes


def _sections(pieces: list[_Piece]) -> list[Section]:
    """Paragraphs under headings. An entry of the contents makes the line that repeats it a heading, or gives a heading itself."""
    listed = any(piece.kind == "entry" for piece in pieces)
    ranks = {level: rank for rank, level in enumerate(sorted({piece.level for piece in pieces if piece.kind == "heading"}), 1)}
    sections = [Section()]
    waiting: _Piece | None = None
    depth = 0
    # The pictures between an entry of the contents and its heading belong to the chapter that opens there.
    held: list[str] = []

    def open_section(title: str, level: int) -> None:
        sections.append(Section(plain(title), min(3, max(1, level)), held.copy()))
        held.clear()

    for piece in pieces:
        if piece.image is not None:
            (held if waiting is not None else sections[-1].paragraphs).append(Picture(piece.text, piece.image))
            continue
        if piece.kind == "entry":
            if waiting is not None:
                open_section(waiting.text, waiting.level)
            waiting, depth = piece, piece.level
            continue
        if not piece.text:
            if waiting is None and sections[-1].paragraphs and sections[-1].paragraphs[-1]:
                sections[-1].paragraphs.append("")
            continue
        if waiting is not None:
            entry, waiting = waiting, None
            same = _key(piece.text) == _key(entry.text) or len(_key(piece.text)) > 3 and _key(piece.text) in _key(entry.text)
            if piece.kind == "heading" or same and len(piece.text) <= _LONGEST_HEADING:
                open_section(piece.text if piece.kind == "heading" else max(piece.text, entry.text, key=len), entry.level)
                continue
            open_section(entry.text, entry.level)
        if piece.kind == "heading":
            before = sections[-1]
            if before.title and _key(before.title) == _key(piece.text) and not before.paragraphs:
                continue
            open_section(piece.text, depth + 1 if listed and depth else ranks[piece.level])
        else:
            sections[-1].paragraphs.append(Original(piece.text) if piece.kind == "original" else piece.text)
    if waiting is not None:
        open_section(waiting.text, waiting.level)
    for section in sections:
        while section.paragraphs and not section.paragraphs[-1]:
            section.paragraphs.pop()
    if everywhere := sparing([line for section in sections for line in section.paragraphs if type(line) is str]):
        needless = re.compile(f"[{''.join(mark for kind in everywhere for mark in kind)}]")
        for section in sections:
            section.paragraphs = [needless.sub("", line) if type(line) is str else line for line in section.paragraphs]
    return [section for section in sections if section.title or section.paragraphs]


def _illustrations(pieces: list[_Piece]) -> list[_Piece]:
    """The pieces without the small pictures and those that repeat, which only adorn the page."""
    amounts = Counter(piece.image for piece in pieces if piece.image is not None)
    return [piece for piece in pieces if piece.image is None
            or amounts[piece.image] < _ORNAMENT and max(picture_size(piece.image, (_SMALL, _SMALL))) >= _SMALL]


def _without_title_page(novel: Novel) -> Novel:
    """The book gets a title page of its own, so the title and the author at its very beginning go, and the cover once more."""
    for section in novel.sections[:_COVER_PAGES]:
        section.paragraphs = [line for line in section.paragraphs if not isinstance(line, Picture) or line.image != novel.cover]
    novel.sections = [section for section in novel.sections if section.title or section.paragraphs]
    said = {_key(novel.title), _key(novel.author), _key(f"{novel.title} {novel.author}"), ""}
    while novel.sections:
        first = novel.sections[0]
        if first.title and _key(first.title) in said:
            first.title, first.level = "", 0
        while not first.title and first.paragraphs and _key(first.paragraphs[0]) in said:
            first.paragraphs.pop(0)
        if first.title or first.paragraphs:
            break
        novel.sections.pop(0)
    # The name of the book stood above all the chapters: they move up.
    if extra := min((section.level for section in novel.sections if section.title), default=1) - 1:
        for section in novel.sections:
            section.level = max(0, section.level - extra)
    return novel


def _parsed(data: bytes) -> etree._Element | None:
    data = _decode_declared(data)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, recover=True)
    root = etree.fromstring(data, parser)
    if parser.error_log and (mended := without_stray_signs(_xhtml_numeric_entities(data))) != data:
        root = etree.fromstring(mended, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True, recover=True))
    return root


def _title(lines: list[str]) -> str:
    """«Глава 1» over «Ночь» is «Глава 1. Ночь»."""
    text = ""
    for line in lines:
        text += (". " if text and text[-1].isalnum() and line[:1].isupper() else " " if text else "") + line
    return text


def _said_of(text: str) -> str:
    """What the book is about, as lines without the tags that a shop puts there. Left out while it is still in Chinese."""
    lines = [_words(re.sub(r"<[^<>]*>", "", line)) for line in re.split(r"\n|<br\s*/?>|</(?:p|div|li)>", text, flags=re.IGNORECASE)]
    said = "\n".join(filter(None, lines))
    return "" if HAN.search(said) and not _CYRILLIC.search(said) else said[:_LONGEST_ABOUT]


def _series(name: str, number: str) -> tuple[str, str]:
    # Calibre writes 2.0 for the second book.
    number = re.sub(r"\.0+$", "", number.strip())
    return ("", "") if not name.strip() or HAN.search(name) and not _CYRILLIC.search(name) else (_words(name), number if re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", number) else "")


def novel_from_fb2(data: bytes, name: str, moment: datetime) -> Novel:
    root = _parsed(data)
    if root is None:
        raise ValueError("Не удалось прочитать готовый FB2.")
    information = root.find("./{*}description/{*}title-info")

    def said(path: str) -> str:
        node = information.find(path) if information is not None else None
        return _words("".join(node.itertext())) if node is not None else ""

    authors = []
    for author in information.findall("{*}author") if information is not None else ():
        parts = [_words(author.findtext(f"{{*}}{part}") or "") for part in ("first-name", "middle-name", "last-name")]
        authors.append(" ".join(filter(None, parts)) or _words(author.findtext("{*}nickname") or ""))
    binaries = {node.get("id", ""): node for node in root.findall("{*}binary")}

    @cache
    def image(page: str, link: str) -> Cover | None:
        if (binary := binaries.get(link.removeprefix("#"))) is None:
            return None
        try:
            return cover_of(base64.b64decode("".join((binary.text or "").split())))
        except (binascii.Error, ValueError):
            return None

    shown = information.find("./{*}coverpage/{*}image") if information is not None else None
    cover = image("", shown.get(XLINK_HREF, "")) if shown is not None else None
    bodies = root.findall("{*}body")
    reader = _Reader(_collect_notes([("", body) for body in bodies]), image=image)
    pieces: list[_Piece] = []

    def walk(node: etree._Element, depth: int) -> None:
        for child in node:
            if not isinstance(child.tag, str) or child in reader.blocks:
                continue
            if _name(child) == "section":
                walk(child, depth + 1)
            elif _name(child) == "title":
                title = list(reader.pieces(child))
                pieces.append(_Piece(_title([plain(piece.text) for piece in title if piece.text and piece.image is None]), "heading", depth))
                pieces.extend(piece for piece in title if piece.image is not None)
            else:
                pieces.extend(reader.pieces(child))

    for index, body in enumerate(bodies):
        if index and all(section in reader.blocks or not _words("".join(section.itertext())) for section in body.findall("{*}section")):
            continue
        walk(body, 0)
    pieces = _illustrations([piece for piece in pieces if piece.text or piece.kind in ("text", "picture")])
    novel = Novel(said("{*}book-title") or name, ", ".join(filter(None, authors)), _sections(pieces), moment, cover, reader.texts)
    if information is not None:
        annotation, sequence = information.find("{*}annotation"), information.find("{*}sequence")
        novel.about = _said_of("\n".join("".join(line.itertext()) for line in annotation)) if annotation is not None else ""
        novel.series = _series(sequence.get("name", ""), sequence.get("number", "")) if sequence is not None else ("", "")
    return _without_title_page(novel)


def novel_from_fb2_zip(path: Path, name: str, moment: datetime) -> Novel:
    with zipfile.ZipFile(path) as archive:
        inner = next((entry for entry in archive.namelist() if entry.lower().endswith(".fb2") and not entry.startswith("__MACOSX/")), None)
        if inner is None:
            raise ValueError("В архиве нет книги FB2.")
        return novel_from_fb2(archive.read(inner), name, moment)


def _contents(archive: zipfile.ZipFile, page: str, root: etree._Element) -> list[tuple[str, str, int, str]]:
    """The entries of a table of contents: the page, the place on it, the depth and the label."""
    entries = []

    def add(link: str, depth: int, label: str) -> None:
        path, _, fragment = link.partition("#")
        if label and path:
            entries.append((posixpath.normpath(posixpath.join(posixpath.dirname(page), unquote(path))), unquote(fragment), depth, label))

    if (points := root.find("{*}navMap")) is not None:
        for point in points.iter("{*}navPoint"):
            content = point.find("{*}content")
            add(content.get("src", "") if content is not None else "", sum(_name(above) == "navPoint" for above in point.iterancestors()) + 1,
                _words("".join(point.find("{*}navLabel").itertext())) if point.find("{*}navLabel") is not None else "")
        return entries
    contents = next((nav for nav in root.iter("{*}nav") if "toc" in nav.get(EPUB_TYPE, "").split()), None)
    for link in contents.iter("{*}a") if contents is not None else ():
        add(link.get("href", ""), sum(_name(above) == "ol" for above in link.iterancestors()), _words("".join(link.itertext())))
    return entries


def novel_from_epub(path: Path, name: str, moment: datetime) -> Novel:
    with zipfile.ZipFile(path) as archive:
        files = {info.filename: info for info in archive.infolist()}

        names = frozenset(files)

        def read(entry: str) -> etree._Element | None:
            if entry not in files or (root := _parsed(archive.read(files[entry]))) is None:
                return None
            respelled(root.getroottree(), entry, names)
            open_preformatted(root)
            return root

        container = read("META-INF/container.xml")
        rootfile = container.find(".//{*}rootfile") if container is not None else None
        package_name = rootfile.get("full-path", "") if rootfile is not None else ""
        package = read(package_name)
        if package is None:
            raise ValueError("Не удалось прочитать готовый EPUB.")

        def place(href: str) -> str:
            return posixpath.normpath(posixpath.join(posixpath.dirname(package_name), unquote(href)))

        manifest = {item.get("id"): item for item in package.findall("./{*}manifest/{*}item")}
        tables = [place(item.get("href", "")) for item in manifest.values() if "nav" in item.get("properties", "").split()]
        tables += [place(item.get("href", "")) for item in manifest.values() if item.get("media-type") == "application/x-dtbncx+xml"]
        entries: dict[tuple[str, str], list[tuple[int, str]]] = {}
        for table in tables:
            if (root := read(table)) is not None and (found := _contents(archive, table, root)):
                for page, fragment, depth, label in found:
                    entries.setdefault((page, fragment), []).append((depth, label))
                break
        pages = []
        for reference in package.findall("./{*}spine/{*}itemref"):
            item = manifest.get(reference.get("idref"))
            page = place(item.get("href", "")) if item is not None else ""
            if page in tables or (root := read(page)) is None or (body := root.find("{*}body")) is None:
                continue
            pages.append((page, body, reference.get("linear") != "no"))
        identified = {(page, node.get("id") or node.get(_XML_ID)) for page, body, _ in pages for node in body.iter("{*}*")}
        # An entry that names a place which is not there leads to the page.
        for page, fragment in list(entries):
            if fragment and (page, fragment) not in identified:
                entries.setdefault((page, ""), []).extend(entries.pop((page, fragment)))

        @cache
        def image(page: str, link: str) -> Cover | None:
            entry = posixpath.normpath(posixpath.join(posixpath.dirname(page), unquote(link.partition("#")[0])))
            return cover_of(archive.read(files[entry])) if ":" not in link and entry in files and files[entry].file_size <= LARGEST_COVER else None

        sheets = [archive.read(files[sheet]).decode("utf-8", "replace") for item in manifest.values()
                  if item.get("media-type") == "text/css" and (sheet := place(item.get("href", ""))) in files and files[sheet].file_size <= _LARGEST_SHEET]
        sheets += {"".join(style.itertext()): None for _, body, _ in pages for style in body.getroottree().iter("{*}style")}
        reader = _Reader(_collect_notes([(page, body) for page, body, _ in pages]), entries, image=image, classes=classes_of(sheets))
        pieces = _illustrations([piece for page, body, linear in pages if linear for piece in reader.pieces(body, page)])
        metadata = package.find("./{*}metadata")

        def said(tag: str) -> list[str]:
            return [text for node in metadata.findall(f"{{*}}{tag}") if (text := _words("".join(node.itertext())))] if metadata is not None else []

        pictures = [item for item in manifest.values() if "cover-image" in item.get("properties", "").split()]
        for meta in metadata.findall("{*}meta") if metadata is not None else ():
            if meta.get("name") == "cover" and (item := manifest.get(meta.get("content"))) is not None:
                pictures.append(item)
        cover = next((drawn for item in pictures if (drawn := image(package_name, item.get("href", ""))) is not None), None)
        novel = Novel(next(iter(said("title")), name), ", ".join(said("creator")), _sections(pieces), moment,
                      cover, reader.texts)
        if metadata is not None:
            novel.about = _said_of("\n".join("".join(node.itertext()) for node in metadata.findall("{*}description")))
            told = {meta.get("name") or meta.get("property"): meta.get("content") or meta.text or "" for meta in metadata.findall("{*}meta")}
            novel.series = _series(told.get("calibre:series") or told.get("belongs-to-collection") or "", told.get("calibre:series_index") or told.get("group-position") or "")
    return _without_title_page(novel)


def only_translated(novel: Novel) -> Novel:
    """The book without the chapters that this run left in Chinese."""
    def russian(text: str) -> bool:
        return isinstance(text, (Original, Picture)) or not HAN.search(text) or _CYRILLIC.search(text) is not None

    left = {number for number, note in novel.notes.items() if not russian(note)}
    kept = []
    for section in novel.sections:
        if left:
            section.paragraphs = [line if isinstance(line, (Original, Picture)) else _MARK.sub(lambda mark: "" if int(mark[1]) in left else mark[0], line)
                                  for line in section.paragraphs]
        lines = [line for line in section.paragraphs if russian(line)]
        told = any(line and not isinstance(line, Picture) for line in section.paragraphs)
        if (section.title and russian(section.title)) or any(line and not (told and isinstance(line, Picture)) for line in lines):
            section.paragraphs = lines
            section.title = section.title if russian(section.title) else ""
            kept.append(section)
    novel.sections = kept
    return novel
