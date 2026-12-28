"""The pictures of a DOCX, an ODT and a Kindle book, which their translation in another format gets back.

The text of such a book is translated as a TXT, where a picture has no place. So its place is told by the letters that stand before it.
"""

import base64
import contextlib
import re
import zipfile
import zlib
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from functools import lru_cache
from pathlib import Path
from struct import error as OutOfData
from urllib.parse import unquote

from lxml import etree

from .ebook import Cover, cover_of, picture_size
from .kindle import KINDLE, kindle_page, kindle_pictures
from .markdown import MARKDOWN, markdown_pictures
from .markup import HAN
from .old_word import NEW_WORD, OLD_WORD
from .pdf import pdf_pictures
from .rich_text import rtf_pictures
from .webpage import ODT, PAGES, kept_pictures, main_part, own_cover, story_parts

# The last letters of the paragraphs before a picture, the nearest last, and the picture.
Drawn = tuple[tuple[str, ...], Cover]
_LETTERS = re.compile(r"[^\W\d_]")
# So many letters tell a place in any book; a number that Word writes itself or a line of a site leave fewer. Two characters of Chinese make a word.
_TOLD, _TOLD_BY_HAN = (48, 24, 12), (6, 3)
# A line of the site just before the picture is not in the book, so the paragraphs above it tell the place.
_PARAGRAPHS, _LEFT_OUT = 8, 3
# A smaller picture marks a list or decorates a line.
_LEAST = 40
_MOST_DATA = 200 * 1024 * 1024
_MAX_PART = 256 * 1024 * 1024
_NOT_PRINTED = frozenset(("Fallback", "del", "moveFrom", "rt", "instrText", "delText", "annotation", "tracked-changes", "ruby-text"))
_BLOCKS = frozenset(("p", "h", "div", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "blockquote", "section", "table", "hr"))
# A page that loads its pictures as it is read keeps their addresses in attributes of its own.
_ADDRESSES = ("src", "data-src", "data-original", "data-lazy-src", "file", "zoomfile", "href")
_BROKEN = (OSError, KeyError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError, OutOfData, IndexError, ValueError, TypeError, AttributeError, OverflowError, RecursionError)


def letters_in(line: str) -> str:
    return "".join(_LETTERS.findall(line))


def _walk(root: etree._Element, letters: Callable[[etree._Element], bool], named: Callable[[etree._Element, str], str | None], read: Callable[[str], bytes | None]) -> list[Drawn]:
    found: list[Drawn] = []
    waiting: list[Cover] = []
    said: list[str] = []
    spent, opened = 0, True

    def say(text: str) -> None:
        nonlocal opened
        if letters_of := letters_in(text):
            said[len(said) - (not opened):] = [((said[-1] if said and not opened else "") + letters_of)[-_TOLD[0]:]]
            del said[:-_PARAGRAPHS]
            opened = False

    known: dict[str, Cover | None] = {}
    walk = etree.iterwalk(root, events=("start", "end"))
    for event, node in walk:
        if not isinstance(node.tag, str):
            continue
        kind = node.tag.rpartition("}")[2]
        if kind in _BLOCKS:
            # A picture inside a paragraph goes after it.
            found += [(tuple(said), picture) for picture in waiting]
            waiting, opened = [], True
        if event == "start":
            if kind in _NOT_PRINTED:
                walk.skip_subtree()
                continue
            if letters(node):
                say(node.text or "")
            if (name := named(node, kind)) is not None:
                if name not in known:
                    data = read(name) if spent < _MOST_DATA else None
                    spent += len(data or b"")
                    drawn = cover_of(data) if data is not None else None
                    known[name] = drawn if drawn is not None and min(picture_size(drawn)) >= _LEAST else None
                if (picture := known[name]) is not None:
                    waiting.append(picture)
        if event == "end" and kind not in _NOT_PRINTED and node.tail and node is not root and (parent := node.getparent()) is not None and letters(parent):
            say(node.tail)
    return found + [(tuple(said), picture) for picture in waiting]


