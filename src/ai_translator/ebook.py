"""An EPUB or an FB2 made from a translated TXT, with the title, the author and the table of contents."""

import base64
import hashlib
import re
import struct
import zipfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from lxml import etree

from .emphasis import dress
from .footnotes import Notes, link_fb2, link_page, with_notes, without_marks

# A paragraph of the original beside its translation. None stands for an empty line, a pair of empty strings
# for a line that belongs to the paragraph above.
Line = tuple[str, str] | None

EPUB_NS, XHTML_NS = "http://www.idpf.org/2007/opf", "http://www.w3.org/1999/xhtml"
DC_NS, NCX_NS = "http://purl.org/dc/elements/1.1/", "http://www.daisy.org/z3986/2005/ncx/"
XLINK_NS = "http://www.w3.org/1999/xlink"
OPS_NS, FB2_NS = "http://www.idpf.org/2007/ops", "http://www.gribuser.ru/xml/fictionbook/2.0"
# Readers open a book faster when a chapter without headings is split into several files.
PARAGRAPHS_PER_FILE = 1500
# So many headings in a row with nothing between them are the contents printed at the start of the TXT.
CONTENTS_LIST = 3
LONGEST_LABEL = 80
LONGEST_HEADING = 160
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff\ud800-\udfff]")
_NAMED = re.compile(r"(?:书名|書名|小说名|作品)?\s*[:：]?\s*《([^《》]{1,60})》\s*"
                    r"(?:[（(【\[][^()（）]{0,20}[)）】\]]|\S{0,6})?")
# 书名：雪夜 and 【书名】：雪夜.
_LABELLED = re.compile(r"[【\[]?(?:书名|書名|小说名|小說名)[】\]]?\s*[:：]\s*\S.{0,60}")
_AUTHOR = re.compile(r"(?:.*[\s》])?[【\[]?(?:作者|文)[】\]]?\s*[:：/／]\s*\S.{0,40}")
_AUTHOR_NAME = re.compile(r"(?:^|.*[\s»”\".,;\[【])(?:автор|авторство|текст)[\]】]?\s*[:：—–-]\s*(\S.*)", re.IGNORECASE)
_VALUE = re.compile(r"[^:：—–]{1,40}[:：—–]\s*(\S.*)")
_QUOTED = re.compile("«(.+)»|“(.+)”|\"(.+)\"")
# The longest line above 作者：… that is taken for the title of the book.
_TITLE_LINE = 30
_SENTENCE = re.compile("[。！？!?；;…:：，,]|https?|www", re.IGNORECASE)
_STYLE = """body { margin: 0 5%; }
h1, h2, h3 { text-align: center; margin: 2em 0 1em; line-height: 1.3; page-break-after: avoid; break-after: avoid; }
p { margin: 0; text-indent: 1.5em; line-height: 1.4; text-align: justify; hyphens: auto; -webkit-hyphens: auto; }
h1, h2, h3 { hyphens: manual; -webkit-hyphens: manual; }
sup { line-height: 0; }
aside { margin-top: 0.8em; font-size: 0.85em; }
aside p { text-indent: 0; }
p.break { margin-top: 1.2em; }
p.cover { text-align: center; text-indent: 0; }
p.cover img { max-width: 100%; max-height: 95vh; }
p.original { opacity: 0.65; margin-bottom: 0.4em; }
p.picture { text-align: center; text-indent: 0; margin: 1em 0; }
p.picture img { max-width: 100%; max-height: 95vh; }
"""


class Original(str):
    """A paragraph in Chinese under its translation, in a bilingual book."""


# A larger picture only slows the reader down.
LARGEST_COVER = 20 * 1024 * 1024


@dataclass(frozen=True)
class Cover:
    data: bytes
    media_type: str

    @property
    def filename(self) -> str:
        return "cover.png" if self.media_type == "image/png" else "cover.jpg"


def picture_size(cover: Cover, unknown: tuple[int, int] = (2, 3)) -> tuple[int, int]:
    """The width and the height in pixels; a page of a book when the picture does not tell."""
    data = cover.data
    if cover.media_type == "image/png" and data[12:16] == b"IHDR" and len(data) >= 24:
        width, height = struct.unpack(">II", data[16:24])
        return (width, height) if width and height else unknown
    place = 2
    while cover.media_type == "image/jpeg" and place + 9 <= len(data) and data[place] == 0xFF:
        marker = data[place + 1]
        if marker == 0xFF:
            place += 1
        elif marker in range(0xC0, 0xD0) and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[place + 5:place + 9])
            return (width, height) if width and height else unknown
        else:
            place += 2 + struct.unpack(">H", data[place + 2:place + 4])[0]
    return unknown


