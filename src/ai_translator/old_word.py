"""The paragraphs of a DOC, the document of Word before 2007: a small file system with the text in pieces."""

import re
from pathlib import Path
from struct import Struct, error, unpack_from

# WPS, the Chinese office, writes the same under a name of its own.
OLD_WORD = frozenset({".doc", ".wps"})
SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_MAX = 256 * 1024 * 1024
_LAST = 0xFFFFFFFA
_LONG, _SHORT = Struct("<I"), Struct("<H")
# The code of a field, such as a link, stands before what is printed: \x13 HYPERLINK … \x14 the text \x15.
_FIELD = re.compile("\x13[^\x13\x14\x15]*(?:\x14([^\x13\x14\x15]*))?\x15")
_BREAKS = str.maketrans({"\x07": "\r", "\x0b": "\r", "\x0c": "\r", "\x0e": "\r", "\x1e": "-", "\xa0": " ", "\t": " "})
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
    for number in range(pieces):
        where = _LONG.unpack_from(table, at + 5 + 4 * (pieces + 1) + 8 * number + 2)[0]
        size = min(ends[number + 1], amount) - ends[number]
        if size <= 0:
            continue
        if where & 0x40000000:
            start = (where & 0x3FFFFFFF) // 2
            parts.append(main[start:start + size].decode("cp1252", "replace"))
        else:
            parts.append(main[where:where + 2 * size].decode("utf-16-le", "replace"))
    return "".join(parts)


def old_word_lines(path: Path) -> list[str]:
    if path.stat().st_size > _MAX:
        raise ValueError("Документ Word больше 256 МиБ.")
    try:
        text = _text(_Files(path.read_bytes()), path.name)
    except (error, KeyError, IndexError, ValueError) as exc:
        raise ValueError(str(exc) if path.name in str(exc) else f"Документ {path.name} повреждён или не похож на документ Word.") from exc
    for _ in range(8):
        text, found = _FIELD.subn(lambda field: field[1] or "", text)
        if not found:
            break
    lines = [_UNPRINTED.sub("", line).strip(" \u3000") for line in text.translate(_BREAKS).split("\r")]
    while lines and not lines[-1]:
        lines.pop()
    return lines
