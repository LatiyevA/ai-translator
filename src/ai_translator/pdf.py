"""The text of a PDF that has one: its lines are put together into paragraphs, its page numbers and running heads are left out."""

import base64
import contextlib
import re
import struct
import zlib
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from typing import Any, NamedTuple

from .markup import HAN, shifted
from .together import told
from .txt_structure import txt_auto_title

_MAX_FILE = 512 * 1024 * 1024
# What one stream and the whole book may take unpacked.
_MAX_STREAM, _MAX_TEXT = 64 * 1024 * 1024, 1024 * 1024 * 1024
_MAX_PAGES, _MAX_FORMS = 20_000, 100_000
_MAX_POINTS, _MOST_PICTURES = 60_000_000, 200 * 1024 * 1024
_TOKEN = re.compile(
    rb"[\x00\t\n\x0c\r ]*+(?:%[^\r\n]*+[\x00\t\n\x0c\r ]*+)*+(?:(<<|>>|[\[\]{}])|/([^\x00\t\n\x0c\r ()<>\[\]{}/%]*)|\(|<([0-9A-Fa-f\x00\t\n\x0c\r ]*)>"
    rb"|([+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?![^\x00\t\n\x0c\r ()<>\[\]{}/%]))|([^\x00\t\n\x0c\r ()<>\[\]{}/%]+)|(.))", re.DOTALL)
_OBJECT = re.compile(rb"(?<![0-9])([0-9]{1,10})[\x00\t\n\x0c\r ]+([0-9]{1,5})[\x00\t\n\x0c\r ]+obj(?![a-z])")
_REFERENCE = re.compile(rb"[\x00\t\n\x0c\r ]+([0-9]{1,5})[\x00\t\n\x0c\r ]+R(?![A-Za-z0-9])")
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}
_LITERAL = re.compile(rb"\\([0-7]{1,3}|\r\n|.)|[()]", re.DOTALL)
_DEPTH = 60
# The encodings of Chinese that name themselves and need no table.
_CHINESE = ((re.compile(r"UTF16|UCS2"), "utf-16-be"), (re.compile(r"^(?:GB|GBK)"), "gb18030"), (re.compile(r"^(?:B5|ETen|HK)"), "cp950"))
_PAGE_NUMBER = re.compile(r"[\W_]*(?:第\s*)?[0-9]{1,5}(?:\s*[页頁/]\s*(?:共\s*)?(?:[0-9]{1,5})?\s*[页頁]?)?[\W_]*")
_WIDE = re.compile(r"[\u2e80-\uffef“”‘’…—]")
# Spaces between nearly all the characters of a line only set them apart on the paper.
_APART = re.compile(r"(?<=[\u2e80-\uffef]) +(?=[\u2e80-\uffef])")
_NOTE_MARK = re.compile(r"\s*[\[【〔(（]?[0-9*†①-⑳]{1,3}[\]】〕)）]?\s*")
# «Глава 5. Снег ........ 48» and 第五章 雪…………48.
_LEADER = re.compile(r"(?:[.·•…⋯_]\s*){4,}\s*[0-9]{1,5}\s*$|(?:…\s*){2,}[0-9]{1,5}\s*$")
_CHAPTER = re.compile("第.{1,9}[章回节節卷集部]")
_CONTENTS = re.compile(r"\W*(?:目\s*[录錄次]|содержание|оглавление|contents)\W*", re.IGNORECASE)
_BROKEN = (IndexError, KeyError, TypeError, AttributeError, OverflowError, RecursionError, zlib.error)


class Name(str):
    """/Type and not the string (Type)."""


class Word(str):
    """An operator of the page, or true, false and null."""


@dataclass(frozen=True)
class Reference:
    number: int


@dataclass
class Stream:
    entries: dict[str, Any]
    data: bytes


class _Piece(NamedTuple):
    """Where a text begins, how high the type is, what it says and where it ends."""

    x: float
    y: float
    size: float
    text: str
    end: float
    # Whether it only goes on from the piece before, and whether a wide gap parts it from the one that was drawn with it.
    goes_on: bool = False
    apart: bool = False
    # How low it ends, and whether its type runs down the page.
    low: float = 0.0
    down: bool = False


class Drawn(NamedTuple):
    """A picture of a page: where its middle is, how much of the paper it takes, and its object."""

    x: float
    y: float
    area: float
    stream: Stream


@dataclass
class _Line:
    x: float
    y: float
    size: float
    text: str
    pieces: list[_Piece] = field(default_factory=list)
    # The small number that the line begins with, as a footnote does, and those of the notes to it.
    note: str = ""
    noted: list[str] = field(default_factory=list)

    @property
    def width(self) -> float:
        """In characters: a Chinese one is as wide as the type is high."""
        return sum(1.0 if ord(character) > 0x2E7F or character in "“”‘’…—" else 0.5 for character in self.text)


def _literal(data: bytes, start: int) -> tuple[bytes, int]:
    """The string after its first bracket and the place after it. Brackets inside stand in pairs."""
    out = bytearray()
    depth, place = 1, start
    for match in _LITERAL.finditer(data, start):
        out += data[place:match.start()]
        place = match.end()
        if (code := match[1]) is not None:
            if code[:1].isdigit():
                out.append(int(code, 8) & 0xFF)
            elif code not in (b"\n", b"\r", b"\r\n"):
                out += _ESCAPES.get(code, code)
            continue
        depth += 1 if match[0] == b"(" else -1
        if not depth:
            return bytes(out), place
        out += match[0]
    return bytes(out), len(data)