class Picture(str):
    """An illustration between the paragraphs. As a text it says what is drawn, for a reader who cannot see it."""

    image: Cover

    def __new__(cls, text: str, image: Cover) -> "Picture":
        picture = super().__new__(cls, text or "Иллюстрация")
        picture.image = image
        return picture


def cover_of(data: bytes) -> Cover | None:
    """The picture as a cover, told by its content, if books can show it."""
    if len(data) <= LARGEST_COVER:
        for start, media_type in ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png")):
            if data.startswith(start):
                return Cover(data, media_type)
    return None


def cover_beside(book: Path) -> tuple[Path, Cover] | None:
    """The picture with the name of the book, as downloaders and libraries save its cover."""
    for suffix in (".jpg", ".jpeg", ".png"):
        path = book.with_suffix(suffix)
        if path.is_file() and path.stat().st_size <= LARGEST_COVER and (picture := cover_of(path.read_bytes())) is not None:
            return path, picture
    return None


def read_cover(path: Path) -> Cover:
    """The picture for the cover, told by its content: a PNG is often saved under the name of a JPEG."""
    if path.stat().st_size > LARGEST_COVER:
        raise ValueError(f"Обложка {path.name} больше {LARGEST_COVER // (1024 * 1024)} МиБ. Уменьшите картинку.")
    if (cover := cover_of(path.read_bytes())) is not None:
        return cover
    raise ValueError(f"Обложка {path.name} должна быть картинкой JPEG или PNG.")


@dataclass
class Section:
    title: str = ""
    # 0 for the text before the first heading, 1 for the outermost headings, more for those inside them.
    level: int = 0
    # An empty string stands for a break between scenes.
    paragraphs: list[str] = field(default_factory=list)


@dataclass
class Novel:
    title: str
    author: str
    sections: list[Section]
    moment: datetime
    cover: Cover | None = None
    # The footnotes that the marks in the paragraphs stand for.
    notes: Notes = field(default_factory=dict)
    # What the book is about, by lines, and its series with the number in it.
    about: str = ""
    series: tuple[str, str] = "", ""

    @property
    def pictures(self) -> dict[Cover, str]:
        """Every illustration of the text once, with the name of its file."""
        images = dict.fromkeys(line.image for section in self.sections for line in section.paragraphs if isinstance(line, Picture))
        return {image: image.filename.replace("cover", f"picture{number}") for number, image in enumerate(images, 1)}

    @property
    def identifier(self) -> str:
        text = "\n".join([self.title, self.author, *(line for section in self.sections
                                                     for line in (section.title, *section.paragraphs))])
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return f"{digest[:8]}-{digest[8:12]}-5{digest[13:16]}-8{digest[17:20]}-{digest[20:32]}"


def _clean(text: str) -> str:
    return " ".join(_CONTROL.sub(" ", text).split())


