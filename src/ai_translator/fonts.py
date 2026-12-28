"""How wide a font of a book draws Russian letters."""

import struct
import zlib

# The letter whose width is measured; in a font for Russian it takes about half of the square.
_LETTER = 0x0430
_TABLES = (b"head", b"hhea", b"hmtx", b"cmap")
_LONGEST_TABLE = 32 * 1024 * 1024


def _tables(data: bytes) -> dict[bytes, bytes]:
    found = {}
    if data[:4] == b"wOFF":
        for index in range(struct.unpack_from(">H", data, 12)[0]):
            tag, start, packed, size = struct.unpack_from(">4sLLL", data, 44 + 20 * index)
            if tag in _TABLES and size <= _LONGEST_TABLE:
                table = data[start:start + packed]
                found[tag] = table if packed >= size else zlib.decompressobj().decompress(table, size)
    elif data[:4] in (b"\0\1\0\0", b"OTTO", b"true"):
        for index in range(struct.unpack_from(">H", data, 4)[0]):
            tag, _, start, size = struct.unpack_from(">4sLLL", data, 12 + 16 * index)
            if tag in _TABLES:
                found[tag] = data[start:start + size]
    return found


def _glyph(cmap: bytes, letter: int) -> int:
    for index in range(struct.unpack_from(">H", cmap, 2)[0]):
        platform, encoding, start = struct.unpack_from(">HHL", cmap, 4 + 8 * index)
        if platform not in (0, 3) or platform == 3 and encoding not in (1, 10):
            continue
        kind = struct.unpack_from(">H", cmap, start)[0]
        if kind == 4:
            double = struct.unpack_from(">H", cmap, start + 6)[0]
            ends = start + 14
            for place in range(0, double, 2):
                if struct.unpack_from(">H", cmap, ends + place)[0] < letter:
                    continue
                first, delta, offset = (struct.unpack_from(">H", cmap, ends + 2 + double * part + place)[0] for part in (1, 2, 3))
                if first > letter:
                    break
                glyph = letter
                if offset:
                    glyph = struct.unpack_from(">H", cmap, ends + 2 + double * 3 + place + offset + 2 * (letter - first))[0]
                if glyph:
                    return (glyph + delta) & 0xFFFF
                break
        elif kind == 12:
            for group in range(struct.unpack_from(">L", cmap, start + 12)[0]):
                first, last, glyph = struct.unpack_from(">LLL", cmap, start + 16 + 12 * group)
                if first <= letter <= last:
                    return glyph + letter - first
                if first > letter:
                    break
    return 0


def spaced_cyrillic(data: bytes) -> bool:
    """Whether the font draws a Russian letter as wide as a Chinese character, as fonts for Chinese do.

    «С н е г» in such a font looks like a row of single letters. A font that cannot be read counts as a usual one.
    """
    try:
        tables = _tables(data)
        if len(tables) < len(_TABLES):
            return False
        square = struct.unpack_from(">H", tables[b"head"], 18)[0]
        measured = struct.unpack_from(">H", tables[b"hhea"], 34)[0]
        glyph = _glyph(tables[b"cmap"], _LETTER)
        if not glyph or not measured:
            return False
        return struct.unpack_from(">H", tables[b"hmtx"], 4 * min(glyph, measured - 1))[0] >= 0.85 * square > 0
    except (struct.error, zlib.error):
        return False
