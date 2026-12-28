import codecs
import contextlib
import copy
import hashlib
import html
import json
import lzma
import os
import posixpath
import re
import shutil
import struct
import unicodedata
import zipfile
import zlib
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import partial
from html.entities import name2codepoint
from io import BytesIO
from itertools import accumulate, count
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

from lxml import etree

from .ebook import Cover, Line, Novel, Section, novel, typeset
from .ebook import writer as ebook_writer
from .errors import decode_error, json_error, text_codec, xml_error
from .fonts import spaced_cyrillic
from .numerals import _integer
from .pagination import page_lines, without_pages
from .paths import book_suffix

HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
ANCHOR = re.compile(r"⟦A[0-9]{1,18}⟧")
HTML_CHARSET = re.compile(r"(\bcharset\s*=\s*)[\"']?[^\s;\"']*[\"']?", re.IGNORECASE)
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
DC = "{http://purl.org/dc/elements/1.1/}"
SVG = "{http://www.w3.org/2000/svg}"
XHTML = "{http://www.w3.org/1999/xhtml}"
SVG_TEXT_POSITION = frozenset(("x", "y", "dx", "dy", "rotate"))
TXT_NUMBER = "〇零一二三四五六七八九十百千万两兩壹贰貳叁參肆伍陆陸柒捌玖拾佰仟0-9０-９"
# Separators that may follow a chapter number: punctuation, brackets, dots and dashes used by Chinese typesetters.
TXT_SEPARATOR = r"\s:：、.．·・•—–―－\-~～_＿|｜,，(（\[【《〈「『〔)）\]】》〉」』〕"
TXT_SEPARATOR_CHARACTERS = " \t\u3000:：、.．·・•—–―－-~～_＿|｜,，"
# Some typesetters put spaces around the number: 第 1 章.
TXT_HEADING = re.compile(rf"第[ \t\u3000]*([{TXT_NUMBER}]+)[ \t\u3000]*([章节節回卷部篇集])(?=$|[{TXT_SEPARATOR}])")
# In a short line a numbered heading may run straight into its title: 第七章风起云涌. A particle or pronoun
# after the number means a sentence that mentions a chapter instead: 第二章里他才明白.
TXT_BARE_HEADING = re.compile(
    rf"第[ \t\u3000]*([{TXT_NUMBER}]+)[ \t\u3000]*([章节節回卷部篇集])(?![里裡中内內的是讲講说說就了也都又才还還和与與跟之所以已经經])"
)
TXT_SPECIAL_HEADING = re.compile(
    rf"(?:序章|序言|序|前言|引言|楔子|引子|尾声|尾聲|后记|後記|后序|後序|终章|終章|完本感言|完[结結]感言|大[结結]局|[结結]局|尾章|最[终終]章|最[后後]一章|[间間]章|幕[间間]|特[别別]篇|外[传傳]|跋|附[录錄]|作品相[关關]|人物介[绍紹]|内容简介|內容簡介|作品简介|简介|簡介"
    rf"|番外篇?[{TXT_NUMBER}]*|卷[{TXT_NUMBER}]+|[上中下]卷)"
    rf"(?=$|[{TXT_SEPARATOR}])"
    # Of a play, a comic or a storyteller's tale. 第一幕，他 is a sentence.
    rf"|第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[话話幕折](?=$|[\s:：·「『（(])"
)
TXT_LATIN_HEADING = re.compile(r"(?:chapter|глава)\s+(?:[0-9]+|[ivxlcdm]+)\b", re.IGNORECASE)
# A volume, 第一卷 风起, but not a chapter named with its volume, 第一卷 第三章.
TXT_VOLUME = re.compile(rf"(?:第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[卷部集篇]|卷[{TXT_NUMBER}]+|[上中下]卷)"
                        rf"(?!.*第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回])")
TXT_SENTENCE_END = re.compile(r"[。！？!?；;…]")
TXT_SHORT_HEADING = 30
FB2_AUXILIARY_BODIES = frozenset(("notes", "footnotes", "endnotes", "comments"))
# Saved chapter numbers are meaningful only for the rules that produced them.
CHAPTER_CATALOG_VERSION = 11
FORMAT_CATALOG_VERSIONS = {".fb2": 12, ".zip": 12, ".epub": 14}
CHAPTER_KINDS = frozenset("章回")
SECTION_KINDS = frozenset("节節")
BLOCKS = frozenset("""
    address article aside blockquote body caption dd div dl dt epigraph figcaption
    figure footer h1 h2 h3 h4 h5 h6 header li main nav ol p poem pre section
    stanza subtitle table tbody td text-author tfoot th thead title tr ul v
""".split())
# Blocks of one format only: <cite> is a quotation block in FB2 but a title inside a sentence in XHTML.
FB2_BLOCKS = BLOCKS | frozenset(("annotation", "cite", "date"))
XHTML_BLOCKS = BLOCKS | frozenset("""
    center details dialog dir fieldset form hgroup legend menu search summary
""".split())
# A <cite> inside a heading is a title in a sentence, so it gets no space of its own.
TITLE_BREAKS = XHTML_BLOCKS | frozenset(("annotation", "br", "date", "hr"))
XHTML_OPAQUE = frozenset("""
    audio canvas iframe math rt rp script style svg video
""".split())
XHTML_VOID = frozenset("area br col embed hr img input source track wbr".split())
# Elements HTML parsers treat as void; only output uses this, so text extraction stays unchanged.
XHTML_EMPTY_OUTPUT = XHTML_VOID | frozenset("base link meta param".split())
XHTML_HEADINGS = tuple(f"h{level}" for level in range(1, 7))
XML_EMPTY = frozenset(("image", "empty-line"))
MAX_EPUB_EXPANDED = 512 * 1024 * 1024
SUPPORTED_COMPRESSION = frozenset((zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED, zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA))
MAX_EPUB_ENTRIES = 20_000
MAX_EPUB_DIRECTORY = 16 * 1024 * 1024
MAX_EPUB_MARKUP = 32 * 1024 * 1024
MAX_EPUB_TOTAL_MARKUP = 128 * 1024 * 1024
MAX_TXT_BYTES = 32 * 1024 * 1024
MAX_FB2_BYTES = 128 * 1024 * 1024
XHTML_ENTITIES = "\n".join(
    f'<!ENTITY {name} "&#{number};">' for name, number in name2codepoint.items()
)


@dataclass
class Unit:
    source: str
    replace: Callable[[str], None]
    link_labels: tuple[tuple[str | None, str | None], ...] = ()
    line_breaks: frozenset[str] = frozenset()
    markup_markers: frozenset[str] = frozenset()
    positioned_labels: tuple[tuple[str | None, str | None], ...] = ()
    # Puts the untranslated paragraph after this one, for a bilingual book; called before ``replace``.
    show_original: Callable[[], None] | None = None

    def visible_text(self, text: str, *, show_line_breaks: bool = True) -> str:
        if not self.markup_markers:
            return text

        def replace_marker(match: re.Match) -> str:
            if show_line_breaks and match[0] in self.line_breaks:
                return "\n"
            return "" if match[0] in self.markup_markers else match[0]

        return ANCHOR.sub(replace_marker, text)


@dataclass(frozen=True)
class Chapter:
    title: str
    spans: tuple[tuple[int, int, int], ...]

    @property
    def unit_count(self) -> int:
        return sum(end - start for _, start, end in self.spans)


def chapter_selection(chapters: Iterable[Chapter]) -> Chapter:
    chapters = tuple(chapters)
    if len(chapters) == 1:
        return chapters[0]
    merged: list[tuple[int, int, int]] = []
    for section, start, stop in sorted(span for chapter in chapters for span in chapter.spans):
        if merged and merged[-1][0] == section and start <= merged[-1][2]:
            merged[-1] = (section, merged[-1][1], max(stop, merged[-1][2]))
        else:
            merged.append((section, start, stop))
    return Chapter("Выбранные главы", tuple(merged))


@dataclass
class Book:
    sections: list[list[Unit]]
    write: Callable[[Path], None]
    narrative_sections: frozenset[int] = frozenset()
    chapters: tuple[Chapter, ...] = ()
    # The detected or requested encoding of a TXT source, for inspection.
    encoding: str | None = None
    # The translated TXT arranged as a book with a title and chapters, for an output in another format.
    arrange: Callable[[str], Novel] | None = None
    # The lines of a TXT that seem to come from a download site and not from the author.
    site_lines: tuple[str, ...] = ()
    # The titles of the chapters of a TXT that repeat another one word for word.
    copies: tuple[str, ...] = ()
    # Adds a chapter with this title and these paragraphs at the end of the book, before it is written.
    append: Callable[[str, list[str]], None] | None = None
    # For a book made of a TXT.
    cover: Cover | None = None
    # Leaves so many paragraphs of a TXT in the file and drops the rest.
    cut: Callable[[int], None] | None = None

    def beyond(self, amount: int) -> set[int]:
        """The ids of the units that only the chapters after the first ``amount`` need, their entries in the contents included."""
        def units(chapters: Iterable[Chapter]) -> dict[int, str]:
            return {id(unit): unit.source for chapter in chapters for section, start, end in chapter.spans for unit in self.sections[section][start:end]}

        near = units(self.chapters[:amount])
        far = {unit: text for unit, text in units(self.chapters[amount:]).items() if unit not in near}
        elsewhere = set(far.values()) - set(near.values())
        beyond = set(far)
        for section in self.sections:
            # The name of a page stands before its chapter and belongs to it.
            coming = False
            for unit in reversed(section):
                if id(unit) in far or id(unit) in near:
                    coming = id(unit) in far
                elif coming or unit.source in elsewhere:
                    beyond.add(id(unit))
        return beyond

    def writer(self, output: Path, source: Path) -> Callable[[Path], None]:
        """What writes the translation into a file with the extension of ``output``."""
        if self.arrange is None or book_suffix(output) == book_suffix(source):
            return self.write
        arrange = self.arrange

        def with_cover(name: str) -> Novel:
            arranged = arrange(name)
            arranged.cover = self.cover
            return arranged
        return ebook_writer(output, with_cover)


def chapter_revision(path: Path, encoding: str | None, txt_map: Path | None = None) -> str:
    stat = path.stat()
    version = FORMAT_CATALOG_VERSIONS.get(path.suffix.lower(), CHAPTER_CATALOG_VERSION)
    identity: tuple[object, ...] = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns,
                                    _codec_family(encoding) if encoding else "", version)
    if txt_map is not None:
        identity += (chapter_revision(txt_map, None),)
    return hashlib.sha256(repr(identity).encode("utf-8")).hexdigest()


def _chapter_catalog(regions: list[tuple[int, int, int]], starts: dict[tuple[int, int], str]) -> tuple[Chapter, ...]:
    if not starts or not regions:
        return ()
    edges = list(accumulate((end - start for _, start, end in regions), initial=0))
    if not edges[-1]:
        return ()
    positions = {section: (edges[index], start, end) for index, (section, start, end) in enumerate(regions)}
    titles = {0: "Начало книги"}
    for (section, index), title in sorted(starts.items()):
        if section in positions:
            offset, start, end = positions[section]
            absolute = offset + index - start
            if start <= index <= end and absolute < edges[-1]:
                titles[absolute] = title
    bookmarks = sorted(titles.items()) + [(edges[-1], "")]
    chapters = []
    for (start, title), (end, _) in zip(bookmarks, bookmarks[1:]):
        spans = []
        for index in range(bisect_right(edges, start) - 1, bisect_left(edges, end)):
            section, base, stop = regions[index]
            if base < stop:
                spans.append((section, base + max(start - edges[index], 0),
                              base + min(end, edges[index + 1]) - edges[index]))
        chapters.append(Chapter(title, tuple(spans)))
    return tuple(chapters)


def _drop_chinese_sort_keys(metadata: etree._Element) -> None:
    """Remove the Chinese sort spellings of the title, the authors and the series that are being translated.

    Readers sort a book by file-as and calibre:title_sort when they are present, so a kept 雪夜的故事 would file
    the Russian book under its Chinese title. Without them the reader sorts by the translated name.
    """
    translated = {child.get("id") for child in metadata
                  if (child.tag in EPUB_METADATA or _name(child) == "meta"
                      and child.get("property") == "belongs-to-collection")
                  and child.get("id") and HAN.search("".join(child.itertext()))}
    for child in list(metadata):
        if not isinstance(child.tag, str):
            continue
        if child.tag in EPUB_METADATA:
            for attribute in [name for name in child.attrib if etree.QName(name).localname == "file-as"]:
                if HAN.search(child.get(attribute, "")):
                    del child.attrib[attribute]
        if _name(child) != "meta":
            continue
        refined = child.get("refines", "").strip().removeprefix("#")
        if (child.get("property") == "file-as" and refined in translated and HAN.search(child.text or "")
                or child.get("name") in ("calibre:title_sort", "calibre:author_sort")
                and HAN.search(child.get("content", ""))):
            metadata.remove(child)


def _mirror_key(unit: Unit) -> str | None:
    """The visible original of a title, with a line break read as a space; None when it holds a link or a note."""
    visible = ANCHOR.sub(lambda match: " " if match[0] in unit.line_breaks else
                         "" if match[0] in unit.markup_markers else match[0], unit.source)
    if ANCHOR.search(visible):
        return None
    return " ".join(visible.split()) or None


def _mirrored(value: str, source: Unit, target: Unit) -> str | None:
    """The translation of one title written for another with the same original, or None if it cannot carry it."""
    if source.source == target.source:
        return value
    # The same markers in another place, such as 第一章 <em>风云</em> against <span>第一章</span> 风云, would put
    # the entry's styling around other words.
    if target.markup_markers:
        # Its own markup, such as a <span> in a contents entry, would be lost; it keeps its own translation.
        return None
    visible = ANCHOR.sub(lambda match: " " if match[0] in source.line_breaks else
                         "" if match[0] in source.markup_markers else match[0], value)
    return " ".join(visible.split())


def _mirror_table_labels(lines: list[Unit], labels: list[Unit], *, skip: frozenset[str] = frozenset(),
                         spared: set[int] | None = None) -> set[str]:
    """Give a table-of-contents entry the translation of the one line in the book with the same original.

    The tables are translated after the book in their own requests, so the model may word a title again
    differently; the reader would then see one name in the contents and another above the chapter. Entries of
    the two tables, NAV and NCX, that share an original with no heading in the book take the first written.
    The originals are compared as the reader sees them, so a heading split by <br/> or styled with <span> still
    finds its entry. Returns the originals it ties together.

    An entry that always takes the words of its heading needs no translation of its own: with ``spared`` its id goes
    there, and the heading writes it too.
    """
    counts = Counter(_mirror_key(unit) for unit in lines)
    label_counts = Counter(_mirror_key(unit) for unit in labels)
    translated: dict[str, tuple[str, Unit, bool]] = {}
    written: dict[str, list[tuple[Unit, Callable[[str], None]]]] = {}

    def heading(text: str, unit: Unit, original: Callable[[str], None]) -> Callable[[str], None]:
        def replace(value: str) -> None:
            original(value)
            translated[text] = (value, unit, True)
            for label, write in written.get(text, ()):
                if (mirrored := _mirrored(value, unit, label)) is not None:
                    write(mirrored)
        return replace

    def label(text: str, unit: Unit, original: Callable[[str], None]) -> Callable[[str], None]:
        def replace(value: str) -> None:
            written.setdefault(text, []).append((unit, original))
            if text in translated and (mirrored := _mirrored(*translated[text][:2], unit)) is not None:
                original(mirrored)
                return
            original(value)
            if text not in translated:
                translated[text] = (value, unit, False)
                for other, write in written.get(text, ())[:-1]:
                    if (mirrored := _mirrored(value, unit, other)) is not None:
                        write(mirrored)
        return replace

    tied = set()
    for unit in lines:
        text = _mirror_key(unit)
        # A line found twice, such as the same title above two chapters, may be translated differently in each.
        if text is not None and text not in skip and label_counts[text] and counts[text] == 1:
            unit.replace = heading(text, unit, unit.replace)
            tied.add(text)
    for unit in labels:
        text = _mirror_key(unit)
        if text is None or text in skip or counts[text] > 1 or not counts[text] and label_counts[text] < 2:
            continue
        if spared is not None and text in tied and not unit.markup_markers:
            written.setdefault(text, []).append((unit, unit.replace))
            spared.add(id(unit))
            continue
        unit.replace = label(text, unit, unit.replace)
        tied.add(text)
    return tied


class _XHTMLResolver(etree.Resolver):
    def resolve(self, url, public_id, context):
        if public_id and public_id.startswith("-//W3C//DTD XHTML "):
            return self.resolve_string(XHTML_ENTITIES, context)
        return self.resolve_string("", context)


XML_DECLARED_ENCODING = re.compile(rb"\A\s*<\?xml[^>]*?\bencoding\s*=\s*[\"']([A-Za-z0-9._:-]+)[\"']")
XML_DECLARATION_ENCODING = re.compile(r"(\A\s*<\?xml[^>]*?\bencoding\s*=\s*[\"'])[A-Za-z0-9._:-]+")
HTML_META_CHARSET = re.compile(rb"<meta\b[^>]*?charset\s*=\s*[\"']?([A-Za-z0-9._:-]+)", re.IGNORECASE)
CDATA_STYLE = re.compile(rb"(<(?:[\w.-]+:)?style\b[^>]*>)<!\[CDATA\[(\s*)/\*\*/(.*?)/\*\*/(\s*)\]\]>(</(?:[\w.-]+:)?style>)",
                         re.DOTALL)