def _shortened(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def credit_lines(sources: Sequence[str]) -> list[int]:
    """Which of the Chinese lines before the first chapter name the book and its author, as ``_credits`` reads them."""
    found: list[int] = []
    for place, source in enumerate(map(str.strip, sources)):
        author = _AUTHOR.fullmatch(source) is not None
        if author and place and place - 1 not in found and len(above := sources[place - 1].strip()) <= _TITLE_LINE and not _SENTENCE.search(above):
            found.append(place - 1)
        if author or _LABELLED.fullmatch(source) or (named := _NAMED.match(source)) is not None and named.end() == len(source):
            found.append(place)
    return found


def _credits(lines: Iterable[Line]) -> tuple[str, str, set[int]]:
    """The Russian title and author from the lines before the first chapter, 《雪夜》 and 作者：林某, and the lines used.

    The title page shows both, so the lines themselves would only repeat it.
    """
    title = author = ""
    used: set[int] = set()
    earlier: tuple[str, str, int] | None = None
    for index, line in enumerate(lines):
        if line is None:
            continue
        source, text = line[0].strip(), _clean(line[1].strip().partition("\n")[0])
        if not source or not text:
            continue
        named = _NAMED.match(source)
        credit = _AUTHOR_NAME.match(text) if _AUTHOR.fullmatch(source) else None
        if credit is not None and not author:
            author = credit[1].strip(" .»")
            used.add(index)
        if title:
            pass
        elif named is not None and (credit is not None or named.end() == len(source)):
            head = text[:credit.start(1)] if credit is not None else text
            if quoted := _QUOTED.search(head):
                title = next(filter(None, quoted.groups())).strip()
                used.add(index)
        elif _LABELLED.fullmatch(source) and (value := _VALUE.fullmatch(text)):
            title = value[1].strip(" «»“”\"")
            used.add(index)
        elif credit is not None and earlier is not None and len(earlier[0]) <= _TITLE_LINE and not _SENTENCE.search(earlier[0]):
            # The usual head of a web novel: its title alone on a line, then the author.
            title = earlier[1].strip(" «»“”\"")
            used.add(earlier[2])
        earlier = source, text, index
    return title, author, used


# The sign of a heading in a TXT, which the other formats need no more.
_SIGNS = re.compile(r"^#{1,6}\s+|\s+#+$")


def novel(lines: list[Line], headings: dict[int, tuple[int, str]], name: str, moment: datetime, pictures: Mapping[int, Sequence[Cover]] | None = None) -> Novel:
    """Arrange the translated lines; ``headings`` maps a line to its level and the title the user gave it, if any, and ``pictures`` a line to what is drawn after it."""
    filled: list[int] = []
    # The paragraphs with an empty line above them.
    apart: set[int] = set()
    empty = False
    for index, line in enumerate(lines):
        if line is None:
            empty = True
        elif line[1].strip():
            if empty and filled:
                apart.add(index)
            filled.append(index)
            empty = False
    follows = dict(zip(filled, filled[1:]))
    headings = {index: headings[index] for index in filled if index in headings}
    run: list[int] = []
    for index in filled:
        if index in headings:
            run.append(index)
        if index not in headings or follows.get(index) is None:
            run = []
        elif follows[index] not in headings:
            # The last heading of the run has a text of its own.
            if len({lines[place][0].strip() for place in run}) > CONTENTS_LIST:  # type: ignore[index]
                again = any(place > index and lines[place][0].strip() == lines[index][0].strip()  # type: ignore[index]
                            for place in headings)
                for place in run if again else run[:-1]:
                    del headings[place]
            run = []
    # In a file that separates all paragraphs by an empty line such a line says nothing about the scenes.
    scenes = len(apart) * 3 < len(filled)
    first = min(headings, default=len(lines))
    title, author, credits = _credits(lines[:min(first, 40)])
    drawn = dict(pictures or {})
    sections = [Section(paragraphs=[Picture("", image) for image in drawn.pop(-1, ())])]
    previous: int | None = None
    for index in filled:
        for place in [place for place in drawn if place < index]:
            sections[-1].paragraphs += [Picture("", image) for image in drawn.pop(place)]
        source, text = lines[index]  # type: ignore[misc]
        text, _, original = text.strip().partition("\n")
        text = _clean(text)
        if not text or index in credits:
            continue
        if index in headings:
            text = _SIGNS.sub("", text) if source.lstrip().startswith("#") else text
            level, given = headings[index]
            repeated = previous is not None and previous in headings and lines[previous][0].strip() == source.strip()  # type: ignore[index]
            if repeated:
                previous = index
                continue
            if not given and len(text) > LONGEST_HEADING:
                # A border of the user's own at an ordinary paragraph.
                given = _shortened(text, LONGEST_HEADING)
            sections.append(Section(given or text, level))
            if given and given != text:
                sections[-1].paragraphs.append(text)
        else:
            paragraphs = sections[-1].paragraphs
            # The line of a picture was empty in the TXT.
            if scenes and paragraphs and index in apart and not isinstance(paragraphs[-1], Picture):
                paragraphs.append("")
            paragraphs.append(text)
            if original := _clean(original):
                paragraphs.append(Original(original))
        previous = index
    sections[-1].paragraphs += [Picture("", image) for images in drawn.values() for image in images]
    sections = [section for section in sections if section.title or section.paragraphs]
    return Novel(title or _clean(name) or "Книга", author, sections, moment)


def _tree(tag: str, namespace: str, prefixes: dict | None = None, **attributes: str) -> etree._Element:
    return etree.Element(f"{{{namespace}}}{tag}", attributes, nsmap={None: namespace, **(prefixes or {})})


def _add(parent: etree._Element, tag: str, text: str | None = None, **attributes: str) -> etree._Element:
    node = etree.SubElement(parent, tag if tag[0] == "{" else f"{{{etree.QName(parent).namespace}}}{tag}", attributes)
    node.text = text
    return node


def _bytes(root: etree._Element, doctype: str | None = None) -> bytes:
    return etree.tostring(root, xml_declaration=True, encoding="utf-8", doctype=doctype)


def _label(section: Section) -> str:
    return _shortened(section.title, LONGEST_LABEL)


_DASH_INSIDE = re.compile(r"(?<=\S) (?=— )")
_DASH_OPENING = re.compile(r"^((?:⟦[^⟦⟧]*⟧|[\uf8f2-\uf8f5])*—) ", re.MULTILINE)

# «10 лет», «№ 5», «А. С. Пушкин», «г. Пекин» and «и т. д.» are never parted by the end of a line in a printed book.
_TIED = re.compile(r"(?<=[0-9]) (?=[а-яё]{2}|[мгтчл]\b|[%°])|(?<=№) (?=[0-9])|(?<=\b[А-ЯЁ]\.) (?=[А-ЯЁ])|(?<=\bт\.) (?=[депнк]\.)|(?<=\bг\.) (?=[А-ЯЁ])|(?<=\bул\.) (?=[А-ЯЁ])")


def typeset(text: str) -> str:
    """A paragraph with no-break spaces where a line must not break: a line that starts with a dash reads as speech."""
    return _DASH_OPENING.sub("\\1\u00a0", _DASH_INSIDE.sub("\u00a0", _TIED.sub("\u00a0", text)))


def _page(book: Novel, title: str) -> tuple[etree._Element, etree._Element]:
    html = _tree("html", XHTML_NS, {"epub": OPS_NS}, lang="ru")
    html.set("{http://www.w3.org/XML/1998/namespace}lang", "ru")
    head = _add(html, "head")
    _add(head, "title", title or book.title)
    _add(head, "link", rel="stylesheet", type="text/css", href="style.css")
    return html, _add(html, "body")


def _pages(book: Novel) -> Iterable[tuple[str, Section, bytes]]:
    """The name, the section and the content of every page; only the first page of a section carries its heading."""
    number = 0
    pictures = book.pictures
    if book.cover is not None:
        html, body = _page(book, "Обложка")
        _add(_add(body, "p", **{"class": "cover"}), "img", src=book.cover.filename, alt="Обложка")
        yield "cover.xhtml", Section(), _bytes(html, "<!DOCTYPE html>")
    html, body = _page(book, book.title)
    _add(body, "h1", book.title)
    if book.author:
        _add(body, "p", book.author, style="text-align: center; text-indent: 0")
    yield "title.xhtml", Section(book.title), _bytes(html, "<!DOCTYPE html>")
    for section in book.sections:
        for start in range(0, max(1, len(section.paragraphs)), PARAGRAPHS_PER_FILE):
            number += 1
            html, body = _page(book, section.title)
            if start == 0 and section.title:
                _add(body, f"h{max(1, section.level)}", section.title)
            separated = False
            for text in section.paragraphs[start:start + PARAGRAPHS_PER_FILE]:
                if isinstance(text, Picture):
                    _add(_add(body, "p", **{"class": "picture"}), "img", src=pictures[text.image], alt=text)
                elif isinstance(text, Original):
                    _add(body, "p", text, lang="zh", **{"class": "original"})
                elif text:
                    dress(_add(body, "p", typeset(text), **({"class": "break"} if separated else {})), f"{{{XHTML_NS}}}em", f"{{{XHTML_NS}}}strong")
                separated = not text
            if len(body) == 0:
                continue
            if book.notes:
                link_page(html, book.notes, epub3=True)
            yield f"part{number:05}.xhtml", section if start == 0 else Section(), _bytes(html, "<!DOCTYPE html>")


def write_epub(book: Novel, output: Path) -> None:
    pages = list(_pages(book))
    title_page = next(place for place, (name, *_) in enumerate(pages) if name == "title.xhtml")
    entries = [(name, section) for name, section, _ in pages[title_page + 1:] if section.title] or [pages[title_page][:2]]
    nav, body = _page(book, "Содержание")
    contents = _add(body, "nav", id="toc")
    contents.set(f"{{{OPS_NS}}}type", "toc")
    _add(contents, "h1", "Содержание")
    ncx = _tree("ncx", NCX_NS, version="2005-1")
    head = _add(ncx, "head")
    _add(head, "meta", name="dtb:uid", content=f"urn:uuid:{book.identifier}")
    depth = _add(head, "meta", name="dtb:depth")
    for name, value in (("dtb:totalPageCount", "0"), ("dtb:maxPageNumber", "0")):
        _add(head, "meta", name=name, content=value)
    _add(_add(ncx, "docTitle"), "text", book.title)
    # The headings that the next one may lie in, from the outermost, under the two lists themselves.
    parents = [(0, _add(contents, "ol"), _add(ncx, "navMap"))]
    deepest = 1
    for order, (name, section) in enumerate(entries, 1):
        while len(parents) > 1 and parents[-1][0] >= section.level:
            parents.pop()
        deepest = max(deepest, len(parents))
        _, items, points = parents[-1]
        if etree.QName(items).localname == "li":
            lists = items.find("{*}ol")
            items = lists if lists is not None else _add(items, "ol")
        item = _add(items, "li")
        _add(item, "a", _label(section), href=name)
        point = _add(points, "navPoint", id=f"point{order}", playOrder=str(order))
        _add(_add(point, "navLabel"), "text", _label(section))
        _add(point, "content", src=name)
        parents.append((section.level, item, point))
    depth.set("content", str(deepest))

    package = _tree("package", EPUB_NS, version="3.0")
    package.set("unique-identifier", "book-id")
    metadata = etree.SubElement(package, f"{{{EPUB_NS}}}metadata", nsmap={"dc": DC_NS})
    _add(metadata, f"{{{DC_NS}}}identifier", f"urn:uuid:{book.identifier}", id="book-id")
    _add(metadata, f"{{{DC_NS}}}title", book.title)
    if book.author:
        _add(metadata, f"{{{DC_NS}}}creator", book.author)
    _add(metadata, f"{{{DC_NS}}}language", "ru")
    if book.about:
        _add(metadata, f"{{{DC_NS}}}description", book.about)
    _add(metadata, "meta", book.moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), property="dcterms:modified")
    if book.series[0]:
        _add(metadata, "meta", book.series[0], property="belongs-to-collection", id="series")
        _add(metadata, "meta", "series", refines="#series", property="collection-type")
        if book.series[1]:
            _add(metadata, "meta", book.series[1], refines="#series", property="group-position")
        # Calibre and many readers know the series by these names.
        _add(metadata, "meta", name="calibre:series", content=book.series[0])
        if book.series[1]:
            _add(metadata, "meta", name="calibre:series_index", content=book.series[1])
    if book.cover is not None:
        # EPUB 2 readers and library programs look for the cover here, the others by its property.
        _add(metadata, "meta", name="cover", content="cover-picture")
    manifest = _add(package, "manifest")
    if book.cover is not None:
        _add(manifest, "item", id="cover-picture", href=book.cover.filename, properties="cover-image", **{"media-type": book.cover.media_type})
    _add(manifest, "item", id="nav", href="nav.xhtml", properties="nav", **{"media-type": "application/xhtml+xml"})
    _add(manifest, "item", id="ncx", href="toc.ncx", **{"media-type": "application/x-dtbncx+xml"})
    _add(manifest, "item", id="style", href="style.css", **{"media-type": "text/css"})
    pictures = book.pictures
    for image, name in pictures.items():
        _add(manifest, "item", id=name.partition(".")[0], href=name, **{"media-type": image.media_type})
    spine = _add(package, "spine", toc="ncx")
    for name, _, _ in pages:
        identifier = name.partition(".")[0]
        _add(manifest, "item", id=identifier, href=name, **{"media-type": "application/xhtml+xml"})
        _add(spine, "itemref", idref=identifier)

    container = _tree("container", "urn:oasis:names:tc:opendocument:xmlns:container", version="1.0")
    _add(_add(container, "rootfiles"), "rootfile",
         **{"full-path": "OEBPS/content.opf", "media-type": "application/oebps-package+xml"})
    files = [("META-INF/container.xml", _bytes(container)), ("OEBPS/content.opf", _bytes(package)),
             ("OEBPS/nav.xhtml", _bytes(nav, "<!DOCTYPE html>")), ("OEBPS/toc.ncx", _bytes(ncx)),
             ("OEBPS/style.css", _STYLE.encode("utf-8")),
             *([(f"OEBPS/{book.cover.filename}", book.cover.data)] if book.cover is not None else []),
             *((f"OEBPS/{name}", image.data) for image, name in pictures.items()), *((f"OEBPS/{name}", content) for name, _, content in pages)]
    with zipfile.ZipFile(output, "w") as archive:
        # The first entry names the format and must not be compressed.
        archive.writestr(zipfile.ZipInfo("mimetype"), "application/epub+zip", zipfile.ZIP_STORED)
        for name, content in files:
            archive.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)