def _attribute(node: etree._Element, *names: str) -> str | None:
    return next((str(value) for name, value in node.attrib.items() if str(name).rpartition("}")[2] in names), None)


def _packed(path: Path, main: str | None) -> list[Drawn]:
    with zipfile.ZipFile(path) as archive:
        links = None
        if main is None:
            main = main_part(archive)
            folder, _, name_of = main.rpartition("/")
            links = f"{folder}/_rels/{name_of}.rels"
        parts = {info.filename.lower(): info for info in archive.infolist() if info.file_size <= _MAX_PART}
        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)

        def read(name: str) -> bytes | None:
            return archive.read(parts[name]) if name in parts else None

        root = etree.fromstring(archive.read(parts[main]), parser)
        if links is None:
            return _walk(root, lambda node: True, lambda node, kind: (_attribute(node, "href") or "").lower().removeprefix("./") or None if kind == "image" else None, read)
        targets = {link.get("Id"): link.get("Target", "").lower() for link in etree.fromstring(archive.read(parts[links]), parser)}

        def named(node: etree._Element, kind: str) -> str | None:
            # A newer document has a blip and an older one an image of VML.
            target = targets.get(_attribute(node, *(("embed",) if kind == "blip" else ("id",)))) if kind in ("blip", "imagedata") else None
            return target and (target.removeprefix("/") if target.startswith("/") else f"{folder}/{target}")

        return _walk(root, lambda node: str(node.tag).endswith("}t"), named, read)


_KINDLE_NAME = re.compile(r"kindle:embed:([0-9A-V]+)", re.IGNORECASE)


def _kindle(path: Path) -> list[Drawn]:
    root = etree.fromstring(f"<html><body>{kindle_page(path)}</body></html>", etree.HTMLParser(huge_tree=True, remove_comments=True))

    def named(node: etree._Element, kind: str) -> str | None:
        if kind not in ("img", "image"):
            return None
        if (place := _attribute(node, "recindex")) is not None and place.isdecimal():
            return str(int(place))
        # The newer books count in the digits of 32.
        return str(int(told[1], 32)) if (told := _KINDLE_NAME.match(_attribute(node, "src", "href", "xlink:href") or "")) is not None else None

    pictures = kindle_pictures(path)
    return _walk(root, lambda node: True, named, lambda name: pictures(int(name)))


class _Beside:
    """The pictures that lie beside a page or are written in it. Those that stay on a site are not asked for."""

    def __init__(self, path: Path) -> None:
        self.folder, self.kept = path.resolve().parent, kept_pictures(path)

    def _file(self, address: str) -> Path | None:
        with contextlib.suppress(OSError, ValueError):
            file = (self.folder / unquote(re.split(r"[?#]", address)[0])).resolve()
            return file if file.is_relative_to(self.folder) and file.is_file() and file.stat().st_size <= _MAX_PART else None
        return None

    def __contains__(self, address: str) -> bool:
        return address in self.kept or address.startswith("data:image/") or not address.startswith("data:") and self._file(address) is not None

    def read(self, address: str) -> bytes | None:
        if address in self.kept:
            return self.kept[address]
        if address.startswith("data:"):
            head, _, data = address.partition(",")
            return base64.b64decode(data) if head.endswith(";base64") else None
        return file.read_bytes() if (file := self._file(address)) is not None else None


def _markdown(path: Path) -> list[Drawn]:
    beside, root = _Beside(path), etree.Element("body")
    for said, place in markdown_pictures(path):
        paragraph = etree.SubElement(root, "p")
        if place in beside:
            etree.SubElement(paragraph, "img", src=place)
        else:
            paragraph.text = "".join(_LETTERS.findall(said))
    return _walk(root, lambda node: True, lambda node, kind: _attribute(node, "src"), beside.read)


