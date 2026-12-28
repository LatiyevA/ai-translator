"""The text of a Kindle book, MOBI, AZW3 or PRC, as one page of HTML. Nothing is asked of other programs."""

import re
from collections.abc import Callable
from pathlib import Path
from struct import error as OutOfData
from struct import unpack_from

KINDLE = frozenset((".mobi", ".azw", ".azw3", ".prc"))
_MAX_FILE = 512 * 1024 * 1024
_NONE, _PALMDOC, _HUFF = 1, 2, 17480
_NO_INDEX = 0xFFFFFFFF
# The parts of AZW3 are pages of their own, and MOBI marks a page with a tag of its own.
_FRAMES = re.compile(r"<head\b.*?</head\s*>|</?(?:html|body|guide|reference)\b[^>]*>|<\?.*?>|<!DOCTYPE[^>]*>", re.IGNORECASE | re.DOTALL)
_PAGE_BREAK = re.compile(r"</?mbp:[^>]*>", re.IGNORECASE)


def _unpacked(data: bytes) -> bytes:
    """The compression of PalmDOC: literals, a space with a letter, and copies of what stands a little earlier."""
    out = bytearray()
    place, size = 0, len(data)
    while place < size:
        code = data[place]
        place += 1
        if 1 <= code <= 8:
            out += data[place:place + code]
            place += code
        elif code < 0x80:
            out.append(code)
        elif code >= 0xC0:
            out += bytes((0x20, code ^ 0x80))
        else:
            pair = code << 8 | data[place]
            place += 1
            distance, length = pair >> 3 & 0x7FF, (pair & 7) + 3
            if not 0 < distance <= len(out):
                raise ValueError("distance")
            for _ in range(length):
                out.append(out[-distance])
    return bytes(out)


def _without_tails(data: bytes, flags: int) -> bytes:
    """A record of the text may end with service data; every kind of it tells its size in its last bytes."""
    for kind in range(1, 16):
        if flags >> kind & 1:
            size = 0
            for value in data[-4:]:
                size = (0 if value & 0x80 else size) << 7 | value & 0x7F
            data = data[:len(data) - size] if size else data
    if flags & 1 and data:
        # The rest of a character that the record cuts in two is repeated here.
        data = data[:len(data) - (data[-1] & 3) - 1]
    return data


def _records(data: bytes) -> list[bytes]:
    amount, = unpack_from(">H", data, 76)
    starts = [unpack_from(">L", data, 78 + 8 * number)[0] for number in range(amount)]
    if not starts or starts != sorted(starts) or starts[-1] > len(data):
        raise ValueError("records")
    return [data[first:last] for first, last in zip(starts, [*starts[1:], len(data)])]


def _told(head: bytes) -> dict[int, bytes]:
    """The records after the head of the book, by their kinds."""
    found: dict[int, bytes] = {}
    place = 16 + int(unpack_from(">L", head, 20)[0])
    if unpack_from(">L", head, 128)[0] & 0x40 and head[place:place + 4] == b"EXTH":
        amount, = unpack_from(">L", head, place + 8)
        place += 12
        for _ in range(min(amount, 1000)):
            kind, size = unpack_from(">LL", head, place)
            if size < 8:
                break
            found.setdefault(kind, head[place + 8:place + size])
            place += size
    return found


def kindle_cover(path: Path) -> bytes | None:
    """The picture that the book calls its cover."""
    if path.stat().st_size > _MAX_FILE:
        return None
    data = path.read_bytes()
    try:
        records = _records(data)
        if records[0][16:20] != b"MOBI" or (named := _told(records[0]).get(201)) is None:
            return None
        return records[unpack_from(">L", records[0], 108)[0] + unpack_from(">L", named, 0)[0]]
    except (OutOfData, IndexError, ValueError):
        return None


def kindle_pictures(path: Path) -> Callable[[int], bytes | None]:
    """What gives a picture by its number in the book, which begins with 1."""
    records = _records(path.read_bytes())
    first, = unpack_from(">L", records[0], 108)
    return lambda number: records[first + number - 1] if 0 < number <= len(records) - first else None


def _credits(head: bytes, encoding: str) -> tuple[str, str]:
    """The title and the author."""
    found = _told(head)
    start, size = unpack_from(">LL", head, 84)
    title, author = (" ".join(data.decode(encoding, "replace").split()) for data in (found.get(503) or head[start:start + size], found.get(100, b"")))
    return title, author


def kindle_page(path: Path, credits: list[str] | None = None) -> str:
    """The pages of the book in their order, without their frames. ``credits`` takes the title of the book and its author."""
    if path.stat().st_size > _MAX_FILE:
        raise ValueError("Книга Kindle больше 512 МиБ.")
    data = path.read_bytes()
    if data[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
        raise ValueError(f"{path.name} не похож на книгу Kindle. Преобразуйте её в EPUB, например программой Calibre.")
    try:
        records = _records(data)
        head = records[0]
        packing, _, _, amount, _, locked = unpack_from(">HHLHHH", head, 0)
        if locked:
            raise ValueError(f"Книга {path.name} защищена от копирования (DRM), прочитать её нельзя.")
        if packing == _HUFF:
            raise ValueError(f"Книга {path.name} сжата редким способом. Преобразуйте её в EPUB, например программой Calibre.")
        if packing not in (_NONE, _PALMDOC) or amount >= len(records):
            raise IndexError("text")
        encoding, tails, version, end = "cp1252", 0, 0, None
        if head[16:20] == b"MOBI":
            length, _, page, _, version = unpack_from(">LLLLL", head, 20)
            encoding = "utf-8" if page == 65001 else "gb18030" if page == 936 else "cp950" if page == 950 else "cp1252"
            if credits is not None:
                credits += _credits(head, encoding)
            tails = unpack_from(">H", head, 242)[0] if length >= 228 and version >= 5 else 0
        elif not head[16:]:
            encoding = "gb18030"
        if version >= 8:
            table, parts = unpack_from(">LL", head, 192)
            if parts > 1 and table != _NO_INDEX and records[table][:4] == b"FDST":
                # After the pages come their styles and drawings.
                end = unpack_from(">L", records[table], 16)[0]
        packed = (_without_tails(record, tails) for record in records[1:amount + 1])
        text = b"".join(map(_unpacked, packed) if packing == _PALMDOC else packed)[:end]
    except (OutOfData, IndexError) as exc:
        raise ValueError(f"Книга {path.name} повреждена.") from exc
    except ValueError as exc:
        if path.name in str(exc):
            raise
        raise ValueError(f"Книга {path.name} повреждена.") from exc
    return _PAGE_BREAK.sub("<hr/>", _FRAMES.sub("", text.decode(encoding, "replace")))