def _fb2(book: Novel) -> bytes:
    pictures = book.pictures
    root = _tree("FictionBook", FB2_NS, {"l": XLINK_NS} if book.cover is not None or book.notes or pictures else None)
    description = _add(root, "description")
    information = _add(description, "title-info")
    _add(information, "genre", "unrecognised")
    author = _add(information, "author")
    _add(author, "nickname", book.author or "Автор неизвестен")
    _add(information, "book-title", book.title)
    if book.about:
        about = _add(information, "annotation")
        for line in book.about.split("\n"):
            _add(about, "p", line)
    if book.cover is not None:
        _add(_add(information, "coverpage"), "image", **{f"{{{XLINK_NS}}}href": f"#{book.cover.filename}"})
    _add(information, "lang", "ru")
    _add(information, "src-lang", "zh")
    if book.series[0]:
        _add(information, "sequence", name=book.series[0], **({"number": book.series[1]} if book.series[1].isdecimal() else {}))
    document = _add(description, "document-info")
    _add(_add(document, "author"), "nickname", "AI Translator")
    _add(document, "program-used", "AI Translator")
    day = book.moment.astimezone(timezone.utc).strftime("%Y-%m-%d")
    _add(document, "date", day, value=day)
    _add(document, "id", book.identifier)
    _add(document, "version", "1.0")
    body = _add(root, "body")
    heading = _add(body, "title")
    _add(heading, "p", book.title)
    if book.author:
        _add(heading, "p", book.author)

    def section(parent: etree._Element, title: str, paragraphs: list[str]) -> etree._Element:
        node = _add(parent, "section")
        if title:
            _add(_add(node, "title"), "p", title)
        for text in paragraphs:
            if isinstance(text, Picture):
                _add(node, "image", **{f"{{{XLINK_NS}}}href": f"#{pictures[text.image]}", "alt": text})
                continue
            plain = isinstance(text, Original)
            line = _add(node, "p" if text else "empty-line", (text if plain else typeset(text)) or None)
            dress(line, f"{{{FB2_NS}}}emphasis", f"{{{FB2_NS}}}strong")
            if isinstance(text, Original):
                line.set("{http://www.w3.org/XML/1998/namespace}lang", "zh")
        return node

    # The sections that the next one may lie in, from the outermost.
    parents: list[tuple[int, etree._Element]] = [(0, body)]
    sections = book.sections or [Section()]
    for part, following in zip(sections, [*sections[1:], Section()]):
        while len(parents) > 1 and parents[-1][0] >= part.level:
            parents.pop()
        # A section holds either text or other sections, so the text of a volume goes to a section of its own.
        holds = 0 < part.level < following.level
        node = section(parents[-1][1], part.title, [] if holds else part.paragraphs)
        if holds:
            parents.append((part.level, node))
            if part.paragraphs:
                section(node, "", part.paragraphs)
        elif not part.paragraphs:
            _add(node, "empty-line")
    if book.notes:
        link_fb2(root, book.notes)
    for image, name in [*([(book.cover, book.cover.filename)] if book.cover is not None else []), *pictures.items()]:
        _add(root, "binary", base64.b64encode(image.data).decode("ascii"), id=name, **{"content-type": image.media_type})
    return _bytes(root)