def _values(data: bytes, place: int = 0, *, page: bool = False) -> Iterator[tuple[Any, int]]:
    """Every value or operator from this place on, with the place after it."""
    opened: list[tuple[bytes, list[Any]]] = []
    size = len(data)
    while place < size and (match := _TOKEN.match(data, place)) is not None:
        start, place = place, match.end()
        value: Any
        if (sign := match[1]) is not None:
            if sign in (b"<<", b"["):
                if len(opened) >= _DEPTH:
                    raise ValueError("depth")
                opened.append((sign, []))
                continue
            if sign not in (b">>", b"]") or not opened:
                continue
            kind, items = opened.pop()
            value = items if kind == b"[" else {str(key): item for key, item in zip(items[::2], items[1::2]) if isinstance(key, Name)}
        elif match[2] is not None:
            value = Name(re.sub(rb"#([0-9A-Fa-f]{2})", lambda found: bytes((int(found[1], 16),)), match[2]).decode("latin-1"))
        elif match[3] is not None:
            digits = re.sub(rb"[^0-9A-Fa-f]", b"", match[3])
            value = bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode("ascii"))
        elif match[4] is not None:
            if not page and match[4].isdigit() and (found := _REFERENCE.match(data, place)) is not None:
                value, place = Reference(int(match[4])), found.end()
            else:
                value = float(match[4]) if b"." in match[4] else int(match[4][:20])
        elif match[5] is not None:
            value = Word(match[5].decode("latin-1"))
        elif match[6] is not None:
            continue
        elif data[place - 1:place] == b"(":
            value, place = _literal(data, place)
        else:
            break
        if opened:
            opened[-1][1].append(value)
        else:
            yield value, place
        if place <= start:
            break


@dataclass
class _Font:
    names: dict[bytes, str] = field(default_factory=dict)
    # How many bytes a character takes, and the encoding when there is no table.
    lengths: tuple[int, ...] = (1,)
    encoding: str | None = "cp1252"
    # How far each code moves the pen, in thousandths of the type, and what those out of the list do; None when the file does not say.
    widths: dict[int, float] | None = None
    usual: float = 0.0
    # Chinese printed from top to bottom.
    down: bool = False

    def advance(self, data: bytes) -> tuple[float, int]:
        """The way that a string takes, and how many characters it has."""
        step = self.lengths[-1]
        codes = [int.from_bytes(data[place:place + step], "big") for place in range(0, len(data), step)]
        return sum((self.widths or {}).get(code, self.usual) for code in codes), len(codes)

    def text(self, data: bytes) -> str:
        if not self.names:
            return data.decode(self.encoding, "replace") if self.encoding else ""
        out = []
        place = 0
        while place < len(data):
            for length in self.lengths:
                if (found := self.names.get(data[place:place + length])) is not None:
                    out.append(found)
                    break
            else:
                length = self.lengths[-1]
                if self.encoding:
                    out.append(data[place:place + length].decode(self.encoding, "replace"))
            place += length
        return "".join(out)