XHTML_NAMED_ENTITY = re.compile(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->|&([A-Za-z][A-Za-z0-9]*);", re.DOTALL)
XHTML_NAMED_ENTITY_BYTES = re.compile(XHTML_NAMED_ENTITY.pattern.encode("ascii"), re.DOTALL)
# Chinese files often declare a legacy charset but use characters of its superset; libxml2 then rejects the file.
LEGACY_XML_ENCODINGS = {
    **dict.fromkeys(("gb2312", "gbk", "cp936", "x-gbk", "gb-2312-80", "euc-cn", "csgb2312", "gb18030", "windows-936"),
                    ("gb18030",)),
    **dict.fromkeys(("big5", "big5-hkscs", "big5hkscs", "cp950", "x-big5", "csbig5", "windows-950"),
                    ("cp950", "big5hkscs")),
}


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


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
    candidates = LEGACY_XML_ENCODINGS.get(declared.decode("ascii").lower().replace("_", "-"))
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


def _utf8_breaks(data: bytes) -> tuple[int, int]:
    """Characters that fail as UTF-8 and non-ASCII characters that read cleanly, to tell GB text from a stray byte."""
    text = data.decode("utf-8", errors="replace")
    broken = text.count("\ufffd")
    return broken, sum(character >= "\x80" for character in text) - broken


def _mostly_not_utf8(data: bytes) -> bool:
    # GB, Big5 and random bytes break at most characters, a UTF-8 page with a damaged byte at a few among many.
    # A short page with three Chinese characters and one bad byte can show three breaks against two clean ones.
    broken, clean = _utf8_breaks(data)
    return broken > 2 * clean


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


UNDEFINED_PREFIX = etree.ErrorTypes.NS_ERR_UNDEFINED_NAMESPACE
UNDECLARED_ENTITY = etree.ErrorTypes.ERR_UNDECLARED_ENTITY
KNOWN_PREFIXES = {b"epub": b"http://www.idpf.org/2007/ops", b"mbp": b"urn:x-ai-translator:mbp",
                  b"xlink": b"http://www.w3.org/1999/xlink", b"opf": b"http://www.idpf.org/2007/opf"}
ROOT_START_TAG = re.compile(rb"<(?![?!])[A-Za-z_][^\s/>]*")


def _declare_prefixes(data: bytes) -> bytes:
    """Declare the well-known prefixes a document uses without declaring them, on its root element."""
    match = ROOT_START_TAG.search(data)
    if match is None or data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data
    end = data.find(b">", match.end())
    start_tag = data[match.start():end]
    declarations = b"".join(
        b' xmlns:%s="%s"' % (prefix, uri) for prefix, uri in KNOWN_PREFIXES.items()
        if re.search(rb"[<\s]" + prefix + rb":", data) and b"xmlns:" + prefix + b"=" not in start_tag)
    return data[:match.end()] + declarations + data[match.end():] if declarations and end > 0 else data


def _xml(data: bytes, *, xhtml: bool = False, large_fb2: bool = False, name: str | None = None,
         html_entities: bool = False) -> etree._ElementTree:
    data = _decode_declared(data)

    def parse(content: bytes) -> etree._ElementTree:
        parser = etree.XMLParser(
            resolve_entities="internal" if xhtml else False, no_network=True,
            load_dtd=xhtml, huge_tree=large_fb2, strip_cdata=False,
        )
        if xhtml:
            parser.resolvers.add(_XHTMLResolver())
        return etree.parse(BytesIO(content), parser)

    try:
        tree = None
        while tree is None:
            try:
                tree = parse(data)
            except etree.XMLSyntaxError as exc:
                if not (xhtml or name is not None or html_entities):
                    raise
                kinds = {error.type for error in exc.error_log}
                converted = data
                if UNDEFINED_PREFIX in kinds and (xhtml or name is not None):
                    # Kindle and Sigil books write epub:type or mbp:pagebreak without declaring the prefix, and
                    # HTML readers open them all the same.
                    converted = _declare_prefixes(converted)
                if UNDECLARED_ENTITY in kinds:
                    # <!DOCTYPE html> declares no entities, yet EPUB tools often write &nbsp; and the like,
                    # also in the NCX and the package document. FB2 converters copy them from HTML sources too.
                    try:
                        converted = _xhtml_numeric_entities(converted)
                    except UnicodeDecodeError:
                        raise exc from None
                if converted == data:
                    raise
                data = converted
    except etree.XMLSyntaxError as exc:
        if name is None:
            raise
        raise ValueError(f"Не удалось разобрать файл {name} внутри EPUB: {xml_error(exc)}.") from exc
    entities = {node.name for node in tree.iter() if isinstance(node, etree._Entity)}
    if entities and (xhtml or name is not None or html_entities) and entities <= name2codepoint.keys():
        # With an external DOCTYPE, such as the standard NCX one, libxml2 keeps &nbsp; as a node instead of failing.
        try:
            converted = _xhtml_numeric_entities(data)
        except UnicodeDecodeError:
            converted = data
        if converted != data:
            try:
                tree = parse(converted)
            except etree.XMLSyntaxError as exc:
                raise ValueError(f"Не удалось разобрать файл {name or 'XHTML'} внутри EPUB: {xml_error(exc)}.") from exc
    if any(isinstance(node, etree._Entity) for node in tree.iter()):
        raise ValueError("Встроенные XML-сущности в книге не поддерживаются.")
    return tree


def _serialize(tree: etree._ElementTree, *, xhtml: bool = False) -> bytes:
    # The output is always UTF-8, so a declared legacy charset such as GB2312 would mislead HTML readers.
    for meta in tree.iter("{*}meta"):
        if meta.get("charset") is not None:
            meta.set("charset", "utf-8")
        if meta.get("http-equiv", "").strip().casefold() == "content-type" and meta.get("content") is not None:
            meta.set("content", HTML_CHARSET.sub(r"\g<1>utf-8", meta.get("content")))
    if xhtml:
        # Readers that parse chapters as HTML take <a/> or <script/> for an unclosed start tag.
        # Some packers leave out the XHTML namespace; their elements are HTML all the same.
        plain = etree.QName(tree.getroot()).namespace is None
        for node in tree.iter(XHTML + "*", *(("{}*",) if plain else ())):
            if node.text is None and not len(node) and etree.QName(node).localname not in XHTML_EMPTY_OUTPUT:
                node.text = ""
        for ruby in list(tree.iter("{*}ruby")):
            if next(ruby.iter("{*}rt", "{*}rtc"), None) is None:
                # Without the pinyin above it a <ruby> is not valid, and some readers leave a gap in its place.
                for node in (ruby, *ruby.iter("{*}rb")):
                    node.tag = etree.QName(etree.QName(node).namespace, "span").text
    data = etree.tostring(tree, encoding="UTF-8", xml_declaration=True)
    if xhtml:
        # lxml writes ">" as "&gt;", which a reader that parses the page as HTML keeps literally in CSS and scripts,
        # so "div > p" would stop matching. A bare ">" is valid XML text except after "]]".
        data = STYLE_OR_SCRIPT.sub(_unescaped_greater, data)
        # A rewritten style sheet loses the /*<![CDATA[*/ … /*]]>*/ comments that hide the markers from HTML readers.
        # Moving the comment marks outside the section keeps the same XML text and restores them.
        data = CDATA_STYLE.sub(rb"\1\2/*<![CDATA[*/\3/*]]>*/\4\5", data)
    return data


STYLE_OR_SCRIPT = re.compile(rb"(<(?:[\w.-]+:)?(style|script)\b[^>]*>)(.*?)(</(?:[\w.-]+:)?\2>)", re.DOTALL)
CDATA_SECTION = re.compile(rb"(<!\[CDATA\[.*?\]\]>)", re.DOTALL)


def _unescaped_greater(match: re.Match) -> bytes:
    pieces = CDATA_SECTION.split(match[3])
    body = b"".join(piece if index % 2 else re.sub(rb"(?<!\]\])&gt;", b">", piece)
                    for index, piece in enumerate(pieces))
    return match[1] + body + match[4]


def _name(node: etree._Element) -> str:
    return etree.QName(node).localname if isinstance(node.tag, str) else ""


def _element_title(node: etree._Element | None) -> str:
    """A title on one line. A line break or a paragraph inside it becomes a space: 第一章 风起云涌, not 第一章风起云涌."""
    if node is None:
        return ""
    parts: list[str] = []

    def walk(element: etree._Element) -> None:
        if isinstance(element.tag, str):
            apart = element is not node and (_name(element) in TITLE_BREAKS)
            if apart:
                parts.append(" ")
            parts.append(element.text or "")
            for child in element:
                walk(child)
            if apart:
                parts.append(" ")
        if element is not node:
            parts.append(element.tail or "")

    walk(node)
    return " ".join("".join(parts).split())[:180]


def _epub_navigation(node: etree._Element) -> bool:
    return _name(node) == "nav" and bool(node.get(EPUB_TYPE))


CHINESE_LANGUAGES = frozenset(("zh", "cmn", "zho", "chi", "cn", "yue", "hak", "nan", "wuu"))


def _chinese_language(value: str) -> bool:
    # Accept the common misspellings "cn" and "zh_TW" as well as BCP 47 tags. Pinyin (zh-Latn-pinyin) is Chinese
    # written in Latin letters, which stay as they are in the translation.
    parts = value.strip().lower().replace("_", "-").split("-")
    return parts[0] in CHINESE_LANGUAGES and "latn" not in parts[1:]


# A whole book tagged "unknown" or "several languages" is Russian once translated.
UNDETERMINED_LANGUAGES = {"", "und", "mul", "zxx"}


def _undetermined_language(value: str) -> bool:
    return value.strip().lower() in UNDETERMINED_LANGUAGES


def _language(node: etree._Element, *, whole_book: bool = False) -> bool:
    changed = False
    for key in (XML_LANG, "lang"):
        value = node.get(key)
        if value is None:
            continue
        if _chinese_language(value) or whole_book and _undetermined_language(value):
            node.set(key, "ru")
            changed = True
    return changed


def _language_meta(root: etree._Element) -> bool:
    """A page without lang takes its language from Content-Language, so a Chinese one there becomes Russian too."""
    changed = False
    for meta in root.iter("{*}meta"):
        kind = (meta.get("http-equiv") or meta.get("name") or "").strip().casefold()
        if kind in {"content-language", "language"} and _chinese_language(meta.get("content", "")):
            meta.set("content", "ru")
            changed = True
    return changed


def _xml_units(roots: Iterable[etree._Element], *, xhtml: bool = False,
               positions: dict[etree._Element, int] | None = None, position_offset: int = 0,
               ends: dict[etree._Element, int] | None = None,
               excluded: set[etree._Element] | None = None) -> list[Unit]:
    units: list[Unit] = []
    slots: list[tuple[etree._Element, str]] = []
    deferred: list[etree._Element | Unit] = []
    # The elements whose paragraphs are parted by <br/> alone.
    parted: set[etree._Element] = set()
    skipped = XML_EMPTY | XHTML_OPAQUE | XHTML_VOID if xhtml else XML_EMPTY
    blocks = XHTML_BLOCKS if xhtml else FB2_BLOCKS

    def flush() -> None:
        texts = [_NO_WIDTH.sub("", getattr(node, field) or "") for node, field in slots]
        natural_text = "".join(texts)
        if HAN.search(natural_text):
            # A place with no text needs no mark: a paragraph that stands in a <span> of its own is sent as plain words,
            # and what stands at its ends, like a picture or an indent, stays there by itself.
            filled = [index for index, text in enumerate(texts) if text.strip()]
            kept = [index for index in range(filled[0], filled[-1] + 1) if texts[index]]
            values = [texts[index] for index in kept]
            places = [slots[index] for index in kept]
            # Distinct boundaries keep the positions of inline tags and links stable.
            reserved = set(ANCHOR.findall(natural_text))
            anchors: list[str] = []
            index = 1
            while len(anchors) < len(values) - 1:
                marker = f"⟦A{index}⟧"
                if marker not in reserved:
                    anchors.append(marker)
                index += 1
            source = values[0] + "".join(
                anchor + value for anchor, value in zip(anchors, values[1:])
            )
            link_labels = []
            positioned_labels = []
            # The Chinese outside the links: a line of the contents has none, a paragraph with a footnote does.
            only_links = True
            earlier = [None, *anchors]
            later = [*anchors, None]
            for (node, field), value, first, last in zip(places, values, earlier, later):
                owner = node if field == "text" else node.getparent()
                if value.strip() and owner is not None:
                    elements = (owner, *owner.iterancestors())
                    if any(_name(element) == "a" for element in elements):
                        link_labels.append((first, last))
                    elif HAN.search(value):
                        only_links = False
                    if any(element.tag == SVG + "tspan" and SVG_TEXT_POSITION.intersection(element.attrib)
                           for element in elements):
                        positioned_labels.append((first, last))
            indent = source[:len(source) - len(source.lstrip())]
            ending = source[len(source.rstrip()):]

            def replace(
                text: str, targets=tuple(places), markers=tuple(anchors), indent=indent, ending=ending
            ) -> None:
                text = indent + text + ending
                for (node, field), marker in zip(targets, markers):
                    before, _, text = text.partition(marker)
                    setattr(node, field, before)
                node, field = targets[-1]
                setattr(node, field, text)

            line_breaks = frozenset(
                marker for marker, before, after in zip(anchors, kept, kept[1:])
                if xhtml and any(field == "tail" and _name(node) == "br" for node, field in slots[before + 1:after + 1])
            )
            holder = slots[0][0] if slots[0][1] == "text" else slots[0][0].getparent()
            show: Callable[[], None] | None = None
            if not only_links and holder in parted:
                show = partial(_show_original_line, *slots[-1], ANCHOR.sub("", source).strip())
            elif slots[0][1] == "text" and _bilingual_paragraph(slots[0][0]) and not only_links:
                show = partial(_show_original, slots[0][0], xhtml)
            units.append(Unit(source.strip(), replace, tuple(link_labels), line_breaks, frozenset(anchors), tuple(positioned_labels), show))
        slots.clear()
        for content in deferred:
            if isinstance(content, Unit):
                units.append(content)
            else:
                units.extend(_svg_units(content, positions, position_offset + len(units)))
        deferred.clear()

    def visit(node: etree._Element) -> None:
        if excluded and node in excluded:
            if _name(node) in blocks:
                flush()
            return
        inline = xhtml and (_name(node) in XHTML_INLINE or node.tag == SVG + "svg")
        if positions is not None and node in positions:
            # An inline target, such as <a id="c2"/> at the start of a line, leaves the block's units as they are
            # without chapters, so a chapter or parallel run sends the same text; the chapter starts with the
            # block that holds the target.
            if not inline:
                flush()
            positions[node] = position_offset + len(units)
        if xhtml and node.tag == SVG + "svg":
            # Keep the surrounding XHTML paragraph intact; the drawing's labels follow it, with or without chapters.
            deferred.append(node)
            return
        name = _name(node)
        if not name:
            return
        if xhtml and name not in XHTML_OPAQUE or not xhtml and name == "image":
            # FB2 allows alt and title on <image> too.
            attributes = (("alt", "title") if not xhtml else ("alt", "title", "aria-label") if name in {"img", "area"}
                          else ("title", "aria-label"))
            for attribute in attributes:
                value = node.get(attribute, "").strip()
                if HAN.search(value):
                    _language(node)
                    deferred.append(Unit(value, partial(node.set, attribute)))
        if name in skipped:
            if xhtml and name == "hr":
                # A rule between two lines of a <div> parts them, as a paragraph break would.
                flush()
            return
        _language(node)
        if xhtml and name == "li" and any(
            _epub_navigation(parent) for parent in node.iterancestors()
        ):
            # EPUB navigation permits a label element and a nested list. Many books still put a bare group
            # label such as 第一卷 in the item, so free text becomes a unit of its own beside the links.
            flush()
            if HAN.search(node.text or ""):
                slots.append((node, "text"))
                flush()
            for child in node:
                visit(child)
                flush()
                if HAN.search(child.tail or ""):
                    slots.append((child, "tail"))
                    flush()
            return
        is_block = name in blocks or node.tag == SVG + "desc"
        if is_block:
            flush()
        breaks = _paragraph_breaks(node) if xhtml else ()
        if breaks:
            parted.add(node)
        slots.append((node, "text"))
        for child in node:
            visit(child)
            if child in breaks:
                flush()
            slots.append((child, "tail"))
        if is_block:
            flush()
            if ends is not None and node in ends:
                ends[node] = position_offset + len(units)

    for root in roots:
        visit(root)
        flush()
    return units


_PARTED = frozenset(("p", "div", "body", "section", "article", "main", "blockquote", "td"))
_INDENTED = re.compile(r"\s*(?:\u3000{2}|[\u00a0\u3000]{4})")
_LINE_END = re.compile(r"[。！？!?…”」』）)]\s*$")


def _paragraph_breaks(node: etree._Element) -> set[etree._Element]:
    """The <br/> of the element that part paragraphs: two in a row, before an indent, or in a page that has nothing else.

    A book made from web pages often keeps a whole chapter in one <div>. As one block it would be translated and checked
    all at once. The lines of a poem or an address stay together.
    """
    parent = node.getparent()
    if _name(node) in ("span", "font") and parent is not None and _name(parent) in _PARTED:
        # The whole text of the page in one <span> of its <div>.
        if len(parent) > 1 or (parent.text or "").strip() or (node.tail or "").strip():
            return set()
    elif _name(node) not in _PARTED:
        return set()
    children = list(node)
    lines = [child for child in children if _name(child) == "br"]
    if not lines:
        return set()
    found = set()
    for child, following in zip(children, [*children[1:], None]):
        if _name(child) != "br":
            continue
        if _INDENTED.match(child.tail or ""):
            found.add(child)
        if following is not None and _name(following) == "br" and not (child.tail or "").strip():
            found.update((child, following))
    if len(lines) >= 3:
        texts, current = [], node.text or ""
        for child in children:
            if _name(child) == "br":
                texts.append(current)
                current = child.tail or ""
            elif _name(child) in XHTML_BLOCKS:
                return found
            else:
                current += "".join(child.itertext()) + (child.tail or "")
        texts = [text for text in [*texts, current] if HAN.search(text)]
        if len(texts) >= 4 and sum(_LINE_END.search(text) is not None for text in texts) * 5 >= len(texts) * 4 \
                and sum(len(HAN.findall(text)) for text in texts) >= len(texts) * 15:
            found.update(lines)
    return found


def _bilingual_paragraph(node: etree._Element) -> bool:
    """A paragraph of the text with nothing but space after it; a line of an FB2 title is a heading."""
    parent = node.getparent()
    return _name(node) == "p" and not (node.tail or "").strip() and parent is not None and _name(parent) != "title"


def _show_original(paragraph: etree._Element, xhtml: bool) -> None:
    """Put a copy of the Chinese paragraph after it: words alone, since a link or a picture is there already."""
    original = copy.deepcopy(paragraph)
    original.tail = None
    for element in list(original.iter()):
        if element is not original and (_name(element) in _PICTURES or _name(element) == "a"
                                        and not HAN.search("".join(element.itertext()))):
            # The mark of a footnote, [1], goes with its link.
            _remove_keeping_tail(element)
        for name in ("id", XML_ID, EPUB_TYPE):
            element.attrib.pop(name, None)
    etree.strip_tags(original, "{*}a")
    original.set(XML_LANG, "zh")
    if xhtml:
        original.set("lang", "zh")
        original.set("style", f"{original.get('style', '').rstrip('; ')}; opacity: 0.65".lstrip("; "))
    # What followed the paragraph in the file now follows its original.
    paragraph.addnext(original)


def _show_original_line(node: etree._Element, field: str, original: str) -> None:
    """Put the Chinese after a paragraph that ends with this text and that only <br/> parts from the next one."""
    parent, place = (node, 0) if field == "text" else (node.getparent(), node.getparent().index(node) + 1)
    line = etree.Element(XHTML + "span", {XML_LANG: "zh", "lang": "zh", "style": "opacity: 0.65"})
    line.text = original
    parent.insert(place, etree.Element(XHTML + "br"))
    parent.insert(place + 1, line)


_PICTURES = frozenset(("img", "svg", "image", "picture", "audio", "video", "object", "br"))


def _svg_units(root: etree._Element, positions: dict[etree._Element, int] | None = None,
               position_offset: int = 0) -> list[Unit]:
    prefix = SVG if root.tag == SVG + "svg" else ""
    labels = {prefix + name for name in ("title", "desc", "text")}
    # A foreignObject holds ordinary XHTML, such as the heading on a title page drawn as a picture.
    foreign = prefix + "foreignObject"
    _language(root)
    units: list[Unit] = []

    def visit(node: etree._Element) -> None:
        if positions is not None and node in positions:
            positions[node] = position_offset + len(units)
        if node.tag in labels:
            units.extend(_xml_units([node], positions=positions, position_offset=position_offset + len(units)))
            return
        if node.tag == foreign:
            units.extend(_xml_units(list(node), xhtml=True, positions=positions,
                                    position_offset=position_offset + len(units)))
            return
        for child in node:
            visit(child)

    visit(root)
    return units


def _read_limited(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Исходный {path.suffix.upper().lstrip('.')} превышает предел {limit // (1024 * 1024)} МиБ.")
    return data


@dataclass
class TxtDocument:
    lines: list[str]
    encoding: str
    digest: str | None
    # Another name that reads these bytes the same way, such as the big5 that was asked for when cp950 was used.
    # Maps written before the codec actually used was recorded carry that name.
    alias: str | None = None

    def map_content(self, anchors: dict[int, str]) -> str:
        return json.dumps({
            "version": 1, "source_sha256": self.digest, "encoding": self.encoding,
            "anchors": [{"line": line, "title": title} for line, title in sorted(anchors.items())],
        }, ensure_ascii=False, indent=2) + "\n"

    def load_map(self, path: Path) -> dict[int, str]:
        try:
            data = json.loads(_read_limited(path, MAX_TXT_BYTES).decode("utf-8-sig"))
        except UnicodeDecodeError:
            raise ValueError(f"Карта TXT {path} должна быть в кодировке UTF-8.") from None
        except json.JSONDecodeError as exc:
            raise ValueError(f"Карта TXT {path} {json_error(exc)}.") from None
        if not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1:
            raise ValueError(f"Версия карты TXT {path} не поддерживается.")
        recorded = data.get("encoding")
        if data.get("source_sha256") != self.digest or not (
                _same_text_codec(recorded, self.encoding)
                or self.alias is not None and _same_text_codec(recorded, self.alias)):
            raise StaleTxtMap(f"Карта TXT устарела: изменился исходник или кодировка. Файл карты: {path}.")
        anchors = {}
        entries = data.get("anchors")
        if not isinstance(entries, list):
            raise ValueError(f"В карте TXT {path} ожидается список anchors.")
        for number, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                raise ValueError(f"Граница {number} карты TXT {path} должна быть объектом с полями line и title.")
            line = entry.get("line")
            title = entry.get("title")
            if (type(line) is not int or not 1 <= line <= len(self.lines) or line in anchors
                    or not isinstance(title, str) or not title.strip() or title.splitlines() != [title]
                    or "\x00" in title or len(title) > 240):
                raise ValueError(f"Некорректная или повторная граница {number} карты TXT {path}: строка {line}.")
            anchors[line] = title.strip()
        return anchors


class StaleTxtMap(ValueError):
    """The TXT map was made for another version of the book or another encoding."""


def _private_use_share(text: str) -> float:
    letters = sum(1 for char in text if not char.isspace())
    private = sum(1 for char in text if "\ue000" <= char <= "\uf8ff")
    return private / letters if letters else 0.0


MAX_PRIVATE_USE_SHARE = 0.01


def _decode_legacy_chinese(data: bytes, utf8_error: UnicodeDecodeError) -> tuple[str, str]:
    # GB bytes also decode as Big5 into real but meaningless characters, so GB18030 wins whenever it reads cleanly.
    # Big5 bytes, in turn, are mostly valid GB18030 too, but decode into private-use characters.
    candidates: list[tuple[float, str, str]] = []
    for encoding in ("gb18030", "cp950", "big5hkscs"):
        try:
            content = data.decode(encoding)
        except UnicodeDecodeError as error:
            if not _cut_short(error, data):
                continue
            # A download cut short ends in half a character, as with UTF-8; only that character is lost.
            content = data[:error.start].decode(encoding)
        share = _private_use_share(content)
        if encoding == "gb18030" and share <= MAX_PRIVATE_USE_SHARE:
            return encoding, content
        candidates.append((share, encoding, content))
    if not candidates:
        damaged = _damaged_gb18030(data)
        if damaged is not None:
            position, count = damaged
            if count <= len(content := data.decode("gb18030", errors="replace")) // SOUND_FOR_EACH_LOST:
                return "gb18030", content
            raise ValueError(
                f"TXT похож на GB18030, но повреждён: недопустимые байты на позиции {position} "
                f"(повреждённых мест: {count}). Скачайте книгу заново или исправьте эти места."
            )
        raise ValueError(
            f"Не удалось определить кодировку TXT: это не UTF-8 (байт {utf8_error.start}), не GB18030 и не Big5. "
            "Укажите её параметром --encoding."
        )
    # Ties keep the earlier, more common encoding: cp950 before Big5-HKSCS.
    share, encoding, content = min(candidates, key=lambda candidate: candidate[0])
    if share > MAX_PRIVATE_USE_SHARE:
        raise ValueError(
            "Не удалось надёжно определить кодировку TXT: в GB18030 и Big5 текст содержит много служебных символов "
            f"(не меньше {share:.0%}). Укажите кодировку параметром --encoding, например --encoding=big5hkscs."
        )
    return encoding, content


# A book with a lost character here and there is read, and the reader is told; with more of them something is wrong.
SOUND_FOR_EACH_LOST = 1000


def _han_share(text: str) -> float:
    letters = sum(1 for character in text if not character.isspace())
    return len(HAN.findall(text)) / letters if letters else 0.0


def _utf16_without_mark(data: bytes) -> tuple[str, str] | None:
    """A UTF-16 text without its mark: its line ends show the order of the bytes. Other encodings have no zero bytes."""
    if b"\0" not in data[:4096]:
        return None
    for encoding, ending in (("utf-16-le", b"\n\0"), ("utf-16-be", b"\0\n")):
        if ending in data:
            with contextlib.suppress(UnicodeDecodeError):
                content = data[:len(data) - len(data) % 2].decode(encoding)
                if _han_share(content[:20_000]) > 0.5:
                    return encoding, content
    return None


def _misread(content: str) -> str:
    """The text of a file that was once read in a Western encoding and saved so: «ä»–èµ°» for 他走."""
    sample = content[:20_000]
    if HAN.search(sample) or sum(1 for character in sample if "\x80" <= character <= "\u2122") * 3 < len("".join(sample.split())):
        return content
    try:
        data = b"".join(bytes((ord(character),)) if ord(character) < 256 else character.encode("cp1252") for character in content)
    except UnicodeEncodeError:
        return content
    for encoding in ("utf-8", "gb18030"):
        with contextlib.suppress(UnicodeDecodeError):
            restored = data.decode(encoding)
            if _han_share(restored[:20_000]) > 0.5 and _private_use_share(restored[:20_000]) <= MAX_PRIVATE_USE_SHARE:
                return restored
    return content


def _mixed_lines(data: bytes) -> str | None:
    """The text of a file put together from parts in UTF-8 and in GB18030, or None when it is no such file."""
    lines, sure = [], [0, 0]
    for line in data.split(b"\n"):
        for place, encoding in enumerate(("utf-8", "gb18030")):
            try:
                text = line.decode(encoding)
            except UnicodeDecodeError:
                continue
            sure[place] += len(HAN.findall(text)) >= 4 and _han_share(text) > 0.5
            lines.append(text)
            break
        else:
            return None
    return "\n".join(lines) if min(sure) >= 3 else None


def _damaged_gb18030(data: bytes) -> tuple[int, int] | None:
    """The first bad byte and the number of bad places of a GB18030 text with a few damaged spots, or None."""
    text = data.decode("gb18030", errors="replace")
    count = text.count("\ufffd")
    if not count or count > max(3, len(text) // 2000) or _private_use_share(text) > MAX_PRIVATE_USE_SHARE:
        return None
    if not HAN.search(text):
        return None
    try:
        data.decode("gb18030")
    except UnicodeDecodeError as error:
        return error.start, count
    return None


# Both UTF-8 spellings drop a byte order mark here, and GB2312 and GBK files are read as GB18030.
_CODEC_FAMILIES = {"utf-8-sig": "utf-8", "gb2312": "gb18030", "gbk": "gb18030"}


def _same_text_codec(first: object, second: str) -> bool:
    """Whether two codec names read the same bytes into the same text, as read_txt_document applies them."""
    return isinstance(first, str) and _CODEC_FAMILIES.get(first, first) == _CODEC_FAMILIES.get(second, second)


def _codec_family(encoding: str) -> str:
    """One name for every spelling of an encoding that reads a book the same way, such as GBK and gbk."""
    try:
        name = text_codec(encoding)
    except ValueError:
        return encoding
    return _CODEC_FAMILIES.get(name, name)


def _cut_short(error: UnicodeDecodeError, data: bytes) -> bool:
    """Whether the bytes only end in half a character, as a download cut short does."""
    return error.end == len(data) and error.reason in {"unexpected end of data", "truncated data",
                                                       "incomplete multibyte sequence"}


def read_txt_document(path: Path, encoding: str | None = None, *, fingerprint: bool = True) -> TxtDocument:
    if path.suffix.lower() != ".txt" or not path.is_file():
        raise ValueError("Для карты нужен обычный файл TXT.")
    data = _read_limited(path, MAX_TXT_BYTES)
    if encoding:
        encoding = text_codec(encoding)
        # GB2312 and GBK files often contain characters only GB18030 has, and GB18030 reads both.
        codec = "gb18030" if encoding in {"gb2312", "gbk"} else encoding
        # Taiwanese files called Big5 often use the cp950 or HKSCS additions. Those are tried only when strict
        # Big5 fails, so a file that reads as Big5 keeps its text.
        fallbacks = ["cp950", "big5hkscs"] if codec == "big5" else []
        content = ""
        while True:
            try:
                content = data.decode(codec)
            except UnicodeDecodeError as exc:
                if _cut_short(exc, data):
                    content = data[:exc.start].decode(codec)
                elif fallbacks:
                    codec = fallbacks.pop(0)
                    continue
                else:
                    raise ValueError(decode_error(exc, encoding)) from None
            break
        alias = None
        if _CODEC_FAMILIES.get(codec, codec) != _CODEC_FAMILIES.get(encoding, encoding):
            # The map and inspect name the codec that read the book; the name asked for stays an alias.
            alias, encoding = encoding, codec
        if encoding in {"utf-8", "utf-16-le", "utf-16-be", "utf-32-le", "utf-32-be"} and content.startswith("\ufeff"):
            content = content.removeprefix("\ufeff")
            # With its mark the book reads as automatic detection reads it, so a map made either way fits.
            alias, encoding = encoding, {"utf-8": "utf-8-sig", "utf-16-le": "utf-16", "utf-16-be": "utf-16",
                                         "utf-32-le": "utf-32", "utf-32-be": "utf-32"}[encoding]
    else:
        alias = None
        if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
            encoding = "utf-32"
        elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            encoding = "utf-16"
        else:
            # Both decode the same; the name tells inspect and the TXT map whether the file has a mark.
            encoding = "utf-8-sig" if data.startswith(codecs.BOM_UTF8) else "utf-8"
        wide = _utf16_without_mark(data) if encoding == "utf-8" else None
        try:
            content = data.decode(encoding) if wide is None else wide[1]
            if wide is not None:
                encoding = wide[0]
            elif encoding.startswith("utf-8"):
                content = _misread(content)
        except UnicodeDecodeError as utf8_error:
            if _cut_short(utf8_error, data):
                # A download cut short ends in half a character; that character is lost either way.
                content = data[:utf8_error.start].decode(encoding)
            elif encoding not in ("utf-8-sig", "utf-8"):
                raise ValueError(
                    f"TXT начинается с метки {encoding.upper()}, но дальше повреждён: недопустимые байты на позиции "
                    f"{utf8_error.start}. Исправьте или заново скачайте файл."
                ) from None
            elif (mixed := _mixed_lines(data)) is not None:
                content = mixed
            elif not _mostly_not_utf8(data):
                # The rest of a broken character counts with it.
                content = re.sub("\ufffd+", "\ufffd", data.decode(encoding, errors="replace"))
                damaged = content.count("\ufffd")
                if damaged > len(content) // SOUND_FOR_EACH_LOST:
                    raise ValueError(
                        f"TXT похож на UTF-8, но повреждён: недопустимые байты на позиции {utf8_error.start} "
                        f"(повреждённых мест: {damaged}). Исправьте или заново скачайте файл, а если он не в UTF-8, "
                        "укажите кодировку параметром --encoding."
                    ) from None
            else:
                encoding, content = _decode_legacy_chinese(data, utf8_error)
    # Files joined with cat keep the byte order mark of each part at the start of its first line, where it
    # would hide a chapter heading.
    lines = [part for line in TXT_LINE.findall(_from_page(content)) for part in _paragraphs_of(line.removeprefix("\ufeff"))]
    return TxtDocument(_headings_apart(without_pages(lines)), encoding, hashlib.sha256(data).hexdigest() if fingerprint else None, alias)


# Lines end only at CR and LF. str.splitlines would also break at form feeds, U+2028 and other separators
# that some files carry inside a paragraph.
TXT_LINE = re.compile(r"[^\r\n]*(?:\r\n|[\r\n])|[^\r\n]+\Z")


# Characters that take no place. A site strews them over its text, so that 林\u200b凡 is no longer found as 林凡.
_NO_WIDTH = re.compile("[\u200b\u2060\ufeff\u00ad]|(?<=[\u3000-\u9fff])[\u200c\u200d]+|[\u200c\u200d]+(?=[\u3000-\u9fff])")
# What is left of a web page in a text saved from it.
_PAGE_TAG = re.compile(r"</?(?:br|p|div|h[1-6]|li|ul|span|font|strong|em|b|i|u|a|center)(?:\s[^<>\n]{0,300})?/?>", re.IGNORECASE)
_LINE_ENDS = re.compile(r"[ \t]{0,40}<(?:br\s*/?|/(?:p|div|h[1-6]|li|ul))\s*>[ \t]*(?:\r\n|[\r\n])?", re.IGNORECASE)
_LINE_OPENS = re.compile(r"(^|[\r\n])?([ \t]{0,40})<(?:p|div|h[1-6]|li|ul)(?:\s[^<>\n]{0,300})?>", re.IGNORECASE)
_PAGE_SIGN = re.compile(r"&(?:nbsp|[lr][ds]quo|hellip|mdash|ndash|middot|quot|amp|[lg]t|emsp|ensp|#[0-9]{2,6}|#x[0-9a-fA-F]{2,5});")
# Not the folder C:\\new.
_WRITTEN_BREAK = re.compile(r"(?:\\r)?\\n(?![A-Za-z])")
_LEFT = 3
# 他 走 了 很 久 ，天 黑 了: the letters of a PDF, one by one.
_SPACED = re.compile(r"(?<=[\u4e00-\u9fff，。、；：！？“”])[ \u00a0](?=[\u4e00-\u9fff，。、；：！？“”])")
_ALONE = re.compile(r"(?<=[ \u00a0])[\u4e00-\u9fff](?=[ \u00a0])")


def _from_page(content: str) -> str:
    """The text without the invisible characters, tags, &nbsp; and spaces that it keeps from a page or a program."""
    content = _NO_WIDTH.sub("", content)
    ending = "\r\n" if "\r\n" in content else "\n"
    if (alone := len(_ALONE.findall(content))) > 20 and alone * 2 > len(HAN.findall(content)):
        content = _SPACED.sub("", content)
    if "\\n" in content and (breaks := len(_WRITTEN_BREAK.findall(content))) >= _LEFT and breaks > content.count("\n") + content.count("\r"):
        content = _WRITTEN_BREAK.sub(lambda _: ending, content)
    if "<" in content and sum(1 for _ in zip(range(_LEFT), _PAGE_TAG.finditer(content))) == _LEFT:
        content = _LINE_ENDS.sub(ending, content)
        content = _LINE_OPENS.sub(lambda match: (ending if match[1] is None else match[1]) + match[2], content)
        content = _PAGE_TAG.sub("", content)
    if "&" in content and sum(1 for _ in zip(range(_LEFT), _PAGE_SIGN.finditer(content))) == _LEFT:
        content = _PAGE_SIGN.sub(lambda match: html.unescape(match[0]), content)
    return content


# A text copied from a page may have all its paragraphs in one line, each still with the indent it had: 他走了。　　她来了。
_INDENT_INSIDE = re.compile(r"(?<=\S)[ \t]*(?=(?:\u3000{2,}|[ \u00a0]{4,})[^\s\u3000])")
_RUN_TOGETHER, _INDENTS = 200, 3
_ONLY_NUMBER = re.compile(rf"\s*第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回卷部篇集]\s*")


def _paragraphs_of(line: str) -> list[str]:
    if len(line) < _RUN_TOGETHER or len(places := [match.end() for match in _INDENT_INSIDE.finditer(line)]) < _INDENTS:
        return [line]
    ending = line[len(line.rstrip("\r\n")):]
    parts, start = [], 0
    for place in places:
        # 第一章　　初见 is one heading.
        if _ONLY_NUMBER.fullmatch(line, start, place) is None:
            parts.append(line[start:place].rstrip() + (ending or "\n"))
            start = place
    return [*parts, line[start:]]


_HEADING_START = rf"第[ \t\u3000]*[{TXT_NUMBER}]+[ \t\u3000]*[章节節回]"
_WIDE_GAP = r"(?:\u3000{2,}|[ \u00a0]{4,})"
# 第一章 初见　　他走了很久。 · 第一章　　他走了很久。
_HEADING_FIRST = re.compile(rf"(\s*{_HEADING_START}(?:[ \t\u3000]*[^\s。！？!?…，“”][^。！？!?…“”\u3000]{{0,29}}?(?={_WIDE_GAP})|))(?={_WIDE_GAP}[^\s\u3000])")
# 他走了。　　第二章 离别 · 他走了。第二章 离别
_HEADING_LAST = re.compile(rf"(?<=[。！？!?…”])[ \t\u3000]*(?={_HEADING_START}[^。！？!?…，,“”]{{0,30}}\s*$)")
_HEADINGS_INSIDE = 3


def _headings_apart(lines: list[str]) -> list[str]:
    """Put a heading that shares its line with the story on a line of its own, where a book has it so again and again."""
    first = {index: match.end() for index, line in enumerate(lines) if "第" in line[:60] and (match := _HEADING_FIRST.match(line))
             and TXT_SENTENCE_END.search(line, match.end())}
    last = {index: match.start() for index, line in enumerate(lines) if "第" in line[-60:] and index not in first
            and (match := _HEADING_LAST.search(line, max(0, len(line) - 60)))}
    places = {**(first if len(first) >= _HEADINGS_INSIDE else {}), **(last if len(last) >= _HEADINGS_INSIDE else {})}
    if not places:
        return lines
    ending = next((line[len(line.rstrip("\r\n")):] for line in lines if line.endswith(("\r", "\n"))), "\n")
    return [part for index, line in enumerate(lines)
            for part in ((line[:places[index]].rstrip() + ending, line[places[index]:]) if index in places else (line,))]


def _short_heading(core: str) -> bool:
    return len(core) <= TXT_SHORT_HEADING and not TXT_SENTENCE_END.search(core)


# A title may end in an exclamation or a question: 第十章不要啊！ · 第三章你是谁？
TXT_TITLE_END = re.compile(r"[？！?!…]+$")
# A numbered heading may sit in brackets, 【第一章】, or after the word 正文 that opens the story, or after the volume
# names that Qidian gives by default and downloaders copy in: 正文卷, VIP卷.
# Sites also set headings off with marks: ☆、第一章 · ==第一章==
TXT_HEADING_PREFIX = re.compile(r"(?:[☆★◆◇■□●○※＊*=＝#—–\-~～]+[、\s]*)?(?:(?:正文|VIP)(?:卷|章[节節])?[\s:：]*|[【\[〔「『《〈(（]\s*)?")
TXT_CLAUSE_SEPARATORS = "，,、"


def _numbered_heading(core: str) -> re.Match | None:
    if prefix := TXT_HEADING_PREFIX.match(core):
        core = core[prefix.end():]
    if (match := TXT_HEADING.match(core)) is not None:
        # 第二节，是体育课。 is a sentence about a lesson: after a comma the line must still read as a heading.
        if core[match.end():match.end() + 1] in TXT_CLAUSE_SEPARATORS and not _short_heading(core):
            return None
        return match
    return TXT_BARE_HEADING.match(core) if _short_heading(TXT_TITLE_END.sub("", core)) else None


def txt_auto_title(line: str) -> str | None:
    # A zero-width space or a stray byte order mark is invisible and says nothing about the line.
    core = line.strip().strip("\u200b\ufeff").strip()
    if len(core) > 120:
        return None
    if _numbered_heading(core) or _short_heading(core) and (
            TXT_SPECIAL_HEADING.match(core) or TXT_LATIN_HEADING.match(core)):
        return core
    return None


# 1、初见 · 02 初见 · （三）初见 · 12: a heading only in a book that counts its chapters so from the first to the last.
_COUNTED_LINE = re.compile(r"(?:[☆★◆◇■□●○※＊*=＝#—–\-~～]+[、\s]*)?(?P<open>[（(【\[]?)\s*(?:(?P<digits>[0-9０-９]{1,4})|(?P<han>[〇零一二三四五六七八九十百千]{1,7}))"
                           r"(?P<mark>\s*[)）】\]、.．:：]|(?=\s)|$)(?![0-9０-９])")
# As much text as a chapter has at the very least, and as a book of few chapters may have in each.
_COUNTED_LEAST, _COUNTED_MOST = 150, 40_000


def _counted_titles(lines: list[str]) -> dict[int, str]:
    """The headings, by line from 1, of a book that numbers its chapters without 第…章: 1、初见, 2、离别 and so on."""
    styles: dict[tuple[bool, bool, str], list[tuple[int, int]]] = {}
    amounts, written = [], 0
    for index, line in enumerate(lines):
        amounts.append(written)
        core = line.strip()
        match = _COUNTED_LINE.match(core) if len(core) <= TXT_SHORT_HEADING else None
        if match is None or TXT_SENTENCE_END.search(TXT_TITLE_END.sub("", core)) or core[match.end():].strip()[:1] in tuple(TXT_CLAUSE_SEPARATORS):
            written += len(HAN.findall(line))
            continue
        style = match["han"] is None, bool(match["open"]), match["mark"].strip()
        styles.setdefault(style, []).append((index, int(match["digits"]) if match["digits"] else _integer(match["han"])))
        written += len(HAN.findall(line))

    def without_lists(places: list[tuple[int, int]]) -> list[tuple[int, int]]:
        """A list inside a chapter, 1、带刀 2、带水, stands line by line and has no text between."""
        kept: list[tuple[int, int]] = []
        run: list[tuple[int, int]] = []
        for place in [*places, (len(lines), -1)]:
            if run and place[1] == run[-1][1] + 1 and amounts[place[0]] - amounts[run[-1][0]] < _COUNTED_LEAST:
                run.append(place)
                continue
            if len(run) == 1 or run and run[0][1] != 1:
                kept += run
            run = [place]
        return kept

    def chain(places: list[tuple[int, int]]) -> list[int]:
        found: list[int] = []
        last = 0
        for position, (index, number) in enumerate(places):
            if found and amounts[index] - amounts[found[-1]] < _COUNTED_LEAST:
                continue
            if number == last + 1 or not found and number == 0:
                found.append(index)
                last = number
            elif number == 1 and last >= 3:
                # The next volume counts from one again.
                following = next((later for later, value in places[position + 1:] if value == 2), None)
                if following is not None and amounts[following] - amounts[index] >= _COUNTED_LEAST:
                    found.append(index)
                    last = 1
        return found

    best = max(map(chain, map(without_lists, styles.values())), key=len, default=[])
    if len(best) < 3 or written > len(best) * _COUNTED_MOST:
        return {}
    return {index + 1: lines[index].strip() for index in best}


def txt_auto_titles(lines: list[str]) -> dict[int, str]:
    """The headings of a TXT by line from 1."""
    titles = {index: title for index, line in enumerate(lines, 1) if (title := txt_auto_title(line)) is not None}
    if sum(_numbered_heading(title) is not None or TXT_LATIN_HEADING.match(title) is not None for title in titles.values()) < 2 \
            and (counted := _counted_titles(lines)):
        return dict(sorted({**counted, **titles}.items()))
    return titles if any(map(_numbered_heading, titles.values())) else _named_titles(lines) or titles


# 雪夜 第1章 初见 · 《雪夜》第1章 初见: the name of the book before every heading.
_NAMED_HEADING = re.compile(rf"([^\s，。！？“”][^，。！？“”]{{0,29}}?)[ \t\u3000_-]*{_HEADING_START}")


def _named_titles(lines: list[str]) -> dict[int, str]:
    found: dict[str, dict[int, str]] = {}
    for index, line in enumerate(lines, 1):
        core = line.strip()
        if "第" in core[:32] and (match := _NAMED_HEADING.match(core)) is not None and _short_heading(core):
            found.setdefault(match[1].strip(), {})[index] = core
    if not found:
        return {}
    best = max(found.values(), key=len)
    return best if len(best) >= 3 and len(best) * 5 >= 4 * sum(map(len, found.values())) else {}


def _counted_anchors(lines: list[str]) -> dict[int, str] | None:
    """The headings of a book that only counts its chapters; None where every heading is known by its own words."""
    titles = txt_auto_titles(lines)
    return titles if any(txt_auto_title(title) is None for title in titles.values()) else None


def txt_number_gaps(anchors: dict[int, str]) -> list[tuple[int, int, int]]:
    """Report jumps between recognizable headings of the same kind.

    Each kind keeps its own last number, so a volume line between chapters does not hide a missing chapter, and
    第一卷 第五章 is read as chapter five of volume one.
    """
    gaps = []
    last: dict[str, int] = {}
    for line, title in sorted(anchors.items()):
        for number, kind in _heading_numbers(title):
            if kind in last and number > last[kind] + 1:
                gaps.append((line, last[kind], number))
            last[kind] = number
    return gaps


def _heading_numbers(title: str) -> Iterator[tuple[int, str]]:
    """第一卷 第五章 has the numbers 1 and 5, each with its kind, 卷 and 章."""
    core = title.strip()
    for _ in range(4):
        match = _numbered_heading(core)
        if match is None:
            return
        digits, kind = match.groups()
        yield _integer(digits.translate(str.maketrans("兩貳參陸", "两贰叁陆"))), kind.replace("節", "节")
        core = core[match.end():].lstrip(TXT_SEPARATOR_CHARACTERS)


# A chapter that stands this many headings away from its place is misplaced, not missing.
MISPLACED_NEAR = 10


def chapter_breaks_in_numbers(book: Book) -> tuple[list[tuple[str, str]], bool]:
    """The places where 第12章 is followed by 第14章, and whether some of the numbers between are nowhere near.

    A book that does not number its chapters one after another has such places everywhere and gives none.
    """
    sections = [units for index, units in enumerate(book.sections)
                if not book.narrative_sections or index in book.narrative_sections]
    titles = [title for units in sections for unit in units
              if (title := txt_auto_title(unit.visible_text(unit.source))) is not None]
    numbered: dict[str, list[int]] = {}
    for title in titles:
        for number, kind in _heading_numbers(title):
            numbered.setdefault(kind, []).append(number)
    places, missing, steps = [], False, 0
    for kind, numbers in numbered.items():
        steps += len(numbers)
        for index in range(1, len(numbers)):
            before, after = numbers[index - 1], numbers[index]
            if after > before + 1:
                places.append((f"第{before}{kind}", f"第{after}{kind}"))
                near = set(numbers[max(0, index - MISPLACED_NEAR):index + MISPLACED_NEAR])
                missing = missing or not near.issuperset(range(before + 1, min(after, before + 2 * MISPLACED_NEAR + 2)))
    return (places, missing) if len(places) <= max(3, steps // 10) else ([], False)


def _txt_catalog(count: int, starts: dict[tuple[int, int], str], manual: bool) -> tuple[Chapter, ...]:
    if manual and count and not starts:
        return (Chapter("Начало книги", ((0, 0, count),)),)
    return _chapter_catalog([(0, 0, count)], starts)


# Lines that download sites and serial platforms add around a story. Each pattern has to cover the whole line, and
# the line must be short, so a sentence of the story that mentions a site stays.
_SITE_ADDRESS = r"(?:https?://|www[.．。])\S+|[A-Za-z0-9-]+[.．。](?:com|net|org|cc|info|xyz|la|tw|cn|me)\b"
# (www.biquge.com) · 【笔趣阁www.biquge.com】 · （本章未完，请翻页） · w w w . b i q u . c o m
_SITE_NOTE = (rf"[（(【\[][^（()）【】\[\]。“”]{{0,16}}(?:{_SITE_ADDRESS.replace(chr(92) + 'S+', '[A-Za-z0-9./-]+')})[^（()）【】\[\]“”]{{0,16}}[)）】\]]"
              r"|[（(【\[]\s*本章未完[^（()）【】\[\]“”]{0,20}[)）】\]]"
              r"|w {1,3}w {1,3}w {0,3}[.．。](?: {0,3}[a-z0-9]){2,24} {0,3}[.．。] {0,3}(?:c {0,3}o {0,3}m|n {0,3}e {0,3}t|o {0,3}r {0,3}g|c {0,3}c|l {0,3}a)(?![A-Za-z])")
TXT_SITE_LINE = re.compile("|".join((
    r"[（(【\[]?\s*本章(?:完|完结|完結)\s*[)）】\]]?",
    r"[（(【\[]?\s*(?:本章)?未完待[续續]\S{0,10}?\s*[)）】\]]?",
    r"[（(【\[]?\s*本章未完，?(?:请|請)?点击下一[页頁]\S{0,12}?\s*[)）】\]]?",
    rf"(?:{_SITE_ADDRESS})", _SITE_NOTE,
    rf"(?=.*(?:{_SITE_ADDRESS}))(?=.*(?:小[说說]|[阅閱][读讀]|下[载載]|首[发發]|更新|最新|域名|网址|網址|书友|書友|[访訪][问問]|收藏)).*",
    r"(?:天才)?一秒[钟鐘]?[记記]住.*", r"[请請][记記]住本(?:站|书|書).*", r"手机(?:用户|用戶|版|阅读|閱讀).{0,12}(?:访问|訪問|浏览|瀏覽|阅读|閱讀).*",
    r"[（(【\[]?\s*(?:PS|ps|Ps)?[:：.。\s]*(?:求|跪求|继续求|繼續求)(?:月票|推荐票?(?!信)|推薦票?(?!信)|收藏|订阅|訂閱|打赏|打賞)[^。]{0,24}[。！!~～)）】\]]*",
    # The author's words to the readers of a serial.
    r"[（(【\[]?\s*(?:PS|ps|Ps|P\.S)[\d]*\s*[:：.。，,\s]\s*(?=.*(?:更|票|[订訂][阅閱]|收藏|[请請]假|新[书書]|[打赏賞]{2}|作者|[书書]友|本[书書]|感[谢謝])).*",
    r"[（(【\[]?\s*作者(?:有[话話](?:要)?[说說]|的[话話]|[说說])\s*[:：].*",
    r"[（(【\[]?\s*感[谢謝].{0,30}(?:打[赏賞]|月票|推[荐薦]票|[订訂][阅閱]|(?:[书書]友|[读讀]者)[^。，]{0,8}支持).{0,12}", r"[（(【\[]\s*感[谢謝].{0,16}支持.{0,4}[)）】\]]",
    r"[（(【\[]\s*(?:今[日天])?第[一二三四五六七八九十0-9]{1,3}更(?![夫天鼓梆时時]).{0,16}[)）】\]]", r"第[一二三四五六七八九十0-9]{1,3}更(?:送到|送上|奉上|到了|来了|來了|[，,]\s*求).{0,20}",
    r"[（(【\[]?\s*(?:今[日天]|明[日天]|今晚)(?:[还還][有是])?(?:恢[复復].?.?更|[两兩1-6]更|[请請]假一天|[请請]假).{0,16}",
    r"新[书書](?:《.{1,20}》)?(?:已)?(?:上[传傳]|[发發][布佈]|[开開][张張坑]|上架)[，,。！!].{0,24}(?:收藏|支持|推[荐薦]|月票|[订訂][阅閱]).{0,8}",
    # What the pages of a site say around the text.
    r"[\[【(（]?\s*(?:加入[书書][签籤架]|收藏本(?:章[节節]|[书書]|[页頁])|投推[荐薦]票|(?:TXT|txt|全文|小[说說]).{0,4}下[载載]|返回(?:目[录錄]|[书書][页頁]))\s*[\]】)）]?",
    r"(?=.*[上下]一[章页頁])(?:上一[章页頁]|返回目[录錄]|目[录錄]|下一[章页頁]|章[节節](?:目[录錄]|列表)|返回[书書][页頁]|加入[书書][签籤]|[\s←→|/·>]){3,}",
    r"[→>\s]*[点點][击擊]下一[页頁][继繼][续續][阅閱][读讀].{0,6}",
    r"(?:温馨提示|溫馨提示|小[说說][网網]友[请請]提示)\s*[:：].*(?:翻[页頁]|[阅閱][读讀]|收藏|休息|刷新).*",
    r"(?:内容|內容|章[节節])更新[后後].{0,6}(?:刷新|[获獲]取).*", r"章[节節][错錯][误誤].{0,6}[点點举舉报報].*",
    r"(?:您|你)可以在百度.{0,4}搜索.*(?:[阁閣]|最新|章[节節]|小[说說]).*", r"亲[,，]点[击進进].{0,30}好[评評].*", r"手机阅读更方便.*", r"本站所有小[说說].*",
    r"(?:本[书書]|本文|本小[说說])(?:由|[来來]自).{0,20}(?:首[发發]|整理|提供|[发發][布佈]|中文[网網]|文[学學]城).{0,16}",
    r"推[荐薦]([阅閱][读讀]\s*[:：]|(?:一本|一部)(?:好[书書]|新[书書]|朋友的).{0,6}《).*",
    r"(?:本章)?字[数數]\s*[:：]\s*[0-9]+字?", r"更新[时時][间間]\s*[:：]\s*[0-9][0-9:：\s./年月日-]*",
)))
TXT_SITE_LINE_LENGTH = 80


def site_line(line: str) -> bool:
    """本章完, 求月票！ or the address of a download site: a line that is no part of the story."""
    text = line.strip()
    return 0 < len(text) <= TXT_SITE_LINE_LENGTH and TXT_SITE_LINE.fullmatch(text) is not None


TXT_PARAGRAPH_END = "。！？!?…”」』\"'）)》】～~：:"
TXT_INDENT = ("　", "  ", "\t")


@dataclass(frozen=True)
class _Wrap:
    """The width at which the lines of a text were cut, by the measure that shows it."""

    measure: Callable[[str], float]
    width: float
    # Paragraphs open with an indent or stand between empty lines, so a full line goes on whatever it ends with.
    marked: bool

    def full(self, line: str) -> bool:
        return self.measure(line) >= self.width - 2


def _columns(line: str) -> float:
    """The width on the screen, where a Latin letter or a digit takes half of a Chinese character."""
    line = line.rstrip()
    narrow = sum(1 for character in line if character < "\u0300") if not line.isascii() else len(line)
    return len(line) - narrow / 2


def _hard_wrap(lines: list[str]) -> _Wrap | None:
    """How a text was wrapped at a fixed length, as in many old web novels, or None for one line to a paragraph."""
    told = [line for line in lines if HAN.search(line)]
    if len(told) < 20:
        return None
    measures: tuple[Callable[[str], float], ...] = (lambda line: len(line.strip()), lambda line: len(line.rstrip()), _columns)
    found: list[tuple[int, float, Callable[[str], float]]] = []
    for place, measure in enumerate(measures):
        lengths = [measure(line) for line in told]
        counts = Counter(length for length in lengths if length >= 10)
        if not counts:
            continue
        # Most lines are full.
        width = max(counts, key=lambda length: (counts[length], length))
        full = [line for line, length in zip(told, lengths) if width - 2 <= length <= width + 1]
        cut = sum(1 for line in full if not line.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
        if place == 0 and 16 <= width <= 80 and len(full) >= 0.5 * len(lengths) and cut >= 0.5 * len(full):
            found.append((counts[width], width, measure))
            continue
        # Or many lines are as long as the longest one and stop in the middle of a sentence. In a text with a line
        # to a paragraph the longest lines are few, of all lengths, and end with a full stop.
        longest = sorted(lengths)[-1 - len(lengths) // 100]
        near = [length for length in counts if longest - 2 <= length <= longest]
        if not near:
            continue
        width = max(near, key=lambda length: (counts[length], length))
        full = [line for line, length in zip(told, lengths) if width - 1 <= length <= width + 1]
        cut = sum(1 for line in full if not line.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
        shorter = sum(1 for length in lengths if width - 12 <= length < width - 2) / 10
        if 16 <= width <= 80 and len(full) >= max(8, 0.05 * len(lengths)) and cut >= 0.6 * len(full) and counts[width] >= 3 * shorter:
            found.append((counts[width], width, measure))
    if not found:
        return None
    _, width, measure = max(found, key=lambda option: option[0])
    wrap = _Wrap(measure, width, False)
    # What follows a line that is not full begins a paragraph.
    begun = [(before, line) for before, line in zip(lines, lines[1:]) if HAN.search(line) and before.strip() and not wrap.full(before)]
    parted = sum(1 for before, line in zip(lines, lines[1:]) if HAN.search(line) and not before.strip())
    marked = [line.startswith(TXT_INDENT) for _, line in begun]
    return _Wrap(measure, width, len(marked) >= 5 and sum(marked) >= 0.9 * len(marked) or parted >= 10 and parted >= 10 * len(begun))


_ONLY_MARKS = re.compile(r"[。！？!?…”」』）)，、；：—]+")


def _txt_segments(lines: list[str], anchors: dict[int, str] | None) -> dict[int, int]:
    """Map the first line of each translatable paragraph to the line after its end.

    Usually a paragraph is one line. In a hard-wrapped text a full-width line without closing punctuation
    continues on the next unindented line, so the model gets whole sentences.
    """
    wrap = _hard_wrap(lines)
    segments: dict[int, int] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if not HAN.search(line):
            index += 1
            continue
        start = index
        index += 1
        if wrap is not None and txt_auto_title(line) is None:
            before = line
            while (index < len(lines) and wrap.full(before) and (wrap.marked or not before.rstrip().endswith(tuple(TXT_PARAGRAPH_END)))
                   and (following := lines[index]).strip() and (HAN.search(following) or _ONLY_MARKS.fullmatch(following.strip()))
                   and not following.startswith(TXT_INDENT)
                   and (txt_auto_title(following) is None or _clause_heading(following))
                   and (anchors is None or index + 1 not in anchors)):
                before = following
                index += 1
        segments[start] = index
    return segments


def _clause_heading(line: str) -> bool:
    """第三章，里面记载着…: after a wrapped line this is the sentence going on, not a heading."""
    core = line.strip()
    if prefix := TXT_HEADING_PREFIX.match(core):
        core = core[prefix.end():]
    match = TXT_HEADING.match(core)
    return match is not None and core[match.end():match.end() + 1] in TXT_CLAUSE_SEPARATORS


def _txt_join(parts: list[str]) -> str:
    text = parts[0]
    for part in parts[1:]:
        # Latin words broken at the line end need a space back; Chinese text runs on without one.
        # A number broken at the line end, 20 and 23, is one number: 2023.
        text += (" " if text[-1:].isascii() and text[-1:].isalnum() and part[:1].isascii() and part[:1].isalnum()
                 and not (text[-1:].isdigit() and part[:1].isdigit()) else "") + part
    return text


def _txt_titles(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None):
    """Yield (unit position, title) for chapter starts; map anchors may sit on lines without Chinese text.

    Without a map, a Latin or Cyrillic heading such as Chapter 1 counts too, and a heading line followed straight
    by another, such as a repeated title or 第一卷 before 第一章, opens one chapter rather than one per line.
    """
    count = 0
    pending: tuple[int, str] | None = None
    heading_only = False
    inside = 0
    for index, line in enumerate(lines):
        if index in segments:
            inside = segments[index]
        elif index < inside:
            # A line that a hard-wrapped paragraph took in is part of that paragraph.
            continue
        title = anchors.get(index + 1) if anchors is not None else txt_auto_title(line)
        if title is not None:
            if anchors is None and pending is not None and heading_only and count == pending[0] + 1:
                # The previous chapter would hold its heading alone.
                first = pending[1]
                pending = (pending[0], first if title == first else f"{first} · {title}")
            else:
                if pending is not None:
                    yield pending
                pending = (count, title)
            heading_only = index in segments
        elif index in segments:
            heading_only = False
        if index in segments:
            count += 1
    if pending is not None:
        yield pending


def _txt_headings(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None) -> dict[int, tuple[int, str]]:
    """The heading lines with their levels, 1 for the outermost, and the titles given by the user's map.

    Volumes have level 1 and chapters 2, or 2 and 3 in a book whose parts are divided into volumes.
    """
    found: dict[int, tuple[str, str]] = {}
    inside = 0
    for index, line in enumerate(lines):
        if index in segments:
            inside = segments[index]
        elif index < inside:
            continue
        if anchors is None:
            if txt_auto_title(line) is not None:
                found[index] = _volume_kind(line), ""
        elif (title := anchors.get(index + 1)) is not None:
            place = next((later for later in range(index, len(lines)) if lines[later].strip()), None)
            if place is not None:
                own = txt_auto_title(lines[place]) is not None or HAN.search(title) is not None
                found[place] = _volume_kind(lines[place]), "" if own else title
    kinds = [found[place][0] for place in sorted(found)]
    outer = _outer_kind(kinds)
    levels = {outer: 1, "": 3 if outer else 2}
    return {place: (levels.get(kind, 2 if outer else 1), title) for place, (kind, title) in found.items()}


def _volume_kind(line: str) -> str:
    """部 for 第一部, 卷 for 第二卷 and 上卷, and nothing for a chapter."""
    match = TXT_VOLUME.match(line.strip())
    return next((character for character in reversed(match[0]) if character in "卷部集篇"), "") if match else ""


def _outer_kind(kinds: list[str]) -> str:
    """部 in a book where 第一部 opens with 第一卷. ``kinds`` lists its headings in order, nothing for a chapter."""
    volumes = [kind for kind in kinds if kind]
    if len(set(volumes)) != 2:
        return ""
    outer = volumes[0]
    inner = next(kind for kind in volumes if kind != outer)
    before = kinds[kinds.index(inner) - 1]
    return outer if before == outer and volumes.count(outer) <= volumes.count(inner) else ""


def read_chapters(path: Path, encoding: str | None, txt_map: Path | None = None) -> tuple[Chapter, ...]:
    if path.suffix.lower() != ".txt":
        return read_book(path, encoding, with_chapters=True, txt_map=txt_map).chapters
    document = read_txt_document(path, encoding, fingerprint=txt_map is not None)
    anchors = document.load_map(txt_map) if txt_map is not None else _counted_anchors(document.lines)
    segments = _txt_segments(document.lines, anchors)
    starts = {(0, position): title for position, title in _txt_titles(document.lines, segments, anchors)}
    return _txt_catalog(len(segments), starts, txt_map is not None)


# The same inside a paragraph, and a sentence that names the site: …他走了。最新网址：www.biquge.com
_SITE_INSIDE = re.compile(rf"{_SITE_NOTE}|(?:(?<=[。！？!?…”])|^)\s*(?:最新(?:网址|網址|章[节節])|(?:天才)?一秒[钟鐘]?[记記]住|手机(?:用户|用戶|版)?[请請]?(?:访问|訪問|浏览|瀏覽)|更多精彩|本[书書]首[发發])"
                          rf"[^。！？!?“”]{{0,30}}(?:{_SITE_ADDRESS.replace(chr(92) + 'S+', '[A-Za-z0-9./-]+')})[^。！？!?“”A-Za-z]{{0,12}}(?:[。！？!?]|$)")


def without_site_words(text: str) -> tuple[str, list[str]]:
    """A paragraph without what a site wrote into it, and what that was."""
    found = [match[0].strip() for match in _SITE_INSIDE.finditer(text)]
    return (_SITE_INSIDE.sub("", text), found) if found else (text, found)


def _copied_chapters(lines: list[str], segments: dict[int, int], anchors: dict[int, str] | None) -> list[tuple[int, int, str]]:
    """The chapters that repeat an earlier one word for word: their first line, the line after the last one and the title."""
    begins = list(segments)
    starts = [(begins[position], title) for position, title in _txt_titles(lines, segments, anchors) if position < len(begins)]
    known: set[str] = set()
    found = []
    for (start, title), (stop, _) in zip(starts, [*starts[1:], (len(lines), "")]):
        # The heading may differ: 第5章 雨 and 第5章 雨（重复）.
        text = "".join("".join(lines[segments[start]:stop]).split())
        if len(HAN.findall(text)) < REPEATED_CHARACTERS:
            continue
        if text in known:
            found.append((start, stop, title))
        known.add(text)
    return found


def _txt(path: Path, encoding: str | None, *, with_chapters: bool, txt_map: Path | None,
         skip_site_lines: bool = False) -> Book:
    document = read_txt_document(path, encoding, fingerprint=txt_map is not None)
    lines = document.lines
    originals = list(lines)
    site_lines = [index for index, line in enumerate(lines) if site_line(line)]
    whole = set(site_lines)
    site_words = {index: inside for index, line in enumerate(lines) if index not in whole and (inside := without_site_words(line))[1]}
    if skip_site_lines:
        for index in site_lines:
            lines[index] = ""
        for index, (rest, _) in site_words.items():
            lines[index] = rest
    moment = datetime.fromtimestamp(max(0, path.stat().st_mtime), timezone.utc)
    anchors = document.load_map(txt_map) if txt_map is not None else _counted_anchors(lines)
    # Headings that only this book's counting shows; the others are known by their words.
    counted = anchors if txt_map is None and anchors is not None else {}
    segments = _txt_segments(lines, anchors)
    copies = _copied_chapters(lines, segments, anchors) if txt_map is None else []
    if skip_site_lines and copies:
        for start, stop, _ in copies:
            lines[start:stop] = [""] * (stop - start)
        anchors = _counted_anchors(lines)
        counted = anchors or {}
        segments = _txt_segments(lines, anchors)
    units: list[Unit] = []
    # The originals to show below their paragraphs in a bilingual book, by the first line of each.
    beside: dict[int, str] = {}
    for start, stop in segments.items():
        first, last = lines[start], lines[stop - 1]
        indent = first[:len(first) - len(first.lstrip())]
        ending = last[len(last.rstrip()):]

        def replace(text: str, start=start, stop=stop, indent=indent, ending=ending) -> None:
            # A paragraph is one line of the file: a line break in the answer would split it, without the
            # indent and with another line ending than the rest of the book.
            # Only CR and LF end a line, as on reading: a form feed kept inside the paragraph stays in place.
            text = " ".join(part.strip() for part in re.split(r"\r\n|[\r\n]", text) if part.strip())
            lines[start:stop] = [indent + text + ending, *[""] * (stop - start - 1)]

        source = _txt_join([line.strip() for line in lines[start:stop]])
        units.append(Unit(source, replace, show_original=None if txt_auto_title(first) or start + 1 in counted else partial(
            beside.__setitem__, start, source)))

    extra: list[tuple[str, list[str]]] = []
    end = len(lines)

    def cut(amount: int) -> None:
        nonlocal end
        end = [*segments, len(lines)][amount]

    def write(output: Path) -> None:
        written = lines[:end]
        if beside:
            written = []
            for index, line in enumerate(lines[:end]):
                text = line.rstrip("\r\n")
                written.append(line)
                if index in beside:
                    ending = line[len(text):]
                    written.append(("" if ending else "\n") + text[:len(text) - len(text.lstrip())] + beside[index] + ending)
        if extra:
            ending = next((line[len(line.rstrip("\r\n")):] for line in written if line.endswith(("\r", "\n"))), "\n")
            closed = not written or written[-1].endswith(("\r", "\n"))
            written = [*written, "" if closed else ending,
                       *(line + ending for title, paragraphs in extra for line in ("", title, "", *paragraphs))]
        output.write_bytes("".join(written).encode("utf-8"))

    def arrange(name: str) -> Novel:
        pairs: list[Line] = [(source, line) if line.strip() else ("", "") if source.strip() else None
                             for source, line in zip(originals, lines)]
        for start, stop in segments.items():
            # The lines that a hard-wrapped paragraph took in are no empty lines of the book.
            pairs[start:stop] = [(_txt_join([line.strip() for line in originals[start:stop]]), 
                                  "".join(lines[start:stop]) + (f"\n{beside[start]}" if start in beside else "")),
                                 *[("", "")] * (stop - start - 1)]
        arranged = novel(pairs[:end], _txt_headings(originals, segments, anchors), name, moment)
        arranged.sections += [Section(title, 1, paragraphs) for title, paragraphs in extra]
        return arranged

    chapters: tuple[Chapter, ...] = ()
    if with_chapters:
        starts = {(0, position): title for position, title in _txt_titles(lines, segments, anchors)}
        chapters = _txt_catalog(len(units), starts, txt_map is not None)
    return Book([units], write, chapters=chapters, encoding=document.encoding, copies=tuple(title for *_, title in copies), arrange=arrange, cut=cut,
                site_lines=(*(originals[index].strip() for index in site_lines), *(words for _, inside in site_words.values() for words in inside)),
                append=lambda title, paragraphs: extra.append((title, paragraphs)))


def _fb2_note_targets(root: etree._Element) -> set[str]:
    return {
        unquote(href[1:]) for link in root.iter("{*}a") if link.get("type", "").casefold() == "note"
        and (href := link.get(XLINK_HREF) or link.get("href") or "").startswith("#") and len(href) > 1
    }


FB2_NAME_PARTS = frozenset(("first-name", "middle-name", "last-name", "nickname"))


def _fb2_author_unit(author: etree._Element) -> Unit | None:
    """Translate the parts of a name together: one Chinese syllable alone gives the model nothing to go on."""
    parts = [node for node in author if _name(node) in FB2_NAME_PARTS and (node.text or "").strip()]
    if not any(HAN.search(node.text or "") for node in parts):
        return None
    markers = tuple(f"⟦A{index}⟧" for index in range(1, len(parts)))
    source = (parts[0].text or "").strip() + "".join(
        marker + (node.text or "").strip() for marker, node in zip(markers, parts[1:])
    )

    def replace(text: str, parts=tuple(parts), markers=markers) -> None:
        for node, marker in zip(parts, markers):
            before, _, text = text.partition(marker)
            node.text = before.strip()
        parts[-1].text = text.strip()

    return Unit(source, replace, markup_markers=frozenset(markers))


def _fb2_title_units(title: etree._Element) -> list[Unit]:
    units: list[Unit] = []
    # The book title leads, so a sample and its summary open with it rather than with the author's name.
    for child in sorted(title, key=lambda node: _name(node) != "book-title"):
        name = _name(child)
        if name in ("book-title", "annotation", "keywords"):
            units.extend(_xml_units([child]))
        elif name in ("author", "translator") and (unit := _fb2_author_unit(child)) is not None:
            _language(child)
            units.append(unit)
        elif name == "sequence":
            for sequence in child.iter("{*}sequence"):
                if HAN.search(value := sequence.get("name", "")):
                    units.append(Unit(value.strip(), partial(sequence.set, "name")))
    return units


def _fb2(path: Path, *, with_chapters: bool) -> Book:
    book, _ = _fb2_book(_read_limited(path, MAX_FB2_BYTES), with_chapters=with_chapters)
    return book


class _LegacyName(zipfile.ZipInfo):
    """An entry whose name was stored in a local code page (GBK, cp866) without the UTF-8 flag."""

    __slots__ = ()

    def _encodeFilenameFlags(self):  # noqa: N802 - the name zipfile calls
        # zipfile read the bytes as cp437, so encoding back gives them unchanged, whatever the code page was.
        return self.orig_filename.encode("cp437"), self.flag_bits & ~0x800


def _original_name(entry: zipfile.ZipInfo) -> zipfile.ZipInfo:
    """Write a name back as the archiver stored it, instead of as UTF-8 of its cp437 reading."""
    # A name read back as UTF-8 or GBK when the archive opened is written as UTF-8 under its real spelling.
    if entry.flag_bits & 0x800 or entry.filename.isascii() or entry.filename != entry.orig_filename:
        return entry
    legacy = copy.copy(entry)
    legacy.__class__ = _LegacyName
    return legacy


def _file_version(stream) -> tuple:
    """What changes when the file behind an open stream is replaced or rewritten."""
    stat = os.fstat(stream.fileno())
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def _fb2_zip(path: Path, *, with_chapters: bool) -> Book:
    """Read a zipped FB2, the usual form on Russian libraries; the result is zipped the same way."""
    with path.open("rb") as stream, _checked_zip(stream, "FB2.ZIP") as archive:
        version = _file_version(stream)
        books = [info for info in archive.infolist() if info.filename.lower().endswith(".fb2") and not info.is_dir()
                 # macOS adds resource forks such as __MACOSX/._book.fb2 to the archives it makes.
                 and not info.filename.startswith("__MACOSX/") and not posixpath.basename(info.filename).startswith("._")]
        if len(books) != 1:
            raise ValueError("В архиве FB2.ZIP должен быть ровно один файл FB2.")
        info = books[0]
        if info.flag_bits & 1:
            raise ValueError("Зашифрованные архивы FB2.ZIP не поддерживаются.")
        if info.file_size > MAX_FB2_BYTES:
            raise ValueError(f"Файл FB2 в архиве превышает предел {MAX_FB2_BYTES // (1024 * 1024)} МиБ.")
        if sum(entry.file_size for entry in archive.infolist()) > MAX_EPUB_EXPANDED:
            raise ValueError(f"Распакованный FB2.ZIP превышает {MAX_EPUB_EXPANDED // (1024 * 1024)} МиБ.")
        _verify_entries(archive, "архиве FB2.ZIP")
        book, serialize = _fb2_book(archive.read(info), with_chapters=with_chapters)
    inner_name = info.filename

    def write(output: Path) -> None:
        with path.open("rb") as stream:
            if _file_version(stream) != version:
                raise ValueError("Исходный FB2.ZIP изменился. Повторите команду с обновлённой книгой.")
            with _checked_zip(stream, "FB2.ZIP") as source, zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
                for entry in map(_original_name, source.infolist()):
                    if entry.filename == inner_name:
                        target.writestr(entry, serialize())
                    else:
                        with source.open(entry) as resource, target.open(entry, "w") as duplicate:
                            shutil.copyfileobj(resource, duplicate, length=1024 * 1024)
                target.comment = source.comment
            if _file_version(stream) != version:
                raise ValueError("Исходный FB2.ZIP изменился во время записи результата.")

    book.write = write
    return book


def _fb2_book(original: bytes, *, with_chapters: bool) -> tuple[Book, Callable[[], bytes]]:
    try:
        try:
            tree = _xml(original, html_entities=True)
        except etree.XMLSyntaxError as exc:
            if "Text node too long" not in str(exc):
                raise
            tree = _xml(original, large_fb2=True, html_entities=True)
            for node in tree.iter():
                if ((len(node.text or "") >= 10_000_000 and _name(node) != "binary")
                        or len(node.tail or "") >= 10_000_000):
                    raise exc
    except etree.XMLSyntaxError as exc:
        raise ValueError(f"Не удалось разобрать FB2: {xml_error(exc)}.") from exc
    root = tree.getroot()
    if _name(root) != "FictionBook":
        raise ValueError("В файле FB2 отсутствует корневой элемент FictionBook.")
    sections = []
    title = root.find("./{*}description/{*}title-info")
    lang = None
    original_title = None
    if title is not None:
        if root.find("./{*}description/{*}src-title-info") is None:
            # FB2 keeps the description of the original book next to that of the translation.
            original_title = copy.deepcopy(title)
            original_title.tag = etree.QName(etree.QName(title).namespace, "src-title-info").text
            # An id names one element of the book, so the copy leaves them to the translated description.
            for element in original_title.iter():
                for name in ("id", XML_ID):
                    element.attrib.pop(name, None)
        sections.append(_fb2_title_units(title))
        lang = title.find("{*}lang")
    _language(root)
    chapters = []
    # Notes are split out whether or not chapters are read, so a block keeps its place and its cache answer
    # in a parallel run, a chapter selection and a sequential run alike.
    note_targets = _fb2_note_targets(root)
    for body_index, body in enumerate(root.findall("{*}body")):
        body_name = body.get("name", "").strip().casefold()
        _join_cut_paragraphs(body)
        if body_name in FB2_AUXILIARY_BODIES:
            sections.append(_xml_units([body]))
            continue
        body_title = _element_title(body.find("{*}title"))
        titles = {node: _element_title(node.find("{*}title")) for node in body.iterfind(".//{*}section")}
        # An anonymous secondary body can contain notes. Explicit headings also identify story volumes.
        if body_index and not body_name and not body_title and not any(titles.values()):
            sections.append(_xml_units([body]))
            continue
        headings = {node: title or f"Раздел {index}" for index, (node, title) in enumerate(titles.items(), 1)}
        positions = dict.fromkeys(headings, -1)
        ends = positions.copy()
        notes = set()
        if note_targets:
            notes = {node for node in body.iter() if (node.get("id") or node.get(XML_ID)) in note_targets}
        index = len(sections)
        units = _xml_units([body], positions=positions, ends=ends, excluded=notes)
        sections.append(units)
        if notes:
            # Notes stay out of chapter spans but are still translated, in document order.
            sections.append(_xml_units(
                node for node in body.iter()
                if node in notes and not any(ancestor in notes for ancestor in node.iterancestors())
            ))
        subchapters = [
            Chapter(label, ((index, positions[node], ends[node]),))
            for node, label in headings.items() if 0 <= positions[node] < ends[node]
        ]
        if body_title and subchapters:
            chapters.append(Chapter(body_title, ((index, 0, len(units)),)))
        elif (first := min((position for position in positions.values() if position >= 0), default=0)) > 0:
            label = body_title or "Начало книги"
            chapters.append(Chapter(label, ((index, 0, first),)))
        chapters.extend(subchapters)
    if any(sections) and lang is not None:
        if (_chinese_language(lang.text or "") and title is not None and title.find("{*}src-lang") is None):
            # The language of the original goes right after lang, as the FB2 schema orders title-info.
            source_lang = etree.Element(etree.QName(etree.QName(lang).namespace, "src-lang").text)
            source_lang.text = (lang.text or "").strip()
            source_lang.tail = lang.tail
            lang.addnext(source_lang)
        lang.text = "ru"
    elif any(sections) and title is not None:
        # The FB2 schema requires lang, and readers hyphenate by it; the book now has Chinese text translated.
        _insert_fb2_lang(title, "ru", source="zh")
        if original_title is not None:
            _insert_fb2_lang(original_title, "zh")
    if any(sections) and title is not None and original_title is not None:
        title.addnext(original_title)

    def append(heading: str, paragraphs: list[str]) -> None:
        body = root.find("{*}body")
        if body is None:
            return

        def add(parent: etree._Element, name: str, text: str | None = None) -> etree._Element:
            node = etree.SubElement(parent, etree.QName(etree.QName(body).namespace, name).text)
            node.text = text
            return node

        section = add(body, "section")
        add(add(section, "title"), "p", heading)
        for text in paragraphs:
            add(section, "p", text)

    def serialize() -> bytes:
        return _serialize(tree) if any(sections) else original

    def write(output: Path) -> None:
        output.write_bytes(serialize())

    return Book(sections, write, chapters=tuple(chapters) if with_chapters else (), append=append), serialize


# Elements of title-info that come before lang in the FB2 schema.
FB2_BEFORE_LANG = ("genre", "author", "book-title", "annotation", "keywords", "date", "coverpage")


def _insert_fb2_lang(title: etree._Element, value: str, *, source: str | None = None) -> None:
    namespace = etree.QName(title).namespace
    added = [etree.Element(etree.QName(namespace, "lang").text)]
    if source is not None:
        added.append(etree.Element(etree.QName(namespace, "src-lang").text))
        added[1].text = source
    added[0].text = value
    before = [child for child in title if _name(child) in FB2_BEFORE_LANG]
    index = title.index(before[-1]) + 1 if before else 0
    tail = before[-1].tail if before else title.text
    for offset, element in enumerate(added):
        element.tail = tail
        title.insert(index + offset, element)


def _href(base: str, href: str) -> str:
    parts = urlsplit(href)
    relative = unquote(parts.path)
    if parts.scheme or parts.netloc or not relative or relative.startswith("/"):
        raise ValueError(f"В EPUB ожидался относительный путь: {href}")
    name = posixpath.normpath(posixpath.join(posixpath.dirname(base), relative))
    if name == ".." or name.startswith("../"):
        raise ValueError(f"Недопустимый путь внутри EPUB: {href}")
    # Archive names are normalized to NFC as well; macOS packers store decomposed names.
    return unicodedata.normalize("NFC", name)


def _check_epub_directory(stream, kind: str = "EPUB") -> None:
    # Use zipfile's bounded end-record reader to share its ZIP64 and comment handling. These names are
    # private, so CI runs the EPUB tests on every supported Python release.
    internals: Any = zipfile
    end = internals._EndRecData(stream)
    if end is None:
        raise zipfile.BadZipFile("Файл не содержит каталога ZIP.")
    if end[internals._ECD_ENTRIES_TOTAL] > MAX_EPUB_ENTRIES:
        raise ValueError(f"{kind} содержит больше 20 000 ресурсов.")
    directory_size = end[internals._ECD_SIZE]
    if directory_size > MAX_EPUB_DIRECTORY:
        raise ValueError(f"Каталог ZIP внутри {kind} превышает 16 МиБ.")
    directory_end = end[internals._ECD_LOCATION]
    if end[internals._ECD_SIGNATURE] == internals.stringEndArchive64:
        # Older Python releases report the position of the standard EOCD even for ZIP64.
        stream.seek(directory_end)
        if stream.read(4) == internals.stringEndArchive:
            directory_end -= internals.sizeEndCentDir64 + internals.sizeEndCentDir64Locator
    if directory_end < directory_size:
        raise zipfile.BadZipFile("Некорректное смещение ZIP-каталога.")
    stream.seek(directory_end - directory_size)
    remaining = directory_size
    count = 0
    while remaining:
        header = stream.read(internals.sizeCentralDir)
        if len(header) != internals.sizeCentralDir or not header.startswith(internals.stringCentralDir):
            raise zipfile.BadZipFile("Некорректная запись ZIP-каталога.")
        extra = sum(struct.unpack_from("<HHH", header, 28))
        remaining -= len(header) + extra
        if remaining < 0:
            raise zipfile.BadZipFile("Запись ZIP выходит за пределы каталога.")
        count += 1
        if count > MAX_EPUB_ENTRIES:
            raise ValueError(f"{kind} содержит больше 20 000 ресурсов.")
        stream.seek(extra, os.SEEK_CUR)
    stream.seek(0)


def _checked_zip(stream, kind: str = "EPUB") -> zipfile.ZipFile:
    _check_epub_directory(stream, kind)
    archive = zipfile.ZipFile(stream)
    try:
        for info in archive.infolist():
            if info.compress_type not in SUPPORTED_COMPRESSION:
                # Checked on opening, so the book is refused before translation rather than when it is written.
                raise ValueError(f"Файл {info.filename} в архиве сжат неподдерживаемым методом "
                                 f"(код {info.compress_type}). Пересохраните книгу с обычным сжатием Deflate.")
        _recover_utf8_names(archive, kind)
    except BaseException:
        archive.close()
        raise
    return archive


def _verify_entries(archive: zipfile.ZipFile, kind: str) -> None:
    """Read every resource once, so a damaged image is reported before translation, not when writing."""
    for info in archive.infolist():
        if info.is_dir():
            continue
        try:
            with archive.open(info) as entry:
                while entry.read(1024 * 1024):
                    pass
        except (zipfile.BadZipFile, zlib.error, EOFError, OSError, lzma.LZMAError) as error:
            # BZIP2 reports damaged data as OSError and LZMA with its own error.
            raise ValueError(f"Файл {info.filename} в {kind} повреждён и не читается ({error}). "
                             "Скачайте книгу заново.") from error


def _legacy_name(name: str) -> str:
    # zipfile decodes names without the UTF-8 flag as CP437; get the stored bytes back.
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    with contextlib.suppress(UnicodeDecodeError):
        return raw.decode("utf-8")
    # Chinese packers store names in GBK. Accept that reading only when it gives Chinese characters,
    # so an ordinary CP437 name such as café stays as it is.
    with contextlib.suppress(UnicodeDecodeError):
        if HAN.search(decoded := raw.decode("gb18030")) and not _private_use_share(decoded) and (
                _gb2312(raw) or not _cyrillic_cp866(raw)):
            return decoded
    return name


def _gb2312(raw: bytes) -> bool:
    try:
        raw.decode("gb2312")
    except UnicodeDecodeError:
        return False
    return True


def _cyrillic_cp866(raw: bytes) -> bool:
    """Whether every non-ASCII byte is a Cyrillic letter in cp866, the code page of Russian zip tools.

    GB18030 accepts many pairs of such bytes, so "Мама" would otherwise read as two Han characters.
    """
    letters = [character for character in raw.decode("cp866") if not character.isascii()]
    return bool(letters) and all("\u0400" <= character <= "\u04ff" for character in letters)


def _decoded_spelling(info: zipfile.ZipInfo) -> str:
    """The entry's name as the archiver stored it, before NFC normalization."""
    name = info.orig_filename
    if not info.flag_bits & 0x800 and not name.isascii():
        name = _legacy_name(name)
    return name


def _manifest_spellings(archive: zipfile.ZipFile, items) -> frozenset[str]:
    """Entries whose decomposed spelling the manifest uses itself, so the output keeps that spelling."""
    referenced = {posixpath.basename(unquote(urlsplit(item.get("href", "")).path)) for item in items}
    return frozenset(info.filename for info in archive.infolist()
                     if (spelling := _decoded_spelling(info)) != info.filename
                     and posixpath.basename(spelling) in referenced)


def _recover_utf8_names(archive: zipfile.ZipFile, kind: str = "EPUB") -> None:
    # Many EPUB tools store UTF-8 or GBK names without the UTF-8 flag, which zipfile then decodes as CP437.
    # Reading such names properly keeps manifest links working and stops the writer from renaming them.
    # zipfile checks local headers against orig_filename, so only the public name changes.
    names = [unicodedata.normalize("NFC", _decoded_spelling(info)) for info in archive.infolist()]
    # Two entries that end up with one name make the archive ambiguous, whichever spelling they had.
    if len(set(names)) != len(names):
        raise ValueError(f"В {kind} обнаружены повторяющиеся имена файлов.")
    for info, name in zip(archive.infolist(), names):
        if name != info.filename:
            del archive.NameToInfo[info.filename]
            info.filename = name
            archive.NameToInfo[name] = info


def _epub_toc_links(name: str, tree: etree._ElementTree, *, navigation: bool):
    if navigation:
        for nav in tree.iter("{*}nav"):
            if "toc" in nav.get(EPUB_TYPE, "").split():
                for link in nav.iter("{*}a"):
                    parts = link.xpath('.//text() | .//*[local-name() = "img"]/@alt')
                    label = "".join(parts).strip() or link.get("title", "")
                    yield name, link.get("href"), " ".join(label.split())[:180]
    else:
        for point in tree.iter("{*}navPoint"):
            content = point.find("{*}content")
            if content is not None:
                yield name, content.get("src"), _element_title(point.find("./{*}navLabel/{*}text"))


def _epub_chapter_targets(links, reading: dict[str, etree._Element]):
    targets: dict[str, dict[etree._Element, str]] = {}
    identifiers = {}
    headings: dict[str, _HeadingIndex] = {}
    for base, href, label in links:
        if not href:
            continue
        try:
            parts = urlsplit(href)
            name = _href(base, href) if parts.path or parts.netloc or parts.scheme else base
        except ValueError:
            continue
        root = reading.get(name)
        if root is None:
            continue
        target = root
        fragment = unquote(parts.fragment)
        if fragment:
            if name not in identifiers:
                identifiers[name] = {
                    identifier: node
                    for node in root.iter()
                    if (identifier := node.get("id") or node.get(XML_ID)
                        or (node.get("name") if _name(node) == "a" else None))
                }
                if _name(root) == "body" and (html := root.getparent()) is not None:
                    if identifier := html.get("id") or html.get(XML_ID):
                        identifiers[name].setdefault(identifier, root)
            # Converters often drop the id a contents entry points to; readers then open the top of the file.
            target = identifiers[name].get(fragment, root)
        if target is not None:
            target = _epub_block_target(root, target, label, headings.setdefault(name, _HeadingIndex(root)))
            targets.setdefault(name, {}).setdefault(target, label or fragment[:180] or posixpath.basename(name))
    return targets


XHTML_INLINE = frozenset((
    "a", "abbr", "b", "big", "br", "cite", "code", "em", "font", "i", "img", "mark", "q", "s", "small", "span",
    "strong", "sub", "sup", "u",
))
# Blocks that hold running text: a chapter that starts inside one starts with the whole block instead.
XHTML_TEXT_BLOCKS = frozenset(("p", "li", "dd", "dt", "td", "th", "pre", "blockquote", "figcaption", *XHTML_HEADINGS))


class _HeadingIndex:
    """Headings of one document by title, and document order, built once for all of its TOC entries."""

    def __init__(self, root: etree._Element) -> None:
        self.root = root
        self._keys: dict[str, list[etree._Element]] | None = None
        self._order: dict[etree._Element, int] | None = None

    def matches(self, label: str) -> list[etree._Element]:
        if self._keys is None:
            self._keys = {}
            for node, title in _epub_headings(self.root).items():
                self._keys.setdefault(_heading_key(title), []).append(node)
        return self._keys.get(_heading_key(label), [])

    def position(self, node: etree._Element) -> int:
        if self._order is None:
            self._order = {item: index for index, item in enumerate(self.root.iter())}
        return self._order[node]


def _epub_block_target(
    root: etree._Element, target: etree._Element, label: str | None, index: _HeadingIndex | None = None
) -> etree._Element:
    """Move a TOC target placed inside a line of text to a node where a chapter can start.

    An anchor such as <a id="c1"/> in the middle of a paragraph would otherwise cut the paragraph in two.
    The heading that carries the entry's title comes first; without one, the paragraph itself is the start.
    """
    if _name(target) not in XHTML_INLINE:
        return target
    block = next((node for node in target.iterancestors() if _name(node) not in XHTML_INLINE), None)
    if block is not None and _name(block) in XHTML_HEADINGS:
        return block
    if label:
        index = index if index is not None and index.root is root else _HeadingIndex(root)
        matches = index.matches(label)
        if matches:
            # A title may repeat in one document; each anchor belongs to the heading nearest to it.
            where = index.position(target)
            return min(matches, key=lambda node: abs(index.position(node) - where))
    if block is not None and (_name(block) in XHTML_TEXT_BLOCKS
                              or _name(block) != "body" and _first_line(block, target)):
        return block
    return target


def _first_line(block: etree._Element, target: etree._Element) -> bool:
    """Whether the target sits in the first line of text of a container such as <div>, before any paragraph.

    Starting the chapter at the container then cuts nothing and puts nothing of another chapter into it.
    """
    for child in block:
        if child is target or any(node is target for node in child.iterdescendants()):
            return True
        if _name(child) not in XHTML_INLINE:
            return False
    return False


def _epub_headings(body: etree._Element) -> dict[etree._Element, str]:
    return {
        node: label for node in body.iter(*(f"{{*}}{level}" for level in XHTML_HEADINGS))
        if not any(_epub_navigation(parent) for parent in node.iterancestors())
        and (label := _element_title(node))
    }


def _epub_target_heading(target: etree._Element, label: str | None = None) -> etree._Element | None:
    for node in (target, *target.iterancestors()):
        if _name(node) in XHTML_HEADINGS:
            return node
    if _name(target) in {"article", "body", "div", "section"} and not (target.text or "").strip():
        first = next((child for child in target if isinstance(child.tag, str)), None)
        if first is not None and _name(first) == "header":
            first = next(first.iter(*(f"{{*}}{level}" for level in XHTML_HEADINGS)), None)
        if first is not None and _name(first) in XHTML_HEADINGS:
            return first
    if label and _name(target) in {"article", "body", "div", "section"}:
        # A TOC entry often points at the page while the page opens with a word count or an image
        # before its heading. The heading that carries the entry's own title is that entry's heading,
        # so it is not listed a second time as a chapter of its own.
        wanted = _heading_key(label)
        headings = _epub_headings(target)
        exact = next((node for node, title in headings.items() if _heading_key(title) == wanted), None)
        if exact is not None or not wanted:
            return exact
        # Web-novel contents often list a shorter form of the heading: 第一章 or 开始 for 第一章 开始.
        numbered = _numbered_heading(label.strip()) is not None
        shorter = [node for node, title in headings.items()
                   if (key := _heading_key(title)).startswith(wanted) and numbered
                   or key.endswith(wanted) and _numbered_heading(title.strip()) is not None]
        return shorter[0] if len(shorter) == 1 else None
    return None


def _heading_key(title: str) -> str:
    return "".join(unicodedata.normalize("NFKC", title).split()).casefold()


def _epub_document_chapters(body: etree._Element, title: str, listed: dict[etree._Element, str],
                            *, toc_available: bool, listed_headings: set[etree._Element],
                            chapter_levels: set[str],
                            listed_kinds: frozenset[str] = frozenset(),
                            continuation: bool = False) -> dict[etree._Element, str]:
    if body.tag == SVG + "svg" or _name(body) == "svg":
        return listed if toc_available else {body: title}
    headings = _epub_headings(body)
    if toc_available:
        # Numbered titles and peers of TOC headings can restore an omitted chapter boundary.
        inferred = {
            node: label for node, label in headings.items()
            if node not in listed_headings and (_name(node) in chapter_levels or TXT_HEADING.match(label))
        }
        kinds = listed_kinds | {match.group(2) for label in inferred.values() if (match := TXT_HEADING.match(label))}
        if kinds & CHAPTER_KINDS and not listed_kinds & SECTION_KINDS:
            # 第一节 under a numbered chapter is a part of that chapter, unless the table lists sections too.
            inferred = {node: label for node, label in inferred.items()
                        if _name(node) in chapter_levels
                        or not ((match := TXT_HEADING.match(label)) and match.group(2) in SECTION_KINDS)}
        return {**inferred, **listed}
    if headings:
        chapter_level = min(map(_name, headings))
        top = {node: label for node, label in headings.items() if _name(node) == chapter_level}
        # A single-file book often opens with its own title as <h1> and numbers its chapters in <h2>; without a
        # table, those numbered headings are the chapters, and the title page stays a part of its own.
        numbered = {node: match.group(2) for node, label in headings.items()
                    if _name(node) != chapter_level and (match := TXT_HEADING.match(label.strip()))}
        if len(numbered) >= 2 and not any(_numbered_heading(label.strip()) for label in top.values()):
            if set(numbered.values()) & CHAPTER_KINDS:
                numbered = {node: kind for node, kind in numbered.items() if kind not in SECTION_KINDS}
            return {node: label for node, label in headings.items() if node in top or node in numbered}
        return top
    # Calibre splits a long chapter into index_split files that repeat the book's title; such a part goes on
    # with the chapter before it instead of starting one named after the book.
    return {} if continuation else {body: title}


EPUB_XHTML_TYPES = frozenset(("application/xhtml+xml", "text/html"))


def _media_type(node: etree._Element) -> str:
    """A media type as compared: Application/XHTML+XML and application/xhtml+xml; charset=utf-8 are the same."""
    return node.get("media-type", "").split(";")[0].strip().lower()
EPUB_METADATA = frozenset(DC + name for name in ("title", "description", "subject", "creator", "contributor"))
# Font obfuscation is not DRM: readers undo it with the book identifier, and fonts are copied as they are.
FONT_OBFUSCATION = frozenset(("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC"))
CSS_VERTICAL_WRITING = re.compile(
    r"(?<![\w-])((?:-epub-|-webkit-|-ms-)?writing-mode\s*:\s*)(vertical-rl|vertical-lr|sideways-rl|sideways-lr|tb-rl|tb-lr|tb)\b",
    re.IGNORECASE,
)
# Chinese may break a line after any character; Russian words would be cut anywhere, without a hyphen.
CSS_BREAK_ANYWHERE = re.compile(r"(?<![\w-])((?:-ms-)?word-break\s*:\s*break-all|(?:-webkit-|-ms-)?line-break\s*:\s*anywhere)\b", re.IGNORECASE)
CSS_FONT_FAMILY = re.compile(r"(?<![\w-])(font-family\s*:\s*)([^;{}!]*[^;{}!\s])", re.IGNORECASE)
# An unterminated rule runs to the end of the sheet; without \Z the search would rescan the rest of it at
# every "@font-face{", which takes minutes on a small hostile stylesheet.
CSS_FONT_FACE = re.compile(r"(@font-face\s*\{[^}]*(?:\}|\Z))", re.IGNORECASE)
CSS_CHARSET = re.compile(rb'\A@charset\s+"([A-Za-z0-9._:-]+)"\s*;')
# Chinese system fonts lack proper Cyrillic, so a Russian book falls back to the reader's own font instead.
CHINESE_FONTS = frozenset(name.casefold() for name in (
    "宋体", "新宋体", "SimSun", "NSimSun", "SimSun-ExtB", "黑体", "SimHei", "楷体", "楷体_GB2312", "KaiTi", "KaiTi_GB2312",
    "仿宋", "仿宋_GB2312", "FangSong", "FangSong_GB2312", "微软雅黑", "Microsoft YaHei", "微軟正黑體", "Microsoft JhengHei",
    "新細明體", "細明體", "PMingLiU", "MingLiU", "PMingLiU-ExtB", "MingLiU_HKSCS", "標楷體", "DFKai-SB", "华文宋体",
    "STSong", "华文中宋", "STZhongsong", "华文楷体", "STKaiti", "华文黑体", "STHeiti", "华文仿宋", "STFangsong", "华文细黑",
    "STXihei", "Songti SC", "Songti TC", "Kaiti SC", "Kaiti TC", "Heiti SC", "Heiti TC", "PingFang SC", "PingFang TC",
    "PingFang HK", "Hiragino Sans GB", "冬青黑体", "思源宋体", "思源黑体", "Source Han Serif", "Source Han Serif SC",
    "Source Han Serif CN", "Source Han Serif TC", "Source Han Sans", "Source Han Sans SC", "Source Han Sans CN",
    "Source Han Sans TC", "Noto Serif CJK SC", "Noto Serif CJK TC", "Noto Sans CJK SC", "Noto Sans CJK TC",
    "Noto Serif SC", "Noto Serif TC", "Noto Sans SC", "Noto Sans TC", "文泉驿正黑", "WenQuanYi Zen Hei", "文泉驿微米黑",
    "WenQuanYi Micro Hei", "AR PL UMing CN", "AR PL UKai CN", "方正书宋", "方正书宋_GBK", "方正兰亭黑", "方正黑体",
    "方正楷体", "方正仿宋", "FZShuSong-Z01", "FZShuSong-Z01S", "FZKai-Z03", "FZKai-Z03S", "FZHei-B01", "FZHei-B01S",
    "FZFangSong-Z02", "FZFangSong-Z02S", "FZLanTingHei-R-GBK", "MSung", "MKai", "Song", "Kai", "STKai",
))
SANS_FONT_HINTS = ("黑", "hei", "yahei", "jhenghei", "pingfang", "sans", "gothic")


# What one @font-face says.
_FACE_NAME = re.compile(r"(?<![\w-])font-family\s*:\s*([^;}]+)", re.IGNORECASE)
_FACE_LOCAL = re.compile(r"\blocal\(\s*[\"']?([^\"')]+)", re.IGNORECASE)
_FACE_FILE = re.compile(r"\burl\(\s*[\"']?([^\"')]+)", re.IGNORECASE)
MAX_FONT_SIZE = 64 * 1024 * 1024


def _chinese_faces(css: str, spaced: Callable[[str], bool]) -> set[str]:
    """The families of a sheet that stand for a Chinese font: one of the system, or a file for which ``spaced`` is true."""
    found = set()
    for rule in CSS_FONT_FACE.findall(css):
        name = _FACE_NAME.search(rule)
        if name is not None and (any(local.strip().casefold() in CHINESE_FONTS for local in _FACE_LOCAL.findall(rule))
                                 or any(spaced(url.strip()) for url in _FACE_FILE.findall(rule))):
            found.add(name[1].strip().strip("'\"").strip().casefold())
    return found


def _neutral_families(families: str, faces: Collection[str] = ()) -> str | None:
    """The family list without Chinese system fonts and ``faces``, or None when it names none."""
    names = [part.strip() for part in families.split(",")]
    removed = [name for name in names if (plain := name.strip("'\"").strip().casefold()) in CHINESE_FONTS or plain in faces]
    if not removed:
        return None
    kept = [name for name in names if name not in removed]
    if not kept:
        sans = any(hint in name.casefold() for name in removed for hint in SANS_FONT_HINTS)
        kept = ["sans-serif" if sans else "serif"]
    return ", ".join(kept)


def _neutral_font_family(match: re.Match, faces: Collection[str] = ()) -> str:
    families = _neutral_families(match[2], faces)
    return match[0] if families is None else match[1] + families


# In the font shorthand the family list follows the size and an optional /line-height.
CSS_FONT_SHORTHAND = re.compile(r"(?<![\w-])(font\s*:\s*)([^;{}!]*[^;{}!\s])", re.IGNORECASE)
CSS_FONT_SIZE = re.compile(
    # A bare number is a font weight (400, 700); a size has a unit or is zero.
    r"(?:^|\s)(?:[\d.]+(?:[a-z]+|%)|0|xx-small|x-small|small|medium|large|x-large|xx-large|xxx-large|larger|smaller)"
    r"(?:\s*/\s*[^\s,]+)?\s+(?=\S)",
    re.IGNORECASE,
)


def _neutral_font_shorthand(match: re.Match, faces: Collection[str] = ()) -> str:
    size = CSS_FONT_SIZE.search(match[2])
    if size is None:
        return match[0]
    families = _neutral_families(match[2][size.end():], faces)
    return match[0] if families is None else match[1] + match[2][:size.end()] + families


# A sheet that styles Chinese text by language would stop matching once the pages say lang="ru".
CSS_LANG_PSEUDO = re.compile(r"(:lang\(\s*[\"']?)([A-Za-z_-]+)([\"']?\s*\))", re.IGNORECASE)
CSS_LANG_ATTRIBUTE = re.compile(r"(\[\s*(?:\w*\|)?lang\s*[|~^*$]?=\s*[\"']?)([A-Za-z_-]+)([\"']?\s*(?:[is]\s*)?\])",
                                re.IGNORECASE)


def _russian_selector(match: re.Match) -> str:
    return match[1] + "ru" + match[3] if _chinese_language(match[2]) else match[0]


def _horizontal_css(css: str, faces: Collection[str] = ()) -> str:
    """Lay Chinese vertical typesetting out horizontally, keep words whole and drop Chinese system fonts and ``faces``."""
    css = CSS_VERTICAL_WRITING.sub(
        lambda match: match[1] + ("lr-tb" if match[1].lower().startswith("-ms-") else "horizontal-tb"), css
    )
    css = CSS_BREAK_ANYWHERE.sub(lambda match: match[1].partition(":")[0] + ": normal", css)
    # A @font-face rule names an embedded font; renaming it would detach the rules that use it.
    css = CSS_LANG_ATTRIBUTE.sub(_russian_selector, CSS_LANG_PSEUDO.sub(_russian_selector, css))
    pieces = CSS_FONT_FACE.split(css)
    return "".join(piece if index % 2 else CSS_FONT_SHORTHAND.sub(
        partial(_neutral_font_shorthand, faces=faces), CSS_FONT_FAMILY.sub(partial(_neutral_font_family, faces=faces), piece))
                   for index, piece in enumerate(pieces))


def _horizontal_stylesheet(data: bytes, faces: Collection[str] = ()) -> bytes:
    bom = data.startswith(codecs.BOM_UTF8)
    body = data[len(codecs.BOM_UTF8):] if bom else data
    declared = CSS_CHARSET.match(body)
    candidates: tuple[str, ...] = ("utf-8",) if bom else ("utf-8", "gb18030")
    if declared is not None and not bom:
        name = declared[1].decode("ascii").lower().replace("_", "-")
        candidates = LEGACY_XML_ENCODINGS.get(name, (name,))
    for encoding in candidates:
        try:
            css = body.decode(encoding)
            changed = _horizontal_css(css, faces)
            if declared is None and encoding != "utf-8":
                # A stylesheet without @charset takes the encoding of the page that links it, and the
                # rewritten pages are UTF-8. A BOM wins over both, so GB text stays readable in any page.
                return codecs.BOM_UTF8 + changed.encode("utf-8")
            if changed == css:
                return data
            return (codecs.BOM_UTF8 if bom else b"") + changed.encode(encoding)
        except (LookupError, UnicodeError):
            continue
    return data


SVG_VERTICAL_MODES = frozenset(("tb-rl", "tb-lr", "tb", "vertical-rl", "vertical-lr", "sideways-rl", "sideways-lr"))


def _horizontal_markup(root: etree._Element, faces: Collection[str] = ()) -> bool:
    changed = False
    for node in root.iter():
        if not isinstance(node.tag, str):
            continue
        style = node.get("style")
        if style and (rewritten := _horizontal_css(style, faces)) != style:
            node.set("style", rewritten)
            changed = True
        if _name(node) == "font" and (face := node.get("face")) and (families := _neutral_families(face, faces)):
            node.set("face", families)
            changed = True
        # SVG sets the same properties as presentation attributes: <text writing-mode="tb-rl" font-family="SimSun">.
        if (mode := node.get("writing-mode")) and mode.strip().lower() in SVG_VERTICAL_MODES:
            node.set("writing-mode", "lr-tb")
            changed = True
        if (family := node.get("font-family")) and (families := _neutral_families(family, faces)):
            node.set("font-family", families)
            changed = True
        if _name(node) == "style" and node.text and (rewritten := _horizontal_css(node.text, faces)) != node.text:
            # Keep a CDATA section where the source had one, so that "a > b" is not escaped.
            cdata = b"<![CDATA[" in etree.tostring(node)
            node.text = etree.CDATA(rewritten) if cdata else rewritten
            changed = True
    return changed


def _remove_keeping_tail(node: etree._Element) -> None:
    parent = node.getparent()
    if parent is None:
        return
    if node.tail:
        previous = node.getprevious()
        if previous is not None:
            previous.tail = (previous.tail or "") + node.tail
        else:
            parent.text = (parent.text or "") + node.tail
    parent.remove(node)


def _ensure_body(tree: etree._ElementTree) -> bool:
    """Give a chapter written without <body>, or with <body> as its root, the usual <html><body> shape.

    HTML readers show such chapters, so their text is translated like any other instead of being skipped.
    """
    root = tree.getroot()
    namespace = etree.QName(root).namespace

    def tag(local: str) -> str:
        return f"{{{namespace}}}{local}" if namespace else local

    if _name(root) == "body":
        html = etree.Element(tag("html"), nsmap=root.nsmap)
        tree._setroot(html)
        html.append(root)
        return True
    if _name(root) != "html" or root.find("./{*}body") is not None:
        return False
    head = root.find("./{*}head")
    loose = (head.tail if head is not None else root.text) or ""
    children = [child for child in root if child is not head]
    if not loose.strip() and not any(isinstance(child.tag, str) for child in children):
        return False
    if head is not None:
        head.tail = None
    else:
        root.text = None
    body = etree.SubElement(root, tag("body"))
    body.text = loose or None
    for child in children:
        body.append(child)
    return True


def _strip_ruby_annotations(root: etree._Element) -> None:
    """Drop pinyin and other ruby annotations over Chinese text: the base text is replaced by Russian."""
    annotations = {"rt", "rp", "rtc"}
    for ruby in list(root.iter("{*}ruby")):
        notes = [node for node in ruby.iter() if _name(node) in annotations
                 and not any(_name(parent) in annotations for parent in node.iterancestors() if parent is not ruby)]
        if not notes:
            continue
        base = "".join(ruby.xpath('.//text()[not(ancestor::*[local-name()="rt" or local-name()="rp" '
                                  'or local-name()="rtc"])]'))
        if HAN.search(base):
            for node in notes:
                _remove_keeping_tail(node)


def _plain_text(node: etree._Element) -> etree._Element | None:
    """The element with the whole text of a paragraph, maybe an empty one, that has no markup but a <span> around it."""
    if _name(node) != "p":
        return None
    while len(node) == 1 and not (node.text or "").strip() and not (node[0].tail or "").strip() and _name(node[0]) in ("span", "font"):
        node = node[0]
    return node if not len(node) else None


def _join_cut_paragraphs(root: etree._Element) -> bool:
    """Put together the paragraphs of a book made from a PDF or a wrapped TXT, where every line became a <p> of its own."""
    joined = False
    for parent in {node.getparent() for node in root.iter("{*}p")}:
        run: list[etree._Element] = []
        for child in [*(parent if parent is not None else ()), None]:
            if child is not None and (holder := _plain_text(child)) is not None:
                run.append(holder)
                continue
            if len(run) >= 20:
                paragraphs = [next(node for node in (holder, *holder.iterancestors()) if node.getparent() is parent) for holder in run]
                # A link may lead to such a paragraph.
                named = {index for index, node in enumerate(paragraphs)
                         if any(element.get("id") or element.get(XML_ID) for element in node.iter())}
                lines = [holder.text or "" for holder in run]
                pages = (page_lines(lines) or set()) - named
                kept = [index for index in range(len(run)) if index not in pages]
                gone = pages
                for start, end in _txt_segments([lines[index] for index in kept], None).items():
                    first = run[kept[start]]
                    for index in kept[start + 1:end]:
                        if index in named:
                            break
                        first.text = _txt_join([(first.text or "").rstrip(), lines[index].strip()])
                        gone.add(index)
                for index in gone:
                    _remove_keeping_tail(paragraphs[index])
                joined = joined or bool(gone)
            run = []
    return _join_cut_breaks(root) or joined


def _join_cut_breaks(root: etree._Element) -> bool:
    """The same for lines of a fixed length that <br/> parts inside one element."""
    joined = False
    for node in {line.getparent() for line in root.iter("{*}br")}:
        breaks = list(node) if node is not None else []
        if node is None or len(breaks) < 20 or any(_name(child) != "br" for child in breaks):
            continue
        lines = [node.text or "", *(line.tail or "" for line in breaks)]
        segments = _txt_segments(lines, None)
        if all(end - start == 1 for start, end in segments.items()):
            continue
        for start, end in segments.items():
            text = _txt_join([lines[start].rstrip(), *(line.strip() for line in lines[start + 1:end])])
            for line in breaks[start:end - 1]:
                node.remove(line)
            if start:
                breaks[start - 1].tail = text
            else:
                node.text = text
        joined = True
    return joined


def _encrypted_resources(archive: zipfile.ZipFile, read_markup: Callable[[str], bytes]) -> tuple[set[str], bool]:
    name = "META-INF/encryption.xml"
    protected = "META-INF/rights.xml" in archive.NameToInfo
    if name not in archive.NameToInfo:
        return set(), protected
    try:
        tree = _xml(read_markup(name), name=name)
    except ValueError:
        return set(), True
    encrypted = set()
    for data in tree.iter("{*}EncryptedData"):
        method = data.find("{*}EncryptionMethod")
        if method is not None and method.get("Algorithm", "") in FONT_OBFUSCATION:
            continue
        for reference in data.iter("{*}CipherReference"):
            if uri := reference.get("URI"):
                encrypted.add(unicodedata.normalize("NFC", unquote(uri).lstrip("/")))
    return encrypted, protected or bool(encrypted)


def _looks_binary(data: bytes) -> bool:
    head = data[:4096]
    if b"\x00" in head and not head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return True
    if XML_DECLARED_ENCODING.match(data) is not None:
        return False
    # Encrypted bytes fail as UTF-8 almost everywhere; a page with one stray byte is text with a typo.
    head = head[:-4] if len(head) > 4 else head
    # A handful of bad bytes is a damaged page, which libxml2 reports with its position, not protection.
    return _mostly_not_utf8(head) and _utf8_breaks(head)[0] >= 16


def _appended_page(heading: str, paragraphs: list[str]) -> etree._ElementTree:
    """A page of an EPUB for text that the original lacks. It names no style sheet: those of a book are its own."""
    html = etree.Element(XHTML + "html", {"lang": "ru", XML_LANG: "ru"}, nsmap={None: XHTML[1:-1]})
    etree.SubElement(etree.SubElement(html, XHTML + "head"), XHTML + "title").text = heading
    body = etree.SubElement(html, XHTML + "body")
    for tag, text in [("h1", heading), *(("p", text) for text in paragraphs)]:
        etree.SubElement(body, XHTML + tag).text = text
    return html.getroottree()


def _epub(path: Path, *, with_chapters: bool) -> Book:
    documents: dict[str, etree._ElementTree] = {}
    rewritten: set[str] = set()
    xhtml_documents: set[str] = set()
    stylesheets: set[str] = set()
    # The families of the book's own sheets that draw Russian letters like Chinese characters.
    faces: set[str] = set()
    sections: list[list[Unit]] = []
    narrative_sections = set()
    chapter_regions = []
    chapter_starts = {}

    with path.open("rb") as stream, _checked_zip(stream) as archive:
        version = _file_version(stream)
        if len(archive.infolist()) > MAX_EPUB_ENTRIES:
            raise ValueError("EPUB содержит больше 20 000 ресурсов.")
        names = archive.namelist()
        if sum(info.file_size for info in archive.infolist()) > MAX_EPUB_EXPANDED:
            raise ValueError("Распакованный EPUB превышает 512 МиБ.")
        if any(info.flag_bits & 1 for info in archive.infolist()):
            raise ValueError("Зашифрованные EPUB не поддерживаются.")
        _verify_entries(archive, "EPUB")

        markup_size = 0

        def read_markup(name: str, limit: int = MAX_EPUB_MARKUP, referrer: str = "") -> bytes:
            nonlocal markup_size
            info = archive.NameToInfo.get(name)
            if info is None:
                raise ValueError(f"В EPUB нет файла {name}" + (f", на который ссылается {referrer}." if referrer else "."))
            if name in encrypted:
                raise ValueError(f"Книга защищена DRM: файл {name} зашифрован. Книги с DRM не поддерживаются.")
            size = info.file_size
            if size > limit:
                raise ValueError(f"Файл разметки EPUB слишком большой: {name}")
            markup_size += size
            if markup_size > MAX_EPUB_TOTAL_MARKUP:
                raise ValueError("Суммарный объём разбираемой разметки EPUB превышает 128 МиБ.")
            return archive.read(info)

        def parse_markup(name: str, *, xhtml: bool = False, referrer: str = "") -> etree._ElementTree:
            data = read_markup(name, referrer=referrer)
            try:
                return _xml(data, xhtml=xhtml, name=name)
            except ValueError as exc:
                if isinstance(exc.__cause__, etree.XMLSyntaxError) and (protected or _looks_binary(data)):
                    raise ValueError(f"Не удалось прочитать файл {name}: он зашифрован или повреждён. "
                                     "Возможно, книга защищена DRM: такие книги не поддерживаются.") from exc
                raise

        def embedded_faces(sheet: str) -> set[str]:
            info = archive.NameToInfo[sheet]
            data = archive.read(info) if info.file_size <= MAX_EPUB_MARKUP else b""
            if b"@font-face" not in data.lower():
                return set()

            def spaced(url: str) -> bool:
                try:
                    font = archive.NameToInfo.get(_href(sheet, url))
                    return font is not None and font.file_size <= MAX_FONT_SIZE and spaced_cyrillic(archive.read(font))
                except (ValueError, zipfile.BadZipFile, zlib.error, lzma.LZMAError, EOFError, RuntimeError, OSError):
                    return False

            try:
                css = data.decode("utf-8-sig")
            except UnicodeError:
                css = data.decode("gb18030", "replace")
            return _chinese_faces(css, spaced)

        encrypted: set[str] = set()
        if len(set(names)) != len(names):
            raise ValueError("В EPUB обнаружены повторяющиеся имена файлов.")
        encrypted, protected = _encrypted_resources(archive, read_markup)
        # Readers accept a missing mimetype or one with a line break; the copy always gets an exact one.
        if "mimetype" in archive.NameToInfo and read_markup("mimetype", 64).strip() != b"application/epub+zip":
            raise ValueError("Некорректный MIME-тип EPUB: файл mimetype должен содержать application/epub+zip.")
        if "META-INF/container.xml" not in archive.NameToInfo:
            raise ValueError("В EPUB нет файла META-INF/container.xml: это не EPUB или архив повреждён.")
        container = parse_markup("META-INF/container.xml")
        rootfiles = container.findall(".//{*}rootfile")
        # A container may also list other renditions, such as a PDF; the EPUB package is the one to read.
        rootfile = next((node for node in rootfiles if _media_type(node) == "application/oebps-package+xml"),
                        rootfiles[0] if rootfiles else None)
        if rootfile is None or not rootfile.get("full-path"):
            raise ValueError("В EPUB отсутствует путь к файлу пакета.")
        package_name = unicodedata.normalize("NFC", rootfile.get("full-path"))
        package = documents[package_name] = parse_markup(package_name, referrer="META-INF/container.xml")
        rewritten.add(package_name)
        _language(package.getroot(), whole_book=True)
        manifest = {}
        for item in package.findall("./{*}manifest/{*}item"):
            # Readers open the first of two items with one id; translating only the last would leave a chapter.
            if item.get("id") in manifest:
                raise ValueError(f"В manifest EPUB повторяется id {item.get('id')!r}. Исправьте файл пакета "
                                 f"{package_name}: у каждого файла должен быть свой id.")
            manifest[item.get("id")] = item
        # macOS packers store decomposed names. When the manifest spells them the same way, so do the output's.
        decomposed = _manifest_spellings(archive, manifest.values())
        spine_node = package.find("./{*}spine")
        spine = package.findall("./{*}spine/{*}itemref")
        if not manifest or not spine or None in manifest or any(not ref.get("idref") for ref in spine):
            raise ValueError("В EPUB отсутствует manifest или spine.")
        assert spine_node is not None
        # A Russian book reads left to right even when the Chinese edition was typeset vertically.
        if spine_node.get("page-progression-direction", "").strip().lower() == "rtl":
            spine_node.set("page-progression-direction", "ltr")
        metadata = package.find("./{*}metadata")
        if metadata is not None:
            metadata_units = _xml_units(child for child in metadata if child.tag in EPUB_METADATA or (
                _name(child) == "meta" and child.get("property") == "belongs-to-collection"))
            for meta in metadata.iter("{*}meta"):
                name_attribute = meta.get("name", "")
                if name_attribute == "primary-writing-mode" and meta.get("content", "").strip() in {
                        "vertical-rl", "vertical-lr", "horizontal-rl"}:
                    meta.set("content", "horizontal-lr")
                elif name_attribute == "calibre:series" and HAN.search(meta.get("content", "")):
                    metadata_units.append(Unit(meta.get("content", "").strip(), partial(meta.set, "content")))
            sections.append(metadata_units)
            _drop_chinese_sort_keys(metadata)
            # The Russian title and author would otherwise inherit a Chinese language from the wrapper.
            _language(metadata, whole_book=True)
            languages = metadata.findall(DC + "language")
            for index, language in enumerate(languages):
                if _chinese_language(language.text or "") or index == 0 and _undetermined_language(language.text or ""):
                    language.text = "ru"
            if not languages:
                # Readers pick hyphenation and a voice by this tag; the package requires one.
                etree.SubElement(metadata, DC + "language").text = "ru"
        guide_units = [
            Unit(reference.get("title", "").strip(), partial(reference.set, "title"))
            for reference in package.findall("./{*}guide/{*}reference") if HAN.search(reference.get("title", ""))
        ]
        if guide_units:
            sections.append(guide_units)

        spine_resources = []
        linear_resources = set()
        unreadable = []
        for ref in spine:
            identifier = ref.get("idref")
            if identifier not in manifest:
                raise ValueError(f"В порядке чтения EPUB указан раздел {identifier!r}, которого нет в manifest. "
                                 f"Исправьте файл пакета {package_name}.")
            visited = set()
            while identifier in manifest and identifier not in visited:
                visited.add(identifier)
                item = manifest[identifier]
                if _media_type(item) in EPUB_XHTML_TYPES | {"image/svg+xml"}:
                    spine_resources.append(identifier)
                    if ref.get("linear") != "no":
                        linear_resources.add(identifier)
                    break
                identifier = item.get("fallback")
            else:
                # A cover picture or another file with no text is copied as it is; there is nothing to translate.
                unreadable.append(ref.get("idref"))
        if not spine_resources:
            raise ValueError(f"Неподдерживаемый раздел в порядке чтения EPUB: {', '.join(unreadable)}. "
                             "В книге нет разделов XHTML или SVG.")

        for item in manifest.values():
            if _media_type(item) == "text/css":
                with contextlib.suppress(ValueError):
                    if (name := _href(package_name, item.get("href", ""))) in archive.NameToInfo and name not in encrypted:
                        faces |= embedded_faces(name)

        resources = {}
        for identifier in dict.fromkeys(spine_resources + list(manifest)):
            if identifier not in manifest:
                raise ValueError(f"Неразрешённый idref в EPUB: {identifier}")
            item = manifest[identifier]
            media_type = _media_type(item)
            if media_type == "text/css":
                with contextlib.suppress(ValueError):
                    if (name := _href(package_name, item.get("href", ""))) in archive.NameToInfo:
                        stylesheets.add(name)
                continue
            if media_type not in EPUB_XHTML_TYPES | {"application/x-dtbncx+xml"} and not (
                media_type == "image/svg+xml" and identifier in spine_resources
            ):
                continue
            if identifier not in spine_resources:
                # A broken or remote auxiliary item should not stop the book: there is nothing to translate in it.
                try:
                    name = _href(package_name, item.get("href", ""))
                except ValueError:
                    continue
                if name not in archive.NameToInfo:
                    continue
            else:
                name = _href(package_name, item.get("href", ""))
            if name in documents:
                continue
            xhtml = media_type in EPUB_XHTML_TYPES
            tree = documents[name] = parse_markup(name, xhtml=xhtml, referrer=package_name)
            if xhtml:
                xhtml_documents.add(name)
                _strip_ruby_annotations(tree.getroot())
                if _ensure_body(tree) | _join_cut_paragraphs(tree.getroot()):
                    rewritten.add(name)
            if (xhtml or media_type == "image/svg+xml") and _horizontal_markup(tree.getroot(), faces):
                rewritten.add(name)
            resources[name] = (identifier, media_type, tree)

        def navigation_document(identifier: str) -> bool:
            return "nav" in manifest[identifier].get("properties", "").split()

        reading = {}
        ncx_id = spine_node.get("toc")
        if ncx_id is None:
            # Some packers list the NCX in the manifest but leave out spine@toc; a single NCX is still the table.
            tables = [identifier for identifier, media_type, _ in resources.values()
                      if media_type == "application/x-dtbncx+xml"]
            ncx_id = tables[0] if len(tables) == 1 else None
        navigation_links = []
        ncx_links = []
        if with_chapters:
            for name, (identifier, media_type, tree) in resources.items():
                if navigation_document(identifier):
                    navigation_links.extend(_epub_toc_links(name, tree, navigation=True))
                elif media_type == "application/x-dtbncx+xml" and identifier == ncx_id:
                    ncx_links.extend(_epub_toc_links(name, tree, navigation=False))
                if identifier in linear_resources:
                    root = tree.getroot()
                    body = root if media_type == "image/svg+xml" else root.find("{*}body")
                    if body is not None:
                        reading[name] = body

        targets = _epub_chapter_targets(ncx_links, reading)
        for name, entries in _epub_chapter_targets(navigation_links, reading).items():
            # NAV supplies the label and anchor for entries found in both tables.
            nav_headings = {_epub_target_heading(node, label) for node, label in entries.items()}
            nav_headings.discard(None)
            supplemental = {node: label for node, label in targets.get(name, {}).items()
                            if node not in entries and _epub_target_heading(node, label) not in nav_headings}
            targets[name] = {**supplemental, **entries}
        listed_headings = {
            heading for entries in targets.values() for target, label in entries.items()
            if (heading := _epub_target_heading(target, label)) is not None
        }
        chapter_levels = {_name(heading) for heading in listed_headings}
        # A short label such as 山雨 can stand for the heading 第一节 山雨, so the headings count too.
        listed_titles = [*(label for entries in targets.values() for label in entries.values()),
                         *map(_element_title, listed_headings)]
        listed_kinds = frozenset(match.group(2) for title in listed_titles if (match := _numbered_heading(title.strip())))
        book_titles = {_heading_key(" ".join("".join(node.itertext()).split()))
                       for node in (metadata.findall(DC + "title") if metadata is not None else ())}
        headed = not targets and any(_epub_headings(page) for page in reading.values() if _name(page) != "svg")
        # Tables of contents and landmarks are translated after the book: they are never part of a chapter,
        # and a sample then starts with the story rather than with a list of titles.
        navigation_sections = []
        table_units: list[Unit] = []
        book_lines: list[Unit] = []
        title_labels: list[Unit] = []
        for name, (identifier, media_type, tree) in resources.items():
            if identifier in linear_resources and not navigation_document(identifier):
                narrative_sections.add(len(sections))
            root = tree.getroot()
            body = reading.get(name)
            headings = {}
            positions = None
            if body is not None:
                title = (_element_title(root.find("./{*}head/{*}title")) or posixpath.basename(name))
                headings = _epub_document_chapters(body, title, targets.get(name, {}), toc_available=bool(targets),
                                                    listed_headings=listed_headings, chapter_levels=chapter_levels,
                                                    listed_kinds=listed_kinds,
                                                    continuation=_heading_key(title) in book_titles
                                                    or headed and _numbered_heading(title.strip()) is None)
                positions = dict.fromkeys([body, *headings], -1)
            index = len(sections)
            # A page without Chinese text, such as a cover, still gets the Russian language of the book.
            if media_type == "application/x-dtbncx+xml":
                # The labels inherit a language from docTitle, navLabel and the rest of the table.
                if any([_language(node, whole_book=node is root) for node in root.iter("{*}*")]):
                    rewritten.add(name)
                sections.append(_xml_units(root.findall(".//{*}text")))
                table_units.extend(sections[index])
                if (doc_title := root.find("./{*}docTitle/{*}text")) is not None:
                    shown = " ".join("".join(doc_title.itertext()).split())
                    title_labels.extend(unit for unit in sections[index] if _mirror_key(unit) == shown)
            elif media_type == "image/svg+xml":
                if _name(root) != "svg":
                    raise ValueError(f"Раздел EPUB с типом SVG не содержит SVG: {name}")
                sections.append(_svg_units(root, positions))
            else:
                page_body = root.find("./{*}body")
                if (_language(root, whole_book=True) | _language_meta(root)
                        | (page_body is not None and _language(page_body, whole_book=True))):
                    rewritten.add(name)
                navigation = [node for node in root.iter("{*}nav") if _epub_navigation(node)
                              and not any(_epub_navigation(parent) for parent in node.iterancestors())]
                marks = positions if positions is not None or page_body is None else {page_body: -1}
                sections.append(_xml_units([*root.findall("./{*}head/{*}title"), *root.findall("./{*}body")],
                                           xhtml=True, positions=marks, excluded=set(navigation)))
                if (marks is not None and page_body is not None and marks[page_body] >= 0
                        and identifier in linear_resources and not navigation_document(identifier)):
                    # The page title in <head> is left out: it often repeats the heading word for word.
                    book_lines.extend(sections[index][marks[page_body]:])
                if units := _xml_units(navigation, xhtml=True):
                    navigation_sections.append(units)
                    table_units.extend(units)
                    rewritten.add(name)
            if sections[index]:
                rewritten.add(name)
            if positions is not None:
                chapter_regions.append((index, positions[body], len(sections[index])))
                chapter_starts.update({(index, positions[node]): label for node, label in headings.items()})
        sections.extend(navigation_sections)
        spared: set[int] = set()
        tied = _mirror_table_labels(book_lines, table_units, spared=spared)
        if metadata is not None and title_labels:
            # The title of the NCX is the book's title, so it reads as dc:title does.
            titles = {" ".join("".join(title.itertext()).split()) for title in metadata.findall(DC + "title")}
            _mirror_table_labels([unit for unit in metadata_units if _mirror_key(unit) in titles], title_labels,
                                 skip=frozenset(tied))
        sections[:] = [[unit for unit in section if id(unit) not in spared] for section in sections]

    added: list[str] = []

    def append(heading: str, paragraphs: list[str]) -> None:
        folder = posixpath.dirname(package_name)
        taken = {name.casefold() for name in (*names, *added)}
        identifiers = {node.get("id") for node in package.iter("{*}*")}
        stem = next(stem for number in count(1) if (stem := f"ai-translator-{number}") not in identifiers
                    and posixpath.join(folder, f"{stem}.xhtml").casefold() not in taken)
        name = posixpath.join(folder, f"{stem}.xhtml")
        page = _appended_page(heading, paragraphs)
        documents[name] = page
        xhtml_documents.add(name)
        added.append(name)

        def add(parent: etree._Element, tag: str, text: str | None = None, **attributes: str) -> etree._Element:
            node = etree.SubElement(parent, etree.QName(etree.QName(parent).namespace, tag).text, attributes)
            node.text = text
            return node

        add(package.find("./{*}manifest"), "item", id=stem, href=f"{stem}.xhtml", **{"media-type": "application/xhtml+xml"})
        add(spine_node, "itemref", idref=stem)
        for table, (identifier, media_type, tree) in resources.items():
            href = quote(posixpath.relpath(name, posixpath.dirname(table) or "."))
            if media_type == "application/x-dtbncx+xml":
                points = tree.find("./{*}navMap")
                if points is None:
                    continue
                orders = [int(point.get("playOrder")) for point in points.iter("{*}navPoint") if (point.get("playOrder") or "").isdigit()]
                point = add(points, "navPoint", id=stem, **({"playOrder": str(max(orders) + 1)} if orders else {}))
                add(add(point, "navLabel"), "text", heading)
                add(point, "content", src=href)
            elif navigation_document(identifier):
                contents = next((nav for nav in tree.iter("{*}nav") if "toc" in nav.get(EPUB_TYPE, "").split()), None)
                items = contents.find("./{*}ol") if contents is not None else None
                if items is None:
                    continue
                add(add(items, "li"), "a", heading, href=href)
            else:
                continue
            rewritten.add(table)

    def _spelled(info: zipfile.ZipInfo) -> zipfile.ZipInfo:
        if info.filename not in decomposed:
            return info
        renamed = copy.copy(info)
        renamed.filename = _decoded_spelling(info)
        return renamed

    def write(output: Path) -> None:
        with path.open("rb") as stream:
            if _file_version(stream) != version:
                raise ValueError("Исходный EPUB изменился. Повторите команду с обновлённой книгой.")
            if not any(sections):
                with output.open("wb") as destination:
                    shutil.copyfileobj(stream, destination)
            else:
                with _checked_zip(stream) as source, zipfile.ZipFile(output, "w") as target:
                    # The date of the original entry, so a rerun from the cache writes the same file.
                    original = source.NameToInfo.get("mimetype")
                    mimetype = zipfile.ZipInfo("mimetype", original.date_time if original else (1980, 1, 1, 0, 0, 0))
                    target.writestr(mimetype, b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
                    for info in map(_original_name, source.infolist()):
                        name = info.filename
                        if name == "mimetype":
                            continue
                        if name in rewritten:
                            target.writestr(_spelled(info), _serialize(documents[name], xhtml=name in xhtml_documents))
                        elif name in stylesheets and info.file_size <= MAX_EPUB_MARKUP:
                            target.writestr(_spelled(info), _horizontal_stylesheet(source.read(info), faces))
                        else:
                            # Untouched documents keep their bytes: a rewrite would only change their formatting.
                            with source.open(info) as resource, target.open(_spelled(info), "w") as duplicate:
                                shutil.copyfileobj(resource, duplicate, length=1024 * 1024)
                    for name in added:
                        target.writestr(zipfile.ZipInfo(name, mimetype.date_time), _serialize(documents[name], xhtml=True),
                                        compress_type=zipfile.ZIP_DEFLATED)
                    target.comment = source.comment
            if _file_version(stream) != version:
                raise ValueError("Исходный EPUB изменился во время записи результата.")

    return Book(sections, write, frozenset(narrative_sections), _chapter_catalog(chapter_regions, chapter_starts), append=append)


# A shorter repeat is a refrain or a recalled scene; a longer one is a chapter that a downloaded file holds twice.
REPEATED_CHARACTERS = 500


def repeated_passages(book: Book) -> list[tuple[str, int]]:
    """Opening and number of Chinese characters of every passage that repeats an earlier one word for word."""
    texts = [unit.visible_text(unit.source).strip() for section in book.sections for unit in section]
    amounts = [len(HAN.findall(text)) for text in texts]
    places: dict[str, int] = {}
    found = []
    position = 0
    while position < len(texts):
        earlier = places.get(texts[position])
        length = 0
        if earlier is not None:
            while (earlier + length < position and position + length < len(texts)
                   and texts[earlier + length] == texts[position + length]):
                length += 1
        repeated = sum(amounts[position:position + length])
        if repeated >= REPEATED_CHARACTERS:
            found.append((" ".join(texts[position].split())[:40], repeated))
            position += length
            continue
        if amounts[position] >= 8:
            # A short line, such as a sound or a one-word answer, occurs everywhere and marks no passage.
            places.setdefault(texts[position], position)
        position += 1
    return found


# What to do with a book in another format; the names are those of the files readers actually have.
_PAGES = {".html", ".htm", ".xhtml", ".shtml"}
_EBOOKS = {".mobi", ".azw", ".azw3", ".pdf", ".doc", ".docx", ".rtf", ".odt", ".djvu", ".lit", ".chm", ".umd"}
_PLAIN_TEXT = {".md", ".text", ".log", ".srt", ""}


def unsupported_format(path: Path) -> str:
    message = "Поддерживаются файлы TXT, EPUB, FB2 и FB2.ZIP."
    if path.is_dir():
        return f"{path} — папка. Главы из файлов TXT или сохранённых страниц HTML соберёт в одну книгу команда ai-translator join."
    suffix = path.suffix.lower()
    if suffix in _EBOOKS:
        return f"{message} Преобразуйте {suffix[1:].upper()} в EPUB, например программой Calibre."
    if suffix in _PAGES:
        return f"{message} Сохранённые страницы сайта положите в папку: в одну книгу их соберёт команда ai-translator join."
    if suffix in _PLAIN_TEXT:
        return f"{message} Обычный текст сохраните с расширением .txt."
    if suffix in (".zip", ".rar", ".7z"):
        return f"{message} Распакуйте архив и выберите книгу из него."
    return message


def read_book(path: Path, encoding: str | None = None, *, with_chapters: bool = False,
              txt_map: Path | None = None, skip_site_lines: bool = False) -> Book:
    suffix = ".fb2.zip" if path.name.lower().endswith(".fb2.zip") else path.suffix.lower()
    if suffix in (".txt", ".fb2", ".epub", ".fb2.zip") and not path.is_file():
        raise ValueError(f"Нужен обычный файл книги: {path}" if path.exists() or path.is_symlink()
                         else f"Файл книги не найден: {path}")
    if suffix == ".txt":
        return _txt(path, encoding, with_chapters=with_chapters, txt_map=txt_map, skip_site_lines=skip_site_lines)
    if txt_map is not None:
        raise ValueError("--txt-map применяется только к TXT.")
    if encoding:
        raise ValueError("--encoding применяется только к TXT.")
    reader = {".fb2": _fb2, ".fb2.zip": _fb2_zip, ".epub": _epub}.get(suffix)
    if reader is None:
        raise ValueError(unsupported_format(path))
    book = _marked_site_lines(reader(path, with_chapters=with_chapters), skip_site_lines)
    for unit in (unit for section in book.sections for unit in section):
        if unit.show_original is not None:
            unit.replace = partial(_typeset, unit.replace)
    if (append := book.append) is not None:
        book.append = lambda title, lines: append(title, list(map(typeset, lines)))
    return book


def _marked_site_lines(book: Book, skip: bool) -> Book:
    """The paragraphs of an EPUB or an FB2 that a site added; ``skip`` leaves them empty in the file and out of the book."""
    # A paragraph with links, notes or pictures inside keeps its place whatever it says.
    plain = [unit for section in book.sections for unit in section if unit.show_original is not None and not unit.markup_markers
             and not unit.link_labels and not unit.positioned_labels]
    added = {id(unit) for unit in plain if site_line(unit.source)}
    inside = {id(unit): words for unit in plain if id(unit) not in added and (words := without_site_words(unit.source))[1]}
    book.site_lines = (*(unit.source.strip() for unit in plain if id(unit) in added), *(text for _, found in inside.values() for text in found))
    if skip and inside:
        book.sections = [[replace(unit, source=inside[id(unit)][0].strip()) if id(unit) in inside else unit for unit in section]
                         for section in book.sections]
    if not skip or not added:
        return book
    kept = []
    for section in book.sections:
        # How many paragraphs stay before each place, for the borders of the chapters.
        before = [0]
        for unit in section:
            before.append(before[-1] + (id(unit) not in added))
            if id(unit) in added:
                unit.replace("")
        kept.append(before)
    book.sections = [[unit for unit in section if id(unit) not in added] for section in book.sections]
    book.chapters = tuple(Chapter(chapter.title, tuple((section, kept[section][start], kept[section][end]) for section, start, end in chapter.spans))
                          for chapter in book.chapters)
    return book


def _typeset(write: Callable[[str], None], text: str) -> None:
    write(typeset(text))