def write_fb2(book: Novel, output: Path) -> None:
    output.write_bytes(_fb2(book))


def write_fb2_zip(book: Novel, output: Path, name: str) -> None:
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(zipfile.ZipInfo(name), _fb2(book), zipfile.ZIP_DEFLATED)


_PAGE_STYLE = """:root { color-scheme: light dark; }
body { max-width: 42rem; margin: 0 auto; padding: 1rem 1.2rem 4rem; font: 1.15rem/1.6 Georgia, "Times New Roman", serif; color: #222; background: #fdfcf9; }
h1, h2, h3 { text-align: center; line-height: 1.3; margin: 3em 0 1em; break-after: avoid; }
header { text-align: center; }
header h1 { margin: 1em 0 0.5em; }
header img { max-width: 100%; max-height: 80vh; }
p { margin: 0; text-indent: 1.5em; hyphens: auto; overflow-wrap: break-word; }
header p, .note p { text-indent: 0; }
.break { margin-top: 1.4em; }
.picture { text-align: center; text-indent: 0; margin: 1em 0; }
.picture img { max-width: 100%; max-height: 95vh; }
.original { opacity: 0.65; margin-bottom: 0.5em; }
.plain .original { display: none; }
.note { margin-top: 1em; font-size: 0.85em; }
#view { position: sticky; top: 0; float: right; font: 0.9rem sans-serif; opacity: 0.35; }
#view:hover, #view:focus-within { opacity: 1; }
#view button { font: inherit; padding: 0.2em 0.6em; }
sup { line-height: 0; }
nav { margin: 2em 0; }
nav ul { list-style: none; padding-left: 1.2em; }
a { color: inherit; }
@media (prefers-color-scheme: dark) { body { color: #ccc; background: #1b1b1b; } }
@media print { body { max-width: none; padding: 0; color: #000; background: none; } nav, #view { display: none; } section:has(> h1) { break-before: page; } }
"""

