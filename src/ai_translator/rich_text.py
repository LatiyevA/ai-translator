"""The paragraphs of RTF, which every old word processor writes, and of ODT, the document of LibreOffice."""

import re
import zipfile
import zlib
from pathlib import Path

from lxml import etree

from .markup import HEADING, note_lines, read_with, shifted
from .word_numbers import open_numbers

_MAX_FILE = 256 * 1024 * 1024
_CODE = re.compile(rb"\\([a-zA-Z]{1,32})(-?[0-9]{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.DOTALL)
# What is no text of the story: tables of the document, pictures, the head and the foot of a page.
_NOT_TEXT = frozenset(b"fonttbl colortbl stylesheet info pict header headerl headerr headerf footer footerl footerr footerf object themedata listtable "
                      b"listoverridetable generator xmlnstbl rsidtbl datastore latentstyles pgdsctbl revtbl bkmkstart bkmkend filetbl".split())
_BREAKS = frozenset(b"par line page sect row column".split())
_SIGNS = {b"tab": " ", b"cell": " ", b"emdash": "—", b"endash": "–", b"lquote": "‘", b"rquote": "’", b"ldblquote": "“", b"rdblquote": "”", b"bullet": "•", b"emspace": " ",
          b"enspace": " ", b"qmspace": " "}
_CHARSETS = {134: "gb18030", 136: "cp950", 204: "cp1251", 128: "cp932", 0: "cp1252"}


_HEADING_STYLE = re.compile(rb"\{\\s([0-9]{1,5})(?![0-9])(?:[^{};]|\{[^{}]{0,300}\}){0,2000}?[ \r\n]heading ([1-6]);", re.IGNORECASE)
_MAX_STYLES = 1024 * 1024


def _codec(page: int) -> str:
    if page == 936:
        return "gb18030"
    try:
        "".encode(f"cp{page}")
    except LookupError:
        return "cp1252"
    return f"cp{page}"


# A picture. Newer programs put it in a group of its own and an older copy after it.
_PICTURE = re.compile(rb"(\{\\\*\\shppict\s*)?+\{\\pict(?![a-zA-Z])")
_BRACE = re.compile(rb"[{}]")
_WORDS = re.compile(rb"\\\*|\\[a-zA-Z]+-?[0-9]* ?|\s+")
# These two stand around the number of a picture in the text while the places are told.
_OPENS, _CLOSES = "\ue0f0", "\ue0f1"


def _picture(data: bytes, start: int) -> tuple[bytes | None, int]:
    """The picture whose group is open at this place, if readers know its format, and the place after the group."""
    parts, depth, last = [], 1, start
    for brace in _BRACE.finditer(data, start):
        if depth == 1:
            parts.append(data[last:brace.start()])
        depth, last = depth + (1 if brace[0] == b"{" else -1), brace.end()
        if not depth:
            break
    whole = b"".join(parts)
    digits = _WORDS.sub(b"", whole) if (b"\\pngblip" in whole or b"\\jpegblip" in whole) and b"\\bin" not in whole else b""
    try:
        return bytes.fromhex(digits.decode("ascii")) or None, last
    except ValueError:
        return None, last


def rtf_pictures(path: Path) -> list[tuple[str, bytes]]:
    """What the lines say and the pictures among them, in the order of the file; an empty pair ends a line."""
    data = _rtf(path)
    kept: list[bytes] = []
    pictures: list[bytes] = []
    end = 0
    for match in _PICTURE.finditer(data):
        if match.start() < end:
            continue
        picture, after = _picture(data, match.end())
        # A starred group has no text of its own, so the number opens another one.
        kept += [data[end:match.start()], b"{" if match[1] else b""]
        end = after
        if picture is not None:
            kept.append(b"\\uc0\\u%d %d\\u%d " % (ord(_OPENS) - 65536, len(pictures), ord(_CLOSES) - 65536))
            pictures.append(picture)
    found: list[tuple[str, bytes]] = []
    for line in _rtf_lines(b"".join((*kept, data[end:]))):
        for said, number in re.findall(f"([^{_OPENS}]*)(?:{_OPENS}([0-9]+){_CLOSES})?", line):
            found += [(said, b"")] if said else []
            found += [("", pictures[int(number)])] if number else []
        found.append(("", b""))
    return found


def _rtf(path: Path) -> bytes:
    if path.stat().st_size > _MAX_FILE:
        raise ValueError("Документ RTF больше 256 МиБ.")
    data = path.read_bytes()
    if not data.lstrip().startswith(b"{\\rtf"):
        raise ValueError(f"{path.name} не похож на документ RTF.")
    return data


def rtf_lines(path: Path) -> list[str]:
    return _rtf_lines(_rtf(path))


def _rtf_lines(data: bytes) -> list[str]:
    parts: list[str] = []
    waiting = bytearray()
    page = "cp1252"
    fonts: dict[int, str] = {}
    # Whether the group is text, the font, how many characters stand for a \u in old programs, whether it is hidden, whether it is the list of fonts.
    text, font, after, hidden, listed = True, -1, 1, False, False
    # And where the raised or lowered text began that is still going on, and whether it is lowered.
    raised: tuple[int, bool] | None = None
    kept: list[tuple[bool, int, int, bool, bool, tuple[int, bool] | None]] = []
    # Where the text of a note begins and how deep its group is, and the notes of the paragraph.
    note: tuple[int, int] | None = None
    # The same for the code of a field.
    field: tuple[int, int] | None = None
    starred = False
    # How deep a heading the paragraph is, and where it begins. The style of a heading has the same name in every language.
    depth = begun = 0
    styles = {int(number): int(level) for number, level in _HEADING_STYLE.findall(data[:_MAX_STYLES])}
    notes: list[str] = []
    opened, skip = False, 0

    def flush() -> None:
        if waiting:
            parts.append(bytes(waiting).decode(fonts.get(font) or page, "replace"))
            waiting.clear()

    # The raised text that has just ended, as it was: Word keeps «[», «1» and «]» in groups of their own.
    ended: tuple[int, bool, str] | None = None

    def lower() -> None:
        nonlocal ended
        if raised is not None:
            start, lowered = raised
            ended = start, lowered, "".join(parts[start:])
            parts[start:] = [shifted("".join(parts[max(0, start - 6):start]), ended[2], lowered=lowered)]

    for match in _CODE.finditer(data):
        word, number, byte, sign, brace, plain = match.groups()
        if brace is not None:
            flush()
            if brace == b"{":
                kept.append((text, font, after, hidden, listed, raised))
                opened = True
            elif kept:
                if field is not None and len(kept) == field[1]:
                    parts[field[0]:] = [read_with("".join(parts[field[0]:]))]
                    field = None
                if note is not None and len(kept) == note[1]:
                    notes.append(" ".join("".join(parts[note[0]:]).split()))
                    del parts[note[0]:]
                    note = None
                if kept[-1][-1] is None:
                    lower()
                text, font, after, hidden, listed, raised = kept.pop()
            skip = 0
            continue
        first, opened = opened, False
        if word is not None:
            value = int(number) if number else None
            if starred and word in (b"footnote", b"fldinst"):
                text, first = kept[-1][0] if kept else True, True
            starred = False
            if first and word in _NOT_TEXT:
                text, listed = False, word == b"fonttbl"
            elif word == b"footnote" and first and note is None and text and not hidden:
                note, raised = (len(parts), len(kept)), None
            elif word == b"fldinst" and first and field is None and text:
                field = len(parts), len(kept)
            elif word == b"ansicpg" and value:
                page = _codec(value)
            elif word == b"f" and value is not None:
                flush()
                font = value
            elif word == b"fcharset" and listed and value in _CHARSETS and value:
                fonts[font] = _CHARSETS[value]
            elif word == b"outlinelevel" and value is not None and note is None and text:
                depth = value + 1 if value < 6 else 0
            elif word == b"s" and value in styles and note is None and text:
                depth = styles[value]
            elif word == b"uc" and value is not None:
                after = max(0, value)
            elif word in (b"v", b"deleted"):
                flush()
                hidden = value != 0
            elif word in (b"super", b"sub", b"up", b"dn") and value != 0:
                flush()
                if raised is None:
                    raised = len(parts), word in (b"sub", b"dn")
                    if ended is not None and ended[:2] == (len(parts) - 1, raised[1]):
                        parts[-1:], raised = [ended[2]], ended[:2]
            elif word in (b"plain", b"nosupersub", b"super", b"sub", b"up", b"dn", b"pard"):
                flush()
                lower()
                raised, hidden = None, hidden and word != b"plain"
                depth = 0 if word == b"pard" and note is None else depth
            elif text and not hidden:
                if word == b"u" and value is not None:
                    flush()
                    # Half of a pair for a rare character is joined with the other half below.
                    parts.append(chr(value & 0xFFFF))
                    skip = after
                elif word in _BREAKS:
                    flush()
                    if note is None and word in (b"par", b"sect"):
                        if depth and field is None and raised is None:
                            parts.insert(begun, HEADING * depth)
                        begun = len(parts) + 1
                    parts.append("\n")
                    if note is None and notes and word in (b"par", b"sect"):
                        parts.append(note_lines(notes))
                        notes.clear()
                        begun = len(parts)
                elif word in _SIGNS:
                    flush()
                    parts.append(_SIGNS[word])
            continue
        if sign == b"*":
            # A group that only newer programs know.
            text, starred = False, True
            continue
        if not text or hidden:
            continue
        found = bytes((int(byte, 16),)) if byte is not None else {b"~": b" ", b"_": b"-", b"-": b""}.get(sign, sign) if sign is not None else plain or b""
        if skip and found:
            skip, found = max(0, skip - len(found)), found[skip:]
        waiting += found
    flush()
    parts.append(f"\n{note_lines(notes)}" if notes else "")
    whole = "".join(parts).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace").replace("\x00", "")
    return [line.strip(" \t\u00a0\u3000") for line in whole.rstrip("\n").split("\n")]


_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
_LEFT_OUT = frozenset(f"{_TEXT}{name}" for name in ("ruby-text", "tracked-changes", "table-of-content", "sequence-decls", "bookmark-ref")) | {
    "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}annotation"}


def odt_lines(path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            entry = next((info for info in archive.infolist() if info.filename == "content.xml"), None)
            if entry is None:
                raise ValueError(f"{path.name} не похож на документ ODT.")
            if entry.file_size > _MAX_FILE:
                raise ValueError("Документ ODT больше 256 МиБ.")
            parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True)
            root = etree.fromstring(archive.read(entry), parser)
            look = next((info for info in archive.infolist() if info.filename == "styles.xml" and info.file_size <= _MAX_FILE // 8), None)
            styles = etree.fromstring(archive.read(look), parser) if look is not None else None
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError) as exc:
        raise ValueError(f"Документ {path.name} повреждён или закрыт паролем.") from exc
    numbers = open_numbers(root, styles)
    parts: list[str] = []
    # The names of the styles of raised and of lowered text, the latter with True.
    small = {style.get(f"{_STYLE}name"): place.startswith(("sub", "-")) for style in root.iter(f"{_STYLE}style") for kind in style.iter(f"{_STYLE}text-properties")
             if re.match(r"super|sub|-?[1-9]", place := kind.get(f"{_STYLE}text-position", ""))}
    hidden = {style.get(f"{_STYLE}name") for style in root.iter(f"{_STYLE}style") if any(kind.get(f"{_TEXT}display") == "none" for kind in style.iter(f"{_STYLE}text-properties"))}
    taken: set[etree._Element] = set()
    ahead: list[etree._Element | str] = [root]
    notes: list[str] = []
    while ahead:
        node = ahead.pop()
        if isinstance(node, str):
            parts.append(node)
            if node == "\n" and notes:
                parts.append(note_lines(notes))
                notes.clear()
            continue
        if node in taken or node.tag == f"{_TEXT}span" and node.get(f"{_TEXT}style-name") in hidden:
            continue
        if node.tag == f"{_TEXT}note":
            notes += [" ".join(" ".join("".join(line.itertext()) for line in body).split()) for body in node.iter(f"{_TEXT}note-body")]
            continue
        if node.tag == f"{_TEXT}span" and (lowered := small.get(node.get(f"{_TEXT}style-name"))) is not None:
            together = [node]
            while not together[-1].tail and (following := together[-1].getnext()) is not None and small.get(following.get(f"{_TEXT}style-name")) is lowered:
                together.append(following)
            text = "".join("".join(one.itertext()) for one in together)
            if (changed := shifted("".join(parts[-6:]), text, lowered=lowered)) != text:
                parts.append(changed)
                taken.update(together)
                continue
        block = node.tag in (f"{_TEXT}p", f"{_TEXT}h")
        if node.tag == f"{_TEXT}line-break":
            parts.append("\n")
        elif node.tag in (f"{_TEXT}s", f"{_TEXT}tab"):
            parts.append(" ")
        inside = block or node.tag in (f"{_TEXT}span", f"{_TEXT}a", f"{_TEXT}ruby-base")
        if node.tag == f"{_TEXT}h":
            depth = node.get(f"{_TEXT}outline-level", "1")
            parts.append(HEADING * (int(depth) if depth in ("1", "2", "3", "4", "5", "6") else 0))
        parts.append(numbers.get(node, ""))
        if inside:
            parts.append(re.sub(r"\s+", " ", node.text or ""))
        if block:
            ahead.append("\n")
        for child in reversed(node):
            if inside:
                ahead.append(re.sub(r"\s+", " ", child.tail or ""))
            if isinstance(child.tag, str) and child.tag not in _LEFT_OUT:
                ahead.append(child)
    return [line.strip(" \u00a0\u3000") for line in "".join(parts).rstrip("\n").split("\n")]