class _Document:
    def __init__(self, data: bytes) -> None:
        self.objects: dict[int, Any] = {}
        self.tails: list[dict[str, Any]] = []
        self.unpacked = self.forms = self.unread = 0
        self._fonts: dict[int, _Font] = {}
        # The pictures of the page that is being read.
        self.drawn: list[Drawn] = []
        place = 0
        while (match := _OBJECT.search(data, place)) is not None:
            place = self._read(data, int(match[1]), match.end())
        for found in re.finditer(rb"trailer(?=[\x00\t\n\x0c\r ]*<<)", data):
            value = next(_values(data, found.end()), (None, 0))[0]
            if isinstance(value, dict):
                self.tails.append(value)
        for value in list(self.objects.values()):
            if isinstance(value, Stream):
                if value.entries.get("Type") == "ObjStm":
                    self._read_packed(value)
                elif value.entries.get("Type") == "XRef":
                    self.tails.append(value.entries)

    def _read(self, data: bytes, number: int, start: int) -> int:
        value, place = next(_values(data, start), (None, start))
        opened = re.compile(rb"[\x00\t\n\x0c\r ]*stream(?:\r\n|\n|\r)").match(data, place)
        if isinstance(value, dict) and opened is not None:
            begin, length = opened.end(), value.get("Length")
            if isinstance(length, int) and re.compile(rb"[\x00\t\n\x0c\r ]*endstream").match(data, begin + length):
                end = begin + length
            else:
                end = data.find(b"endstream", begin)
                end = len(data) if end < 0 else end
            value, place = Stream(value, data[begin:end]), end
        self.objects[number] = value
        return max(place, start)

    def _read_packed(self, stream: Stream) -> None:
        """Objects without streams, packed together by newer programs; a later change of the file does not pack them again."""
        data = self.data(stream)
        first = self.value(stream.entries.get("First"))
        numbers = [value for value, _ in _values(data[:first], page=True)]
        for number, offset in zip(numbers[::2], numbers[1::2]):
            if isinstance(number, int) and isinstance(offset, int) and number not in self.objects:
                self.objects[number] = next(_values(data, first + offset), (None, 0))[0]

    def value(self, value: Any) -> Any:
        for _ in range(_DEPTH):
            if not isinstance(value, Reference):
                return value
            value = self.objects.get(value.number)
        return None

    def entries(self, value: Any) -> dict[str, Any]:
        value = self.value(value)
        return value.entries if isinstance(value, Stream) else value if isinstance(value, dict) else {}

    def data(self, stream: Stream) -> bytes:
        filters, settings = (self.value(stream.entries.get(key)) for key in ("Filter", "DecodeParms"))
        filters = filters if isinstance(filters, list) else [filters] if filters else []
        settings = settings if isinstance(settings, list) else [settings] * len(filters)
        data = stream.data
        for name, setting in zip(map(self.value, filters), [*map(self.entries, settings), *({} for _ in filters)]):
            if name in ("FlateDecode", "Fl"):
                unpacker = zlib.decompressobj()
                try:
                    data = unpacker.decompress(data, _MAX_STREAM)
                except zlib.error:
                    # What can be read of a damaged page is better than nothing.
                    unpacker, parts = zlib.decompressobj(), []
                    for start in range(0, len(data), 64):
                        try:
                            parts.append(unpacker.decompress(data[start:start + 64]))
                        except zlib.error:
                            break
                    data = b"".join(parts)
                if (setting.get("Predictor") or 1) >= 10:
                    data = self._unfiltered(data, setting.get("Columns") or 1)
            elif name in ("ASCII85Decode", "A85"):
                try:
                    data = base64.a85decode(data.strip().removeprefix(b"<~").removesuffix(b"~>"), ignorechars=b" \t\n\r\v\x00\x0c")
                except ValueError:
                    return b""
            elif name in ("ASCIIHexDecode", "AHx"):
                digits = re.sub(rb"[^0-9A-Fa-f]", b"", data.split(b">")[0])
                data = bytes.fromhex(digits[:len(digits) // 2 * 2].decode("ascii"))
            else:
                # A picture, or a way of packing that programs gave up long ago.
                return b""
        self.unpacked += len(data)
        if self.unpacked > _MAX_TEXT:
            raise ValueError("size")
        return data

    @staticmethod
    def _unfiltered(data: bytes, columns: int) -> bytes:
        """The rows of a table, packed as the lines of a PNG with one byte to a point."""
        out = bytearray()
        above = bytearray(columns)
        for start in range(0, len(data), columns + 1):
            kind, row = data[start], bytearray(data[start + 1:start + 1 + columns])
            for place in range(len(row)):
                left, up, corner = row[place - 1] if place else 0, above[place], above[place - 1] if place else 0
                if kind == 4:
                    guess = left + up - corner
                    near = min((abs(guess - left), 0, left), (abs(guess - up), 1, up), (abs(guess - corner), 2, corner))[2]
                else:
                    near = (0, left, up, (left + up) // 2)[kind] if kind < 4 else 0
                row[place] = row[place] + near & 0xFF
            out += row
            above = row + bytearray(columns - len(row))
        return bytes(out)

    def pages(self) -> Iterator[tuple[dict[str, Any], dict[str, Any], list[float]]]:
        """Every page with the resources and the borders that it may take from the group above it."""
        # The newest list of the file comes last; without any the object itself says what it is.
        roots = [self.entries(tail.get("Root")) for tail in reversed(self.tails)]
        roots += [value for value in reversed(self.objects.values()) if isinstance(value, dict) and value.get("Type") == "Catalog"]
        root: dict[str, Any] = next((found for found in roots if found.get("Pages")), {})
        ahead: list[tuple[Any, dict[str, Any], list[float]]] = [(root.get("Pages"), {}, [])]
        if not self.value(self.entries(root.get("Pages")).get("Kids")):
            # The list of the pages is lost, and the pages themselves may be whole.
            ahead = [(value, {}, []) for value in reversed(self.objects.values()) if isinstance(value, dict) and value.get("Type") == "Page"]
        seen: set[int] = set()
        amount = 0
        while ahead:
            node, resources, borders = ahead.pop()
            if isinstance(node, Reference):
                if node.number in seen:
                    continue
                seen.add(node.number)
            entries = self.entries(node)
            resources = self.entries(entries.get("Resources")) or resources
            for key in ("MediaBox", "CropBox"):
                numbers = [self.value(item) for item in box] if isinstance(box := self.value(entries.get(key)), list) else []
                if len(numbers) == 4 and all(isinstance(item, (int, float)) for item in numbers) and numbers[0] != numbers[2] and numbers[1] != numbers[3]:
                    borders = [*map(min, numbers[:2], numbers[2:]), *map(max, numbers[:2], numbers[2:])]
            kids = self.value(entries.get("Kids"))
            if isinstance(kids, list):
                ahead += [(kid, resources, borders) for kid in reversed(kids)]
            elif entries.get("Contents") is not None:
                amount += 1
                if amount > _MAX_PAGES:
                    raise ValueError("pages")
                yield entries, resources, borders

    def font(self, reference: Any) -> _Font:
        key = reference.number if isinstance(reference, Reference) else -1
        if key not in self._fonts or key < 0:
            self._fonts[key] = self._font(self.entries(reference))
        return self._fonts[key]

    def _font(self, entries: dict[str, Any]) -> _Font:
        if not entries:
            return _Font(encoding=None)
        table, encoding = self.value(entries.get("ToUnicode")), self.value(entries.get("Encoding"))
        wide = entries.get("Subtype") == "Type0"
        own = next((codec for pattern, codec in _CHINESE if wide and isinstance(encoding, Name) and pattern.search(encoding)), None if wide else "cp1252")
        names = _table(self.data(table)) if isinstance(table, Stream) else {}
        lengths = tuple(sorted({len(code) for code in names})) if names else (1,)
        widths, usual = self._widths(entries, wide and entries.get("Encoding") in ("Identity-H", None)) if not own or not wide else (None, 0.0)
        down = wide and isinstance(encoding, Name) and encoding.endswith("V")
        return _Font(names, (*lengths[:-1], max(lengths[-1], 2)) if wide else lengths, own, widths, usual, down)

    def _widths(self, entries: dict[str, Any], numbered: bool) -> tuple[dict[int, float] | None, float]:
        def numbers(value: Any) -> list[float]:
            return [float(item) if isinstance(item := self.value(part), (int, float)) else 0.0 for part in value] if isinstance(value, list) else []

        if entries.get("Subtype") != "Type0":
            first, listed = self.value(entries.get("FirstChar")), numbers(self.value(entries.get("Widths")))
            return ({first + place: width for place, width in enumerate(listed)}, 0.0) if listed and isinstance(first, int) else (None, 0.0)
        inner = self.value(entries.get("DescendantFonts"))
        font = self.entries(inner[0]) if numbered and isinstance(inner, list) and inner else {}
        if not font:
            return None, 0.0
        usual, found = self.value(font.get("DW")), dict[int, float]()
        rows = [self.value(item) for item in listed] if isinstance(listed := self.value(font.get("W")), list) else []
        place = 0
        while place + 1 < len(rows) and len(found) < 0x20000:
            start, second = rows[place], rows[place + 1]
            if isinstance(second, list):
                found.update({int(start) + step: width for step, width in enumerate(numbers(second))})
                place += 2
            elif place + 2 < len(rows):
                found.update(dict.fromkeys(range(int(start), min(int(second), int(start) + 0xFFFF) + 1), float(rows[place + 2])))
                place += 3
            else:
                break
        return found, float(usual) if isinstance(usual, (int, float)) else 1000.0

    def shown(self, stream: bytes, resources: dict[str, Any], outer: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0), depth: int = 0) -> Iterator[_Piece]:
        """Every piece of text of a page in the order it is drawn."""
        fonts, forms = (self.entries(resources.get(key)) for key in ("Font", "XObject"))
        whole, line, place = outer, _PLAIN, _PLAIN
        kept: list[tuple[tuple[float, ...], _Font, float, float, float, float, float]] = []
        font, size, leading, apart, words, scale = _Font(), 1.0, 0.0, 0.0, 0.0, 1.0
        # Whether the text goes on from where the one before ended.
        going = False
        given: list[Any] = []
        for value, _ in _values(stream, page=True):
            if not isinstance(value, Word):
                given.append(value)
                if len(given) > 64:
                    del given[:32]
                continue
            numbers = [float(item) for item in given if isinstance(item, (int, float))]
            if value == "q":
                kept.append((whole, font, size, leading, apart, words, scale))
            elif value == "Q" and kept:
                whole, font, size, leading, apart, words, scale = kept.pop()
            elif value == "cm" and len(numbers) >= 6:
                whole = _times(numbers[-6:], whole)
            elif value == "Tc" and numbers:
                apart = numbers[-1]
            elif value == "Tw" and numbers:
                words = numbers[-1]
            elif value == "Tz" and numbers:
                scale = numbers[-1] / 100
            elif value == "BT":
                line = place = _PLAIN
                going = False
            elif value == "Tf" and numbers and given and isinstance(given[0], Name):
                font, size = self.font(fonts.get(given[0])), numbers[-1]
            elif value == "TL" and numbers:
                leading = numbers[-1]
            elif value in ("Td", "TD") and len(numbers) >= 2:
                if value == "TD":
                    leading = -numbers[-1]
                line = place = _times((1.0, 0.0, 0.0, 1.0, *numbers[-2:]), line)
                going = False
            elif value == "Tm" and len(numbers) >= 6:
                line = place = tuple(numbers[-6:])
                going = False
            elif value == "T*":
                line = place = _times((1.0, 0.0, 0.0, 1.0, 0.0, -leading), line)
                going = False
            elif value in ("Tj", "TJ", "'", '"') and given:
                if value in ("'", '"'):
                    line = place = _times((1.0, 0.0, 0.0, 1.0, 0.0, -leading), line)
                    going = False
                parts = given[-1] if isinstance(given[-1], list) else [given[-1]]
                text, start, way = "", 0.0, 0.0
                for part in [*parts, None]:
                    if isinstance(part, bytes):
                        text += font.text(part)
                        width, amount = font.advance(part)
                        if font.down:
                            way += amount * (size - apart)
                            continue
                        way += (width / 1000 * size + amount * apart + (part.count(b" ") * words if font.lengths[-1] == 1 else 0.0)) * scale
                    elif part is None or isinstance(part, (int, float)):
                        # A gap may have been left for a piece in another type.
                        wide = part is not None and part < -150 and font.widths is not None and not font.down
                        if text and (part is None or wide):
                            at, end = (_times(_times((1.0, 0.0, 0.0, 1.0, *((0.0, -where) if font.down else (where, 0.0))), place), whole) for where in (start, way))
                            yield _Piece(at[4], at[5], abs(size) * (abs(at[2]) + abs(at[3])), text, end[4], going and start == 0, start > 0, end[5], font.down)
                            text = ""
                        if part is not None:
                            way -= part / 1000 * size * (-1 if font.down else scale)
                            # Otherwise a gap as wide as a third of the type stands for a space.
                            text += " " if part < -330 and not wide and not font.down else ""
                            start = way if wide else start
                self.unread += not any(font.text(part) for part in parts if isinstance(part, bytes)) and any(isinstance(part, bytes) and part for part in parts)
                place = _times((1.0, 0.0, 0.0, 1.0, *((0.0, -way) if font.down else (way, 0.0))), place)
                going = True
            elif value == "Do" and given and isinstance(given[-1], Name) and depth < 5 and self.forms < _MAX_FORMS:
                self.forms += 1
                form = self.value(forms.get(given[-1]))
                if isinstance(form, Stream) and form.entries.get("Subtype") == "Form":
                    matrix = self.value(form.entries.get("Matrix"))
                    inner = _times([float(self.value(item)) for item in matrix], whole) if isinstance(matrix, list) and len(matrix) == 6 else whole
                    yield from self.shown(self.data(form), self.entries(form.entries.get("Resources")) or resources, inner, depth + 1)
                elif isinstance(form, Stream) and form.entries.get("Subtype") == "Image":
                    corner, middle = _times((1.0, 0.0, 0.0, 1.0, 0.0, 0.0), whole), _times((1.0, 0.0, 0.0, 1.0, 0.5, 0.5), whole)
                    self.drawn.append(Drawn(middle[4], middle[5], abs(corner[0] * corner[3] - corner[1] * corner[2]), form))
            given.clear()


_PLAIN: tuple[float, ...] = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _times(first: Any, second: Any) -> tuple[float, ...]:
    a, b, c, d, e, f = first
    g, h, i, j, k, m = second
    return a * g + b * i, a * h + b * j, c * g + d * i, c * h + d * j, e * g + f * i + k, e * h + f * j + m


def _table(data: bytes) -> dict[bytes, str]:
    """What the codes of a font stand for, as its ToUnicode says."""
    found: dict[bytes, str] = {}
    given: list[Any] = []

    def letters(code: bytes) -> str:
        return code.decode("utf-16-be", "replace")

    for value, _ in _values(data, page=True):
        if not isinstance(value, Word):
            given.append(value)
            continue
        if value == "endbfchar":
            found.update((code, letters(text)) for code, text in zip(given[::2], given[1::2]) if isinstance(code, bytes) and isinstance(text, bytes))
        elif value == "endbfrange":
            for low, high, target in zip(given[::3], given[1::3], given[2::3]):
                if not isinstance(low, bytes) or not isinstance(high, bytes):
                    continue
                first, amount = int.from_bytes(low, "big"), min(int.from_bytes(high, "big") - int.from_bytes(low, "big") + 1, 0x10000)
                for step in range(amount):
                    code = (first + step).to_bytes(len(low), "big")
                    if isinstance(target, list):
                        if step < len(target) and isinstance(target[step], bytes):
                            found[code] = letters(target[step])
                    elif isinstance(target, bytes) and target:
                        last = int.from_bytes(target[-2:], "big") + step
                        found[code] = letters(target[:-2] + (last & 0xFFFF).to_bytes(2, "big"))
        given.clear()
    found.pop(b"", None)
    return found


# The marks that stand in a column have forms of their own.
_UPRIGHT = str.maketrans("︐︑︒︓︔︕︖︗︘︙︰︱︲︳︵︶︷︸︹︺︻︼︽︾︿﹀﹁﹂﹃﹄﹇﹈", "，、。：；！？〖〗…：—–_（）｛｝〔〕【】《》〈〉「」『』［］")


def _in_columns(pieces: list[_Piece], earlier: bool) -> bool:
    """Whether a page is printed from top to bottom, in columns from the right to the left; one with a few words is like the page before it."""
    below = beside = 0
    for before, after in zip(pieces, pieces[1:]):
        if len(after.text) <= 2 and abs(before.x - after.x) < after.size * 0.3 and 0 < before.y - after.y < after.size * 4:
            below += 1
        elif abs(before.y - after.y) < after.size * 0.3:
            beside += 1
    down = sum(len(piece.text) for piece in pieces if piece.down)
    return down * 2 > sum(len(piece.text) for piece in pieces) or below > beside * 2 and (below >= 5 or earlier)


def _turned(pieces: list[_Piece]) -> list[_Piece]:
    """The pieces of a page in columns, as if its lines went from the left to the right."""
    return [_Piece(-piece.y, piece.x, piece.size, piece.text.translate(_UPRIGHT), max(-piece.low, -piece.y + piece.size * 0.5), piece.goes_on) for piece in pieces]


def _reach(line: _Line, piece: _Piece) -> float:
    """How far from the line a piece may stand and belong to it; the number of a note is raised higher than anything."""
    small, large = sorted((piece.size, line.size))
    mark = piece.text if piece.size < line.size else line.pieces[-1].text
    return large * (0.55 if small < large * 0.75 and _NOTE_MARK.fullmatch(mark) else 0.4)


def _page_lines(pieces: Iterable[_Piece], columns: bool = False) -> list[_Line]:
    """The pieces that stand at one height make a line."""
    lines: list[_Line] = []
    for piece in pieces:
        line = lines[-1] if lines else None
        if line is not None and piece.goes_on and line.pieces:
            earlier = line.pieces[-1]
            line.pieces[-1] = earlier._replace(text=earlier.text + piece.text, end=piece.end)
            continue
        if line is not None and abs(line.y - piece.y) < _reach(line, piece) and not (columns and piece.x - line.pieces[-1].end > piece.size * 4) and (piece.x >= line.x or abs(line.y - piece.y) < piece.size * 0.1):
            if any(other.text == piece.text and abs(other.x - piece.x) < piece.size * 0.1 and abs(other.y - piece.y) < piece.size * 0.1 for other in line.pieces):
                # A bold letter may be drawn twice, a hair apart.
                continue
            line.pieces.append(piece)
            line.x, line.size = min(line.x, piece.x), max(line.size, piece.size)
        else:
            lines.append(_Line(piece.x, piece.y, piece.size, "", [piece]))
    for line in lines:
        # What is in another type may be drawn before or after the rest of the line.
        line.pieces.sort(key=lambda piece: piece.x)
        end: float | None = None
        above = 0.0
        for piece in line.pieces:
            if line.text and piece.size < line.size * 0.75 and _NOTE_MARK.fullmatch(piece.text) and not re.search(r"[A-Za-z0-9]\Z", line.text):
                # The number of a footnote, small and raised; the 2 of x² stays.
                line.noted.append(piece.text.strip())
                end = piece.end
                continue
            gap = end is not None and piece.x - end > piece.size * (0.3 if piece.apart else 2.0) and not line.text.endswith(" ")
            if columns and _CHAPTER.fullmatch(line.text) and piece.x - above > piece.size * 1.7:
                # In a column only the heading has a blank worth keeping.
                gap = True
            above = piece.x
            small = piece.size < line.size * 0.75 and not gap
            line.text += (" " if gap else "") + (shifted(line.text[-6:], piece.text, lowered=piece.y < line.y) if small else piece.text)
            end = piece.end if piece.end > piece.x else None
        if len(line.pieces) > 1 and line.pieces[0].size < line.size * 0.75 and _NOTE_MARK.fullmatch(line.pieces[0].text):
            line.note = line.pieces[0].text.strip()
    for line in lines:
        opening = len(line.text) - len(line.text.lstrip(" \u3000\u00a0"))
        line.x += line.size * sum(0.5 if character == " " else 1.0 for character in line.text[:opening])
        if columns:
            shown = [piece for piece in line.pieces if piece.text.strip()]
            places = [piece.x - number * line.size for number, piece in enumerate(shown[:16])]
            line.x = median(places) if places and all(len(piece.text) == 1 for piece in shown[:16]) else line.x
        line.text = line.text.strip(" \u3000\u00a0\r\n\t").replace("\x00", "").replace("\t", " ")
        if len(_APART.findall(line.text)) * 3 >= len(HAN.findall(line.text)) > 4:
            line.text = _APART.sub("", line.text)
    # A bold line may be drawn twice as well.
    twice = {id(after) for before, after in zip(lines, lines[1:]) if before.text == after.text and abs(before.x - after.x) + abs(before.y - after.y) < before.size * 0.2}
    return [line for line in lines if line.text and id(line) not in twice]


def _without_heads(pages: list[list[_Line]]) -> list[list[_Line]]:
    """Leaves out what stands at the top or the bottom of page after page, and the numbers of the pages."""
    def form(line: _Line) -> tuple[int, str]:
        return round(line.y / 4), re.sub(r"[0-9]+", "0", line.text)

    seen = Counter(edge for page in pages for edge in {form(line) for line in [*page[:2], *page[-2:]]})
    enough = max(3, len(pages) // 5)
    result = []
    chapter = ""
    for page in pages:
        edges = {id(line) for line in [*page[:2], *page[-2:]]}
        kept = []
        for number, line in enumerate(page):
            title = txt_auto_title(line.text) is not None
            if id(line) in edges:
                if _PAGE_NUMBER.fullmatch(line.text) or not title and seen[form(line)] >= enough:
                    continue
                # Every chapter may open a page, and its heading may then stand above the other pages of the chapter.
                if title and (line.text == chapter or any(other.text == line.text for other in page[number + 1:number + 3])):
                    continue
            if title:
                chapter = line.text
            kept.append(line)
        result.append(kept)
    return result


def _without_contents(page: list[_Line]) -> list[_Line]:
    """The page without the lines that lead to other pages: a book of another format makes a list of its own."""
    left = [line for line in page if _LEADER.search(line.text) is None]
    return left if len(left) == len(page) else [line for line in left if _CONTENTS.fullmatch(line.text) is None]


def _without_footnotes(page: list[_Line]) -> list[_Line]:
    """The page down to the footnotes: they would stand in the middle of the sentence that goes on over the page."""
    noted: set[str] = set()
    for number, line in enumerate(page):
        if number and line.note in noted and line.size < page[0].size * 1.05 and all(other.y <= line.y for other in page[number:]):
            return page[:number]
        noted.update(line.noted)
    return page


def _usual(values: list[float]) -> float:
    return Counter(round(value) for value in values).most_common(1)[0][0] if values else 0.0


def _opened(path: Path) -> _Document:
    if path.stat().st_size > _MAX_FILE:
        raise ValueError("Файл PDF больше 512 МиБ.")
    data = path.read_bytes()
    if b"%PDF-" not in data[:1024]:
        raise ValueError(f"{path.name} не похож на PDF.")
    document = _Document(data)
    if any(document.entries(tail.get("Encrypt")) for tail in document.tails):
        raise ValueError(f"Файл {path.name} закрыт паролем или защищён от копирования, прочитать его текст нельзя.")
    return document


def _printed(document: _Document) -> Iterator[tuple[list[_Line], list[Drawn], float]]:
    """The lines and the pictures of every page and how large its paper is. In a page of columns the places are turned as its lines are."""
    columns = False
    listed = list(document.pages())
    for number, (entries, resources, borders) in enumerate(listed):
        told(number, len(listed))
        contents = document.value(entries.get("Contents"))
        streams = map(document.value, contents) if isinstance(contents, list) else [contents]
        whole = b"\n".join(document.data(stream) for stream in streams if isinstance(stream, Stream))
        document.drawn = []
        # Some programs draw the last lines of the page before once more, beyond the edge of the paper.
        pieces = [piece for piece in document.shown(whole, resources)
                  if not borders or borders[0] <= piece.x <= borders[2] and borders[1] <= piece.y <= borders[3]]
        columns = _in_columns(pieces, columns)
        drawn = [Drawn(-picture.y, picture.x, *picture[2:]) for picture in document.drawn] if columns else document.drawn
        yield _page_lines(_turned(pieces) if columns else pieces, columns), drawn, (borders[2] - borders[0]) * (borders[3] - borders[1]) if borders else 0.0


def pdf_pictures(path: Path) -> list[tuple[str, bytes]]:
    """What the lines say and the pictures among them, in the order of the book; an empty pair ends a line."""
    document = _opened(path)
    pages = list(_printed(document))
    # What stands on page after page is a sign of the publisher or the paper itself.
    often = Counter(number for _, drawn, _ in pages for number in {id(picture.stream) for picture in drawn})
    known: dict[int, bytes] = {}
    found: list[tuple[str, bytes]] = []

    def drew(pictures: list[Drawn]) -> None:
        for picture in pictures:
            if (number := id(picture.stream)) not in known:
                known[number] = b""
                if sum(map(len, known.values())) < _MOST_PICTURES:
                    # The other pictures of the book may be whole.
                    with contextlib.suppress(*_BROKEN, ValueError, struct.error):
                        known[number] = _picture(document, picture.stream)
            if known[number]:
                found.extend((("", known[number]), ("", b"")))

    for lines, drawn, paper in pages:
        said = sum(len(line.text) for line in lines)
        # A scan of the page lies under the words that a program has read in it.
        kept = [picture for picture in drawn if often[id(picture.stream)] < 3 and not (said > 40 and paper and picture.area > paper * 0.7)]
        for line in lines:
            drew([picture for picture in kept if picture.y > line.y])
            kept = [picture for picture in kept if picture.y <= line.y]
            found += [(line.text, b""), ("", b"")]
        drew(kept)
    return found


def _picture(document: _Document, stream: Stream) -> bytes:
    """The picture as a JPEG or a PNG; nothing for one that is a mask or packed in another way."""
    entries = stream.entries
    filters = document.value(entries.get("Filter"))
    names = [document.value(name) for name in filters] if isinstance(filters, list) else [filters] if filters else []
    space = document.value(entries.get("ColorSpace"))
    kind = document.value(space[0]) if isinstance(space, list) and space else space
    if document.value(entries.get("ImageMask")) in (True, "true") or kind in ("DeviceCMYK", "Separation", "DeviceN", "Lab"):
        return b""
    if names and names[-1] in ("DCTDecode", "DCT"):
        return document.data(Stream({**entries, "Filter": names[:-1], "DecodeParms": None}, stream.data)) if len(names) > 1 else stream.data
    if names and names[-1] not in ("FlateDecode", "Fl"):
        return b""
    width, height, bits = (document.value(entries.get(key)) for key in ("Width", "Height", "BitsPerComponent"))
    if not all(isinstance(size, int) and size > 0 for size in (width, height)) or bits not in (1, 2, 4, 8) or width * height > _MAX_POINTS:
        return b""
    palette, colors = b"", 3 if kind in ("DeviceRGB", "CalRGB") else 1
    if kind == "ICCBased":
        colors = document.entries(space[1]).get("N") or 3
    elif kind == "Indexed":
        listed = document.value(space[3])
        palette = document.data(listed) if isinstance(listed, Stream) else listed if isinstance(listed, bytes) else b""
        base = document.value(space[1])
        if isinstance(base, list):
            base = "DeviceGray" if len(base) > 1 and document.entries(base[1]).get("N") == 1 else "DeviceRGB" if base[0] in ("ICCBased", "CalRGB") else None
        if base == "DeviceGray":
            palette = bytes(value for point in palette for value in (point,) * 3)
        elif base not in ("DeviceRGB", "CalRGB"):
            return b""
        palette = palette[:len(palette) // 3 * 3][:768]
        if not palette:
            return b""
    if colors not in (1, 3) or colors == 3 and bits != 8:
        return b""
    settings = document.value(entries.get("DecodeParms"))
    packed = document.entries(settings[-1] if isinstance(settings, list) and settings else settings)
    predictor = document.value(packed.get("Predictor")) or 1
    row = (width * colors * bits + 7) // 8
    data = document.data(Stream({**entries, "Filter": names, "DecodeParms": None}, stream.data))
    if predictor >= 10:
        # The rows are packed as those of a PNG already.
        if (packed.get("Columns") or 1) != width or len(data) < (row + 1) * height:
            return b""
        rows = data[:(row + 1) * height]
    elif predictor == 1 and len(data) >= row * height:
        rows = b"".join(b"\0" + data[start:start + row] for start in range(0, row * height, row))
    else:
        return b""
    chunks = [(b"IHDR", struct.pack(">IIBBBBB", width, height, bits, 3 if palette else 2 if colors == 3 else 0, 0, 0, 0)), *([(b"PLTE", palette)] if palette else []),
              (b"IDAT", zlib.compress(rows)), (b"IEND", b"")]
    return b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(content)) + name + content + struct.pack(">I", zlib.crc32(name + content)) for name, content in chunks)


def pdf_lines(path: Path) -> list[str]:
    """The paragraphs of the book. A line goes on in the next one unless it is short, or the next one is indented or set apart."""
    try:
        document = _opened(path)
        pages = [lines for lines, *_ in _printed(document)]
    except _BROKEN as exc:
        raise ValueError(f"Файл {path.name} повреждён.") from exc
    except ValueError as exc:
        if path.name in str(exc):
            raise
        raise ValueError(f"Файл {path.name} повреждён.") from exc
    if not any(pages) and document.unread:
        raise ValueError(f"Текст файла {path.name} не прочитать: его шрифт не говорит, какие это иероглифы. Поищите книгу в TXT или EPUB.")
    if not any(pages):
        raise ValueError(f"В файле {path.name} нет текста: похоже, это картинки страниц. Распознайте его программой с OCR или поищите книгу в TXT либо EPUB.")
    pages = [_without_footnotes(_without_contents(page)) for page in _without_heads(pages)]
    lines = [line for page in pages for line in page]
    left, size = _usual([line.x for line in lines]), _usual([line.size for line in lines]) or 1.0
    # In a book of short lines most of them are the first and the last of a paragraph, set further from the edge.
    edges = Counter(round(line.x) for line in lines)
    left = next((float(edge) for edge in sorted(edges) if left - size * 3 < edge < left - size * 1.2 and sum(edges[edge + step] for step in range(max(1, round(size / 2)))) * 20 >= len(lines)), left)
    widths = sorted(line.width for line in lines if HAN.search(line.text)) or [line.width for line in lines] or [0.0]
    full = widths[len(widths) * 9 // 10]
    # Lines of words end where a word does, and their letters are of any width.
    short = full - 2.5 if any(HAN.search(line.text) for line in lines) else full * 0.7
    # Most paragraphs take two lines or more, or the lines of all stand alike.
    gaps = sorted(before.y - after.y for page in pages for before, after in zip(page, page[1:]) if before.y > after.y)
    gap = gaps[len(gaps) // 4] if gaps else size * 1.5
    between, wider = (sum(gap * low < value < gap * high for value in gaps) for low, high in ((1.05, 1.18), (1.18, 1.9)))
    # Where lines stand evenly, a little more room is enough to part paragraphs, as word processors do.
    parted = gap * (1.18 if wider * 12 > len(gaps) and between * 50 < len(gaps) else 1.4)
    paragraphs: list[str] = []
    last: _Line | None = None
    title = False
    for page in pages:
        for number, line in enumerate(page):
            after_title, title = title, txt_auto_title(line.text) is not None
            starts = (last is None or title or after_title or line.note or line.x > left + size * 0.8 or abs(line.size - last.size) > size * 0.15
                      or last.width + max(0.0, last.x - left) / size < short
                      or number > 0 and last.y - line.y > parted)
            if starts or not paragraphs:
                paragraphs.append(line.text)
            else:
                before, after = paragraphs[-1], line.text
                if re.search(r"[а-яёa-z][-\u00ad]$", before) and after[:1].islower():
                    # A word parted by the end of the line.
                    paragraphs[-1] = before[:-1] + after
                else:
                    paragraphs[-1] = before + ("" if _WIDE.match(before[-1]) or _WIDE.match(after) else " ") + after
            last = line
    return paragraphs
