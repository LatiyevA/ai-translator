"""The text of a page or a book whose first line names another encoding than the one it is in."""

import codecs
import contextlib
import re

from .markup import HAN, LEGACY_XML_ENCODINGS
from .txt_reading import _decode_legacy_chinese, _mostly_not_utf8, _private_use_share

XML_DECLARED_ENCODING = re.compile(rb"\A\s*<\?xml[^>]*?\bencoding\s*=\s*[\"']([A-Za-z0-9._:-]+)[\"']")
XML_DECLARATION_ENCODING = re.compile(r"(\A\s*<\?xml[^>]*?\bencoding\s*=\s*[\"'])[A-Za-z0-9._:-]+")
HTML_META_CHARSET = re.compile(rb"<meta\b[^>]*?charset\s*=\s*[\"']?([A-Za-z0-9._:-]+)", re.IGNORECASE)


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


_SURELY = 10


def _renamed(read: bytes, data: bytes) -> bytes:
    return read if read is data else XML_DECLARATION_ENCODING.sub(r"\g<1>UTF-8", read.decode("utf-8"), count=1).encode("utf-8")


def _decode_declared(data: bytes) -> bytes:
    """Re-encode a GB or Big5 document as UTF-8, decoding it with the superset of its declared charset."""
    if data.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data
    match = XML_DECLARED_ENCODING.match(data)
    if match is None:
        # Without an XML declaration the file must be UTF-8, yet HTML tools often save GB pages that declare
        # their charset only in <meta>.
        meta = HTML_META_CHARSET.search(data[:4096])
        if _is_utf8(data):
            return data
        if meta is None:
            return _undeclared_gb(data)
        declared = meta[1]
    else:
        declared = match[1]
    name = declared.decode("ascii").lower().replace("_", "-")
    if match is not None and name not in ("utf-8", "utf8") and len(HAN.findall(data[:400_000].decode("utf-8", "ignore"))) >= _SURELY and _is_utf8(data):
        # A program changed the text to UTF-8 and left the old name in the first line; no other text reads as UTF-8 by chance.
        return XML_DECLARATION_ENCODING.sub(r"\g<1>UTF-8", data.decode("utf-8"), count=1).encode("utf-8")
    if match is not None and name in ("utf-8", "utf8"):
        return _renamed(_undeclared_gb(data), data)
    candidates = LEGACY_XML_ENCODINGS.get(name)
    if candidates is None:
        return data
    decoded = []
    for encoding in candidates:
        with contextlib.suppress(UnicodeDecodeError):
            decoded.append(data.decode(encoding))
    if not decoded:
        return data  # libxml2 reports the broken bytes with their position.
    # Ties keep the first candidate.
    text = min(decoded, key=_private_use_share)
    return XML_DECLARATION_ENCODING.sub(r"\g<1>UTF-8", text, count=1).encode("utf-8")


def _undeclared_gb(data: bytes) -> bytes:
    # Some packers save GB or Big5 pages with no declaration at all. Only text that is mostly not UTF-8 and
    # reads as Chinese is converted, so a UTF-8 page with one broken byte keeps its error and position.
    if not _mostly_not_utf8(data):
        return data
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        try:
            _, text = _decode_legacy_chinese(data, error)
        except ValueError:
            return data
        if HAN.search(text):
            return text.encode("utf-8")
    return data