# The page opens where it was left. A browser that keeps nothing for files simply opens it at the start.
_PAGE_SCRIPT = """(function () {
  var view = document.getElementById("view"), size = 1.15, original = view.querySelector("input"), kept = "ai-translator:view";
  function show() {
    document.body.style.fontSize = size + "rem";
    if (original) document.body.classList.toggle("plain", !original.checked);
  }
  try {
    var wishes = JSON.parse(localStorage.getItem(kept)) || {};
    size = Math.min(2.5, Math.max(0.8, +wishes.size || size));
    if (original) original.checked = wishes.original !== false;
  } catch (error) {}
  view.addEventListener("click", function (event) {
    var step = +event.target.getAttribute("data-step");
    if (!step && event.target !== original) return;
    var line = [].find.call(document.querySelectorAll("section > :not(.original)"), function (item) { return item.getBoundingClientRect().bottom > 0; });
    size = Math.min(2.5, Math.max(0.8, Math.round((size + step * 0.1) * 100) / 100));
    show();
    // The reader stays at the same line.
    if (line && scrollY > 0) line.scrollIntoView();
    try {
      var wishes = JSON.parse(localStorage.getItem(kept)) || {};
      wishes.size = size;
      if (original) wishes.original = original.checked;
      localStorage.setItem(kept, JSON.stringify(wishes));
    } catch (error) {}
  });
  view.hidden = false;
  show();
})();
(function () {
  var key = "ai-translator:" + document.documentElement.id, lines = document.querySelectorAll("section > *"), timer;
  try {
    var saved = localStorage.getItem(key);
    if (saved && !location.hash && lines[saved]) lines[saved].scrollIntoView();
  } catch (error) { return; }
  addEventListener("scroll", function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var low = 0, high = lines.length;
      while (low < high) {
        var middle = (low + high) >> 1;
        if (lines[middle].getBoundingClientRect().bottom < 1) low = middle + 1; else high = middle;
      }
      try { if (scrollY > 0) localStorage.setItem(key, low); else localStorage.removeItem(key); } catch (error) {}
    }, 300);
  });
})();
"""


