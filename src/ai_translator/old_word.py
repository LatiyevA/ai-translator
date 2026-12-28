"""The paragraphs of a DOC, the document of Word before 2007: a small file system with the text in pieces."""

import re
from bisect import bisect_left
from pathlib import Path
from struct import Struct, error, unpack_from

from .markup import note_lines, read_with, shifted

# WPS, the Chinese office, writes the same under a name of its own.
OLD_WORD = frozenset({".doc", ".wps"})
# With macros, and the templates that a writer may keep a book in.
NEW_WORD = frozenset({".docx", ".docm", ".dotx", ".dotm"})
SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX = 256 * 1024 * 1024
_LAST = 0xFFFFFFFA
_LONG, _SHORT = Struct("<I"), Struct("<H")
# The code of a field, such as a link, stands before what is printed: \x13 HYPERLINK … \x14 the text \x15.
_FIELD = re.compile("\x13[^\x13\x14\x15]*(?:\x14([^\x13\x14\x15]*))?\x15")
_BREAKS = str.maketrans({"\x07": "\r", "\x0b": "\r", "\x0c": "\r", "\x0e": "\r", "\x1e": "-", "\xa0": " ", "\t": " "})
# A note in the place of its mark, until the lines are known.
_NOTE = "\ufdd0", "\ufdd1"
_PLACED = re.compile(f"{_NOTE[0]}([^{_NOTE[1]}]*){_NOTE[1]}")
_UNPRINTED = re.compile("[\x00-\x0c\x0e-\x1f]")
# What Word 6 and 95 wrote the text of a Chinese system in.
_LANGUAGES = {0x0804: "gb18030", 0x1004: "gb18030", 0x0404: "cp950", 0x0C04: "cp950", 0x0419: "cp1251"}


