"""The paragraphs of RTF, which every old word processor writes, and of ODT, the document of LibreOffice."""

import re
import zipfile
import zlib
from pathlib import Path

from lxml import etree

from .markup import raised_note

_MAX_FILE = 256 * 1024 * 1024
_CODE = re.compile(rb"\\([a-zA-Z]{1,32})(-?[0-9]{1,10})? ?|\\'([0-9a-fA-F]{2})|\\([^a-zA-Z])|([{}])|[\r\n]+|([^\\{}\r\n]+)", re.DOTALL)
# What is no text of the story: tables of the document, pictures, the head and the foot of a page.
_NOT_TEXT = frozenset(b"fonttbl colortbl stylesheet info pict header headerl headerr headerf footer footerl footerr footerf footnote object themedata listtable "
                      b"listoverridetable generator xmlnstbl rsidtbl fldinst datastore latentstyles pgdsctbl revtbl bkmkstart bkmkend filetbl".split())
_BREAKS = frozenset(b"par line page sect row column".split())
_SIGNS = {b"tab": " ", b"cell": " ", b"emdash": "—", b"endash": "–", b"lquote": "‘", b"rquote": "’", b"ldblquote": "“", b"rdblquote": "”", b"bullet": "•", b"emspace": " ",
          b"enspace": " ", b"qmspace": " "}
_CHARSETS = {134: "gb18030", 136: "cp950", 204: "cp1251", 128: "cp932", 0: "cp1252"}


def _codec(page: int) -> str:
    if page == 936:
        return "gb18030"
    try:
        "".encode(f"cp{page}")
    except LookupError:
        return "cp1252"
    return f"cp{page}"


def rtf_lines(path: Path) -> list[str]:
    if path.stat().st_size > _MAX_FILE:
        raise ValueError("Документ RTF больше 256 МиБ.")
    data = path.read_bytes()
    if not data.lstrip().startswith(b"{\\rtf"):
        raise ValueError(f"{path.name} не похож на документ RTF.")
    parts: list[str] = []
    waiting = bytearray()
    page = "cp1252"
    fonts: dict[int, str] = {}
    # Whether the group is text, the font, how many characters stand for a \u in old programs, whether it is hidden, whether it is the list of fonts.
    text, font, after, hidden, listed = True, -1, 1, False, False
    # And where the raised text began that is still going on.
    raised: int | None = None
    kept: list[tuple[bool, int, int, bool, bool, int | None]] = []
    opened, skip = False, 0

    def flush() -> None:
        if waiting:
            parts.append(bytes(waiting).decode(fonts.get(font) or page, "replace"))
            waiting.clear()

    def lower() -> None:
        if raised is not None and raised_note("".join(parts[max(0, raised - 6):raised]), "".join(parts[raised:])):
            del parts[raised:]

    for match in _CODE.finditer(data):
        word, number, byte, sign, brace, plain = match.groups()
        if brace is not None:
            flush()
            if brace == b"{":
                kept.append((text, font, after, hidden, listed, raised))
                opened = True
            elif kept:
                if kept[-1][-1] is None:
                    lower()
                text, font, after, hidden, listed, raised = kept.pop()
            skip = 0
            continue
        first, opened = opened, False
        if word is not None:
            value = int(number) if number else None
            if first and word in _NOT_TEXT:
                text, listed = False, word == b"fonttbl"
            elif word == b"ansicpg" and value:
                page = _codec(value)
            elif word == b"f" and value is not None:
                flush()
                font = value
            elif word == b"fcharset" and listed and value in _CHARSETS and value:
                fonts[font] = _CHARSETS[value]
            elif word == b"uc" and value is not None:
                after = max(0, value)
            elif word in (b"v", b"deleted"):
                flush()
                hidden = value != 0
            elif word == b"super" and value != 0:
                flush()
                raised = len(parts) if raised is None else raised
            elif word in (b"plain", b"nosupersub", b"super", b"pard"):
                flush()
                lower()
                raised, hidden = None, hidden and word != b"plain"
            elif text and not hidden:
                if word == b"u" and value is not None:
                    flush()
                    # Half of a pair for a rare character is joined with the other half below.
                    parts.append(chr(value & 0xFFFF))
                    skip = after
                elif word in _BREAKS:
                    flush()
                    parts.append("\n")
                elif word in _SIGNS:
                    flush()
                    parts.append(_SIGNS[word])
            continue
        if sign == b"*":
            # A group that only newer programs know.
            text = False
            continue
        if not text or hidden:
            continue
        found = bytes((int(byte, 16),)) if byte is not None else {b"~": b" ", b"_": b"-", b"-": b""}.get(sign, sign) if sign is not None else plain or b""
        if skip and found:
            skip, found = max(0, skip - len(found)), found[skip:]
        waiting += found
    flush()
    whole = "".join(parts).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace").replace("\x00", "")
    return [line.strip(" \t\u00a0\u3000") for line in whole.rstrip("\n").split("\n")]


_TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
_STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
_LEFT_OUT = frozenset(f"{_TEXT}{name}" for name in ("note", "tracked-changes", "table-of-content", "sequence-decls", "bookmark-ref")) | {
    "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}annotation"}


def odt_lines(path: Path) -> list[str]:
    try:
        with zipfile.ZipFile(path) as archive:
            entry = next((info for info in archive.infolist() if info.filename == "content.xml"), None)
            if entry is None:
                raise ValueError(f"{path.name} не похож на документ ODT.")
            if entry.file_size > _MAX_FILE:
                raise ValueError("Документ ODT больше 256 МиБ.")
            root = etree.fromstring(archive.read(entry), etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError) as exc:
        raise ValueError(f"Документ {path.name} повреждён или закрыт паролем.") from exc
    parts: list[str] = []
    raised = {style.get(f"{_STYLE}name") for style in root.iter(f"{_STYLE}style")
              if any(re.match(r"super|[1-9]", kind.get(f"{_STYLE}text-position", "")) for kind in style.iter(f"{_STYLE}text-properties"))}
    ahead: list[etree._Element | str] = [root]
    while ahead:
        node = ahead.pop()
        if isinstance(node, str):
            parts.append(node)
            continue
        if node.tag == f"{_TEXT}span" and node.get(f"{_TEXT}style-name") in raised and raised_note("".join(parts[-6:]), "".join(node.itertext())):
            continue
        block = node.tag in (f"{_TEXT}p", f"{_TEXT}h")
        if node.tag == f"{_TEXT}line-break":
            parts.append("\n")
        elif node.tag in (f"{_TEXT}s", f"{_TEXT}tab"):
            parts.append(" ")
        inside = block or node.tag in (f"{_TEXT}span", f"{_TEXT}a")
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