def _inside(image: Cover) -> str:
    return f"data:{image.media_type};base64,{base64.b64encode(image.data).decode('ascii')}"


def _html(book: Novel) -> bytes:
    def add(parent: etree._Element, tag: str, text: str | None = None, **attributes: str) -> etree._Element:
        node = etree.SubElement(parent, tag, attributes)
        node.text = text
        return node

    page = etree.Element("html", lang="ru", id=f"book-{book.identifier}")
    head = add(page, "head")
    add(head, "meta", charset="utf-8")
    add(head, "meta", name="viewport", content="width=device-width, initial-scale=1")
    add(head, "title", f"{book.title} — {book.author}" if book.author else book.title)
    add(head, "style", _PAGE_STYLE)
    body = add(page, "body")
    view = add(body, "form", id="view")
    view.set("hidden", "")
    for step, sign, name in (("-1", "A−", "Мельче"), ("1", "A+", "Крупнее")):
        add(view, "button", sign, type="button", title=name, **{"data-step": step})
    if any(isinstance(line, Original) for section in book.sections for line in section.paragraphs):
        add(add(view, "label"), "input", type="checkbox", checked="checked").tail = " оригинал"
    header = add(body, "header")
    if book.cover is not None:
        add(header, "img", src=_inside(book.cover), alt="Обложка")
    add(header, "h1", book.title)
    if book.author:
        add(header, "p", book.author)
    if any(section.title for section in book.sections):
        contents = add(add(body, "nav"), "details")
        add(contents, "summary", "Содержание")
        # The headings that the next one may lie in, from the outermost, under the list itself.
        parents = [(0, add(contents, "ul"))]
        for number, section in enumerate(book.sections, 1):
            if not section.title:
                continue
            while len(parents) > 1 and parents[-1][0] >= section.level:
                parents.pop()
            above = parents[-1][1]
            if above.tag == "li":
                lists = above.find("ul")
                above = lists if lists is not None else add(above, "ul")
            item = add(above, "li")
            add(item, "a", _label(section), href=f"#part{number}")
            parents.append((section.level, item))
    for number, section in enumerate(book.sections, 1):
        # The notes of a chapter go to its own end, as if it were a page.
        holder = etree.Element("html")
        part = add(holder, "body", id=f"part{number}")
        if section.title:
            add(part, f"h{min(3, max(1, section.level))}", section.title)
        separated = False
        for text in section.paragraphs:
            if isinstance(text, Picture):
                add(add(part, "p", **{"class": "picture"}), "img", src=_inside(text.image), alt=text, loading="lazy")
            elif isinstance(text, Original):
                add(part, "p", text, lang="zh", **{"class": "original"})
            elif text:
                dress(add(part, "p", typeset(text), **({"class": "break"} if separated else {})), "em", "strong")
            separated = not text
        if len(part) == 0:
            continue
        if book.notes:
            link_page(holder, book.notes, epub3=False)
            for note in part.findall("div"):
                note.set("class", "note")
        part.tag = "section"
        body.append(part)
    add(body, "script", _PAGE_SCRIPT)
    return b"<!DOCTYPE html>\n" + etree.tostring(page, method="html", encoding="utf-8") + b"\n"


