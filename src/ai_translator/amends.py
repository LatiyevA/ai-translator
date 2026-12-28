"""Small faults of a page that a reader forgives: a bare &, <br> left open, a link in other letters than the file, a chapter in one <pre>."""

import html
import posixpath
import re
import unicodedata
from collections.abc import Collection
from functools import lru_cache
from html.entities import name2codepoint
from urllib.parse import quote, unquote, urlsplit

from lxml import etree

from .markup import HAN
from .txt_reading import without_scripts

XHTML_NAMED_ENTITY = re.compile(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|&([A-Za-z][A-Za-z0-9]*);", re.DOTALL)
XHTML_NAMED_ENTITY_BYTES = re.compile(XHTML_NAMED_ENTITY.pattern.encode("ascii"), re.DOTALL)


def _entity_reference(name: str | None) -> str | None:
    if name is None or name in ("amp", "lt", "gt", "quot", "apos") or name not in name2codepoint:
        # CDATA sections and comments hold literal text, such as "&copy;" in a script.
        return None
    return f"&#{name2codepoint[name]};"


def _xhtml_numeric_entities(data: bytes) -> bytes:
    """Turn HTML named entities into character references for documents without an XHTML DTD."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
        return XHTML_NAMED_ENTITY.sub(lambda match: _entity_reference(match[1]) or match[0], text).encode("utf-16")

    # Entity names and references are ASCII, and "&" is never part of a multibyte character in an
    # ASCII-compatible encoding, so a Latin-1, windows-1251 or Shift_JIS page is converted without decoding it.
    def numeric(match: re.Match) -> bytes:
        reference = _entity_reference(match[1].decode("ascii") if match[1] is not None else None)
        return reference.encode("ascii") if reference is not None else match[0]

    return XHTML_NAMED_ENTITY_BYTES.sub(numeric, data)


# What the pattern steps over as it is: a remark, a script in CDATA, an instruction, a tag.
_AS_IT_IS = rb"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>"
_VOID = rb"area|base|br|col|embed|hr|img|input|link|meta|param|source|track|wbr"
_STRAY = re.compile(
    rb"(?P<keep>" + _AS_IT_IS + rb")"
    # <br> and <img src="a.jpg"> with nothing that closes them.
    rb"|<(?P<void>" + _VOID + rb")(?P<rest>(?:\s(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*)?)>(?P<end>\s*</(?P=void)\s*>)?"
    rb"|</(?:" + _VOID + rb")\s*>"
    rb"|(?P<less><)(?![A-Za-z_/!?])"
    rb"|(?P<amp>&)(?!(?:[A-Za-z_][\w.-]*|#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6});)"
    rb"|&(?P<name>[A-Za-z_][\w.-]*);"
    rb"|&#(?P<code>[0-9]{1,7}|[xX][0-9a-fA-F]{1,6});"
    rb"|(?P<sign>[\x00-\x08\x0b\x0c\x0e-\x1f])", re.DOTALL | re.IGNORECASE)
_KNOWN = (b"amp", b"lt", b"gt", b"quot", b"apos")


def without_stray_signs(data: bytes) -> bytes:
    """The markup with its bare signs written as XML wants them. Every other fault stays and is told with its place."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"<!ENTITY" in data:
        return data
    # An entity that a DTD of its own explains has words behind it, and they are not here.
    if (declared := re.search(rb"<!DOCTYPE[^<>]*>", data, re.IGNORECASE)) and re.search(rb"SYSTEM|PUBLIC", declared[0]) and b"//DTD XHTML" not in declared[0]:
        return data
    if any(data.rfind(opens) > data.rfind(closes) for opens, closes in ((b"<!--", b"-->"), (b"<![CDATA[", b"]]>"), (b"<?", b"?>"))):
        return data

    def mend(match: re.Match[bytes]) -> bytes:
        if match["keep"] is not None:
            return match[0]
        if match["void"] is not None:
            return match[0] if match["rest"].endswith(b"/") or match["end"] is not None else b"<" + match["void"] + match["rest"] + b"/>"
        if match["less"] is not None:
            return b"&lt;"
        if match["amp"] is not None:
            return b"&amp;"
        if match["name"] is not None:
            return match[0] if match["name"] in _KNOWN else b"&amp;" + match["name"] + b";"
        if (code := match["code"]) is not None:
            number = int(code[1:], 16) if code[:1] in b"xX" else int(code)
            return match[0] if number in (9, 10, 13) or 32 <= number < 0xD800 or 0xE000 <= number < 0xFFFE or 0x10000 <= number <= 0x10FFFF else b""
        return b""

    # Nothing may stand before the declaration of XML.
    start = data.find(b"<?xml")
    if start > 0 and not data[:start].replace(b"\xef\xbb\xbf", b"").strip():
        data = data[start:]
    return _STRAY.sub(mend, data)


_TAG = re.compile(r"<[^<>]*>")
_XHTML = "http://www.w3.org/1999/xhtml"


def read_as_html(data: bytes) -> etree._ElementTree | None:
    """A page whose tags do not match, as a browser reads it; None unless every character of the story is still there."""
    data = data.removeprefix(b"\xef\xbb\xbf")
    if not re.search(rb"<body[\s>]", data, re.IGNORECASE):
        return None
    try:
        story = html.unescape(_TAG.sub("", without_scripts(data.decode("utf-8"))))
        page = etree.fromstring(re.sub(rb"\A\s*<\?xml[^<>]*\?>", b"", data), etree.HTMLParser(encoding="utf-8", huge_tree=True, remove_pis=True))
    except (UnicodeDecodeError, etree.XMLSyntaxError, ValueError):
        return None
    body = page.find("body") if page is not None else None
    if page is None or body is None or HAN.findall("".join(body.itertext())) != HAN.findall(story):
        return None
    root = etree.Element(f"{{{_XHTML}}}html", nsmap={None: _XHTML, "epub": "http://www.idpf.org/2007/ops"})
    _copied(page, root)
    return root.getroottree()


def read_as_fb2(data: bytes) -> etree._ElementTree | None:
    """An FB2 whose tags cross, with every one closed where it must be; None for a book cut short or one that would lose a character."""
    end = data.rfind(b"</FictionBook>")
    if end < 0:
        return None
    data = data[:end + len(b"</FictionBook>")]
    try:
        story = html.unescape(_TAG.sub("", re.sub(r"<binary\b[^<>]*>[^<]*</binary\s*>|<!--[^<>]*-->", "", data.decode("utf-8"))))
        root = etree.fromstring(data, etree.XMLParser(recover=True, resolve_entities=False, no_network=True, huge_tree=True, strip_cdata=False))
    except (UnicodeDecodeError, etree.XMLSyntaxError, ValueError):
        return None
    if root is None or etree.QName(root).localname != "FictionBook" or HAN.findall("".join(root.itertext(etree.Element))) != HAN.findall(story):
        return None
    return root.getroottree()


def _copied(source: etree._Element, target: etree._Element) -> None:
    pairs = [(source, target)]
    while pairs:
        old, new = pairs.pop()
        for name, value in old.attrib.items():
            prefix, _, local = name.rpartition(":")
            key = {"": local, "epub": f"{{http://www.idpf.org/2007/ops}}{local}", "xml": f"{{http://www.w3.org/XML/1998/namespace}}{local}",
                   "xlink": f"{{http://www.w3.org/1999/xlink}}{local}"}.get(prefix)
            if key is not None and local != "xmlns" and re.fullmatch(r"[A-Za-z_][\w.-]*", local):
                new.set(key, value)
        new.text = old.text
        for child in old:
            if not isinstance(child.tag, str) or not re.fullmatch(r"[A-Za-z_][\w.-]*", child.tag):
                # A remark, or a tag that is no name: its words stay.
                kept = "".join(child.itertext()) if isinstance(child.tag, str) else ""
                kept += child.tail or ""
                if len(new):
                    new[-1].tail = (new[-1].tail or "") + kept
                else:
                    new.text = (new.text or "") + kept
                continue
            copied = etree.SubElement(new, f"{{{_XHTML}}}{child.tag}")
            copied.tail = child.tail
            pairs.append((child, copied))


_LINKS = ("href", "src", "{http://www.w3.org/1999/xlink}href")


def _alike(name: str) -> str:
    return unicodedata.normalize("NFC", name).replace("\\", "/").casefold()


@lru_cache(maxsize=4)
def _spellings(names: frozenset[str]) -> dict[str, str | None]:
    """Each file by its name in small letters; None where two files differ only in the size of the letters."""
    found: dict[str, str | None] = {}
    for name in names:
        found[_alike(name)] = None if _alike(name) in found else name
    return found


def respelled(tree: etree._ElementTree, base: str, names: Collection[str]) -> bool:
    """Lead links to Images\\\\A.jpg and images/a.JPG to the file Images/a.jpg, as Windows and many readers do. True if any was changed."""
    files = names if isinstance(names, frozenset) else frozenset(names)
    changed = False
    for node in tree.iter(etree.Element):
        for attribute in _LINKS:
            link = node.get(attribute)
            if not link or link.startswith("#") or ":" in link:
                continue
            try:
                parts = urlsplit(link.replace("\\", "/"))
            except ValueError:
                continue
            path = unquote(parts.path)
            if not path or path.startswith("/") or parts.netloc or parts.query:
                continue
            name = unicodedata.normalize("NFC", posixpath.normpath(posixpath.join(posixpath.dirname(base), path)))
            if name in files and "\\" not in link:
                continue
            if (real := name if name in files else _spellings(files).get(_alike(name))) is not None:
                node.set(attribute, quote(posixpath.relpath(real, posixpath.dirname(base) or ".")) + (f"#{parts.fragment}" if parts.fragment else ""))
                changed = True
    return changed


_SENTENCE = re.compile("[。！？…”』」]")


def open_preformatted(root: etree._Element) -> bool:
    """Make paragraphs of the lines of a story that a converter put into one <pre>. True if there was such a page."""
    changed = False
    for block in list(root.iter("{*}pre")):
        lines = [line.strip() for line in (block.text or "").splitlines() if line.strip()]
        # A sign on a wall or a poem laid out with spaces stays as it is.
        if len(block) or len(lines) < 3 or sum(1 for line in lines if HAN.search(line) and _SENTENCE.search(line)) * 2 < len(lines):
            continue
        namespace = etree.QName(block).namespace
        block.tag, block.text = etree.QName(namespace, "div").text, "\n"
        for line in lines:
            paragraph = etree.SubElement(block, etree.QName(namespace, "p").text)
            paragraph.text, paragraph.tail = line, "\n"
        changed = True
    return changed