class _Files:
    """The streams of the file, each a chain of sectors."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        self.sector, self.small = 1 << unpack_from("<H", data, 30)[0], 1 << unpack_from("<H", data, 32)[0]
        if self.sector not in (512, 4096) or self.small != 64:
            raise ValueError
        listed = list(unpack_from("<109I", data, 76))
        following = _LONG.unpack_from(data, 68)[0]
        for _ in range(_LONG.unpack_from(data, 72)[0]):
            if following >= _LAST or len(listed) > len(data) // self.sector:
                break
            *more, following = unpack_from(f"<{self.sector // 4}I", self._part(following))
            listed += more
        self.next = [number for place in listed if place < _LAST for number in unpack_from(f"<{self.sector // 4}I", self._part(place))]
        self.entries: dict[str, tuple[int, int]] = {}
        listing = self._chain(_LONG.unpack_from(data, 48)[0])
        self.cutoff = _LONG.unpack_from(data, 56)[0]
        for start in range(0, len(listing) - 127, 128):
            length = _SHORT.unpack_from(listing, start + 64)[0]
            name = listing[start:start + max(0, min(length, 64) - 2)].decode("utf-16-le", "replace")
            self.entries.setdefault(name, (_LONG.unpack_from(listing, start + 116)[0], _LONG.unpack_from(listing, start + 120)[0]))
        packed = self._chain(_LONG.unpack_from(data, 60)[0])
        self.next_small = list(unpack_from(f"<{len(packed) // 4}I", packed))
        self.pool = self._chain(self.entries.get("Root Entry", (_LAST, 0))[0])

    def _part(self, number: int) -> bytes:
        part = self.data[(number + 1) * self.sector:(number + 2) * self.sector]
        # The last sector may be cut short.
        return part.ljust(self.sector, b"\0") if part else b"\xff" * self.sector

    def _chain(self, number: int) -> bytes:
        parts: list[bytes] = []
        while number < len(self.next) and len(parts) <= len(self.next):
            parts.append(self._part(number))
            number = self.next[number]
        return b"".join(parts)

    def read(self, name: str) -> bytes:
        number, size = self.entries[name]
        if size >= self.cutoff:
            return self._chain(number)[:size]
        parts: list[bytes] = []
        while number < len(self.next_small) and len(parts) <= len(self.next_small):
            parts.append(self.pool[number * self.small:(number + 1) * self.small])
            number = self.next_small[number]
        return b"".join(parts)[:size]


def _text(files: _Files, name: str) -> str:
    main = files.read("WordDocument")
    version, language, flags = _SHORT.unpack_from(main, 2)[0], _SHORT.unpack_from(main, 6)[0], _SHORT.unpack_from(main, 10)[0]
    if flags & 0x0100:
        raise ValueError(f"Документ {name} закрыт паролем. Откройте его в Word и сохраните без пароля.")
    if version < 193:
        start, end = unpack_from("<2I", main, 24)
        return main[start:end].decode(_LANGUAGES.get(language, "gb18030"), "replace")
    amount = _LONG.unpack_from(main, 76)[0]
    place, length = unpack_from("<2I", main, 0x01A2)
    table = files.read("1Table" if flags & 0x0200 else "0Table")[place:place + length]
    at = 0
    while table[at] == 1:
        at += 3 + _SHORT.unpack_from(table, at + 1)[0]
    if table[at] != 2:
        raise ValueError
    pieces = (_LONG.unpack_from(table, at + 1)[0] - 4) // 12
    ends = unpack_from(f"<{pieces + 1}I", table, at + 5)
    parts = []
    # Where each piece lies in the file, how many bytes a character has there, and the numbers of its first character and the one after the last.
    laid: list[tuple[int, int, int, int]] = []
    for number in range(pieces):
        where = _LONG.unpack_from(table, at + 5 + 4 * (pieces + 1) + 8 * number + 2)[0]
        size = ends[number + 1] - ends[number]
        if size <= 0:
            continue
        if where & 0x40000000:
            start = (where & 0x3FFFFFFF) // 2
            laid.append((start, 1, ends[number], ends[number + 1]))
            parts.append(main[start:start + size].decode("cp1252", "replace").encode("utf-16-le"))
        else:
            laid.append((where, 2, ends[number], ends[number + 1]))
            parts.append(main[where:where + 2 * size])
    whole = b"".join(parts)
    streams = files.read("1Table" if flags & 0x0200 else "0Table")
    footnotes, headers, macros, remarks = unpack_from("<4I", main, 80)
    try:
        notes = [*_notes(whole, main, streams, 0x00AA, amount), *_notes(whole, main, streams, 0x020A, amount + footnotes + headers + macros + remarks)]
    except (error, IndexError):
        notes = []

    def said(start: int, end: int) -> str:
        return whole[2 * start:2 * end].decode("utf-16-le", "replace")

    # What stands in the place of the characters from one number to another.
    changes = [(place, place + 1, f"{_NOTE[0]}{note}{_NOTE[1]}") for place, note in notes]
    try:
        looks = _looks(main, streams, laid)
    except (error, IndexError):
        looks = []
    for start, end, look in looks:
        if look == _HIDDEN:
            changes.append((start, end, "".join(re.findall("[\r\x13-\x15]", said(start, end)))))
        elif (small := shifted(said(max(0, start - 6), start), said(start, end), lowered=look == _LOWERED)) != said(start, end):
            changes.append((start, end, small))
    text, done = [], 0
    for start, end, instead in sorted(changes):
        if done <= start and end <= amount:
            text += [said(done, start), instead]
            done = end
    return "".join(text) + whole[2 * done:2 * amount].decode("utf-16-le", "replace")


_HIDDEN, _RAISED, _LOWERED = 1, 2, 3
# How many bytes follow the code of a change of the look, by its upper three bits; 6 says it in the next byte.
_FOLLOWING = (1, 1, 2, 4, 2, 2, 0, 3)


def _look(changes: bytes) -> int:
    """What the changes of the look of a run come to: hidden or struck out by the editor, raised, lowered or 0."""
    look, at = 0, 0
    while at + 2 < len(changes):
        code = _SHORT.unpack_from(changes, at)[0]
        size = _FOLLOWING[code >> 13] or changes[at + 2] + 1
        value = changes[at + 2:at + 2 + size]
        if code in (0x083C, 0x0800) and value[0] == 1:
            return _HIDDEN
        if code == 0x2A48:
            look = {1: _RAISED, 2: _LOWERED}.get(value[0], 0)
        elif code == 0x4845 and len(value) == 2 and (place := int.from_bytes(value, "little", signed=True)):
            look = _RAISED if place > 0 else _LOWERED
        at += 2 + size
    return look


def _looks(main: bytes, streams: bytes, laid: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int]]:
    """The hidden, the raised and the lowered characters of the text, by their numbers; neighbours of one look are together."""
    places, size = unpack_from("<2I", main, 0x00FA)
    amount = max(0, (size - 4) // 8)
    runs: list[tuple[int, int, int]] = []
    for page in unpack_from(f"<{amount}I", streams, places + 4 * (amount + 1)) if 0 < amount <= 1_000_000 else ():
        sheet = main[(page & 0x3FFFFF) * 512:((page & 0x3FFFFF) + 1) * 512]
        if len(sheet) < 512:
            continue
        count = sheet[511]
        bounds = unpack_from(f"<{count + 1}I", sheet, 0)
        for number in range(count):
            if (at := 2 * sheet[4 * (count + 1) + number]) and (look := _look(sheet[at + 1:at + 1 + sheet[at]])):
                runs.append((bounds[number], bounds[number + 1], look))
    found: list[tuple[int, int, int]] = []
    runs.sort()
    for start, width, first, last in laid:
        stop = start + width * (last - first)
        for begin, end, look in runs[max(0, bisect_left(runs, (start, 0, 0)) - 1):bisect_left(runs, (stop, 0, 0))]:
            one, other = first + (max(begin, start) - start) // width, first + (min(end, stop) - start) // width
            if one >= other:
                continue
            if found and found[-1][1] == one and found[-1][2] == look:
                found[-1] = found[-1][0], other, look
            else:
                found.append((one, other, look))
    return found


def _notes(whole: bytes, main: bytes, streams: bytes, listed: int, start: int) -> list[tuple[int, str]]:
    """Where the text has a note, and the note: the text of all of them stands after the story."""
    places, size, texts, _ = unpack_from("<4I", main, listed)
    amount = max(0, (size - 4) // 6)
    if not amount or amount > 100_000:
        return []
    marks, ends = unpack_from(f"<{amount}I", streams, places), unpack_from(f"<{amount + 1}I", streams, texts)
    return [(mark, " ".join(_UNPRINTED.sub(" ", whole[2 * (start + one):2 * (start + other)].decode("utf-16-le", "replace")).split()))
            for mark, one, other in zip(marks, ends, ends[1:])]


def old_word_lines(path: Path) -> list[str]:
    if path.stat().st_size > _MAX:
        raise ValueError("Документ Word больше 256 МиБ.")
    try:
        text = _text(_Files(path.read_bytes()), path.name)
    except (error, KeyError, IndexError, ValueError) as exc:
        raise ValueError(str(exc) if path.name in str(exc) else f"Документ {path.name} повреждён или не похож на документ Word.") from exc
    for _ in range(8):
        text, found = _FIELD.subn(lambda field: field[1] or read_with(field[0].strip("\x13\x14\x15")), text)
        if not found:
            break
    lines = []
    for line in text.translate(_BREAKS).split("\r"):
        lines.append(_UNPRINTED.sub("", _PLACED.sub("", line)).strip(" \u3000"))
        lines += note_lines(_PLACED.findall(line)).splitlines()
    while lines and not lines[-1]:
        lines.pop()
    return lines