def write_html(book: Novel, output: Path) -> None:
    """The whole book as one page that needs nothing beside it: for a browser and for printing."""
    output.write_bytes(_html(book))


_NOT_IN_A_NAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')
# Enough to tell the chapters apart, and short enough for any system with a long path before it.
_LONGEST_NAME = 80


def write_chapters(book: Novel, output: Path) -> None:
    """A TXT for every chapter in one archive, numbered in the order of the book: what the sites for translations take."""
    chapters: list[tuple[str, list[str]]] = []
    above: list[str] = []
    for section in book.sections:
        paragraphs = [line for line in section.paragraphs if not isinstance(line, Picture)]
        if not paragraphs:
            # The name of a volume goes to the first chapter of it.
            above += [section.title] if section.title else []
            continue
        lines = [*above, section.title] if section.title else above
        text = [*(line for title in lines for line in (title, ""))]
        for paragraph in paragraphs:
            plain, under = with_notes(paragraph, book.notes)
            text += [plain, *under]
        chapters.append((section.title or "Начало книги", text))
        above = []
    if above:
        chapters.append((above[-1], above))
    width = max(3, len(str(len(chapters))))
    moment = max(book.moment, datetime(1980, 1, 1, tzinfo=timezone.utc)).timetuple()[:6]
    with zipfile.ZipFile(output, "w") as archive:
        for number, (title, text) in enumerate(chapters, 1):
            name = " ".join(_NOT_IN_A_NAME.sub(" ", without_marks(title)).split())[:_LONGEST_NAME].rstrip(" .")
            archive.writestr(zipfile.ZipInfo(f"{number:0{width}} {name}.txt", moment), "\n".join(text) + "\n", zipfile.ZIP_DEFLATED)


def write_txt(book: Novel, output: Path) -> None:
    lines = [book.title, *([book.author] if book.author else [])]
    for section in book.sections:
        lines += ["", *([section.title, ""] if section.title else [])]
        for paragraph in section.paragraphs:
            if isinstance(paragraph, Picture):
                continue
            plain, under = with_notes(paragraph, book.notes)
            lines += [plain, *under]
    output.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))


def writer(target: Path, arrange: Callable[[str], Novel]) -> Callable[[Path], None]:
    """What writes the book for ``target``. The file itself is first prepared under a temporary name."""
    lowered = target.name.lower()
    suffix = next(ending for ending in (".fb2.zip", ".fb2", ".epub", ".html", ".docx", ".pdf", ".txt", ".zip") if lowered.endswith(ending))
    stem = target.name[:-len(suffix)]
    name = re.sub(r"(?<=.)\.(?:zh-)?ru$", "", stem, flags=re.IGNORECASE)
    if suffix == ".epub":
        return lambda output: write_epub(arrange(name), output)
    if suffix == ".fb2":
        return lambda output: write_fb2(arrange(name), output)
    if suffix == ".txt":
        return lambda output: write_txt(arrange(name), output)
    if suffix == ".html":
        return lambda output: write_html(arrange(name), output)
    if suffix == ".docx":
        from .word import write_docx
        return lambda output: write_docx(arrange(name), output)
    if suffix == ".pdf":
        from .printing import write_pdf
        return lambda output: write_pdf(arrange(name), output)
    if suffix == ".zip":
        return lambda output: write_chapters(arrange(name), output)
    return lambda output: write_fb2_zip(arrange(name), output, stem + ".fb2")