def _told(told: Iterable[tuple[str, bytes]]) -> list[Drawn]:
    """The pictures among the lines of a file that is read as lines."""
    root = etree.Element("body")
    pictures: list[bytes] = []
    paragraph = etree.SubElement(root, "p")
    for said, picture in told:
        if picture:
            etree.SubElement(paragraph, "img", src=str(len(pictures)))
            pictures.append(picture)
        elif said:
            etree.SubElement(paragraph, "span").text = "".join(_LETTERS.findall(said))
        else:
            paragraph = etree.SubElement(root, "p")
    return _walk(root, lambda node: True, lambda node, kind: _attribute(node, "src"), lambda number: pictures[int(number)])


def _page(path: Path) -> list[Drawn]:
    beside = _Beside(path)

    def named(node: etree._Element, kind: str) -> str | None:
        return next((address for name in _ADDRESSES if (address := _attribute(node, name)) and address in beside), None) if kind in ("img", "image") else None

    return [drawn for part in story_parts(path) for drawn in _walk(part, lambda node: True, named, beside.read)]


@lru_cache(maxsize=1)
def _drawn(path: Path, _changed: int, _size: int) -> tuple[Drawn, ...]:
    """The pictures of the book; the cover and the rest are asked for one after another, and a PDF takes a while to read."""
    suffix = path.suffix.lower()
    if suffix in OLD_WORD | NEW_WORD:
        with path.open("rb") as stream:
            start = stream.read(512).lstrip()
        suffix = ".rtf" if start.startswith(b"{\\rtf") else ".docx" if start.startswith(b"PK") else suffix
    if suffix in KINDLE:
        return tuple(_kindle(path))
    if suffix == ".docx" or suffix in ODT:
        return tuple(_packed(path, "content.xml" if suffix in ODT else None))
    if suffix in PAGES:
        return tuple(_page(path))
    if suffix in MARKDOWN:
        return tuple(_markdown(path))
    return tuple(_told(rtf_pictures(path) if suffix == ".rtf" else pdf_pictures(path) if suffix == ".pdf" else ()))


def own_pictures(path: Path, cover: Cover | None = None) -> list[Drawn]:
    """The pictures of the book in their order, without its cover."""
    try:
        state = path.stat()
        found = _drawn(path, state.st_mtime_ns, state.st_size)
    except _BROKEN:
        # The text was read, and a book without its pictures is still a book.
        return []
    return [(said, picture) for said, picture in found if said or picture != cover]


def book_cover(path: Path) -> Cover | None:
    """The cover of the book: what a Kindle book calls so, or the picture before all the text of a document. One in a format of its own, such as GIF, stays behind."""
    if path.suffix.lower() in {*ODT, ".rtf", ".pdf"} | MARKDOWN:
        return next((picture for said, picture in own_pictures(path) if not said), None)
    return cover_of(data) if (data := own_cover(path)) is not None else None


def placed(drawn: Sequence[Drawn], lines: Iterable[tuple[int, str]]) -> dict[int, list[Cover]]:
    """After which of the numbered lines every picture stands; -1 is before all of them."""
    said, numbers = "", []
    ends: dict[str, list[int]] = defaultdict(list)
    for number, line in lines if drawn else ():
        if not (own := letters_in(line)):
            continue
        said = (said + own)[-_TOLD[0]:]
        numbers.append(number)
        for length in (*_TOLD, *_TOLD_BY_HAN):
            ends[said[-length:]].append(number)
    found: dict[int, list[Cover]] = defaultdict(list)
    last = -1
    for told, picture in drawn:
        ways = [("".join(told[:len(told) - left])[-length:], length) for lengths in (_TOLD, _TOLD_BY_HAN) for left in range(min(_LEFT_OUT, len(told))) for length in lengths]
        for ending, length in ways:
            if length < _TOLD[-1] and not HAN.search(ending):
                continue
            places = ends.get(ending, [])
            if (place := bisect_left(places, last)) < len(places):
                last = places[place]
                break
        found[last].append(picture)
    return found
