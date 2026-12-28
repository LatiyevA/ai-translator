"""The story of a saved web page: its heading and its paragraphs, without the menu and the notes of the site."""

import email
import re
import zipfile
import zlib
from collections.abc import Callable
from pathlib import Path

from lxml import etree

from .contents import disguised
from .kindle import KINDLE, kindle_cover, kindle_page
from .markdown import MARKDOWN, markdown_lines
from .markup import HAN, HEADING, LEGACY_XML_ENCODINGS, _name, note_lines, read_drawn_characters, shifted
from .old_word import NEW_WORD, OLD_WORD, SIGNATURE, old_word_lines
from .pdf import pdf_lines
from .rich_text import odt_lines, rtf_lines
from .txt_reading import _from_page, russian_text
from .txt_structure import site_line, txt_auto_title
from .unseen import drop_unseen
from .word_numbers import Numbers

# Books rather than pages of a site: they have no menu, and nothing of theirs is left out.
EBOOKS = KINDLE | {".pdf"}
ODT = frozenset({".odt", ".ott"})
DOCUMENTS = EBOOKS | MARKDOWN | OLD_WORD | NEW_WORD | ODT | {".rtf"}
# A page with its pictures in one file, as browsers of phones save it.
_WHOLE_PAGES = frozenset({".mhtml", ".mht"})
PAGES = _WHOLE_PAGES | {".html", ".htm", ".xhtml", ".shtml"}
PAGE_SUFFIXES = DOCUMENTS | PAGES
_TITLE_PAGE = 12
_MAX_PAGE = 32 * 1024 * 1024
_RUSSIAN = re.compile("[А-Яа-яЁё]")
_LETTER = re.compile("[А-Яа-яЁё\u3400-\u9fff]")
_CHARSET = re.compile(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?\s*([A-Za-z0-9_-]+)", re.IGNORECASE)
_NOT_STORY = frozenset("script style noscript template iframe svg nav aside footer form button select option textarea head rt rp rtc".split())
# «ad», «ad-top», «comments»: blocks that a site names for what they are.
_ASIDE = re.compile(r"(?:^|[\s_-])(?:ads?|adv|advert\w*|adsbygoogle|banner|recommend\w*|related|comments?|breadcrumbs?|share|toolbar|pagination|pager|copyright)(?=$|[\s_-])", re.IGNORECASE)
_LINES = frozenset("p div br h1 h2 h3 h4 h5 h6 li ul ol dl dd dt tr table section article main blockquote header hr center pre details summary figcaption".split())
# Stands in the text for a character that the page has as a picture alone.
_UNKNOWN = "□"
_HEADINGS = ("h1", "h2", "h3")
_BEFORE_HEADING = HEADING + " \u00a0\u3000"
# A longer line in the look of a heading is a sentence that the author wanted to stand out.
_LONGEST_NAME = 60
# 第十二章 初见_雪夜_笔趣阁
_TITLE_PARTS = re.compile(r"\s*[_|–—»>]\s*|\s+-\s+|(?<=[\u4e00-\u9fff])-(?=[\u4e00-\u9fff])")


def _page(path: Path) -> str:
    data = path.read_bytes()
    if path.suffix.lower() not in _WHOLE_PAGES:
        return _decoded(data)
    message = email.message_from_bytes(data)
    pages = []
    for part in message.walk():
        if part.get_content_type() in ("text/html", "application/xhtml+xml") and isinstance(content := part.get_payload(decode=True), bytes):
            pages.append(_decoded(content, part.get_param("charset")))
    if not pages:
        raise ValueError(f"{path.name} не похож на сохранённую страницу сайта.")
    # The frames of the advertisements are pages too.
    return max(pages, key=lambda page: len(HAN.findall(page)) + len(_RUSSIAN.findall(page)))


def kept_pictures(path: Path) -> dict[str, bytes]:
    """The pictures that a page in one file has inside, by their addresses."""
    if path.suffix.lower() not in _WHOLE_PAGES:
        return {}
    found: dict[str, bytes] = {}
    for part in email.message_from_bytes(path.read_bytes()).walk():
        if part.get_content_maintype() == "image" and isinstance(data := part.get_payload(decode=True), bytes):
            for name in (part.get("Content-Location"), f"cid:{str(part.get('Content-ID', '')).strip('<> ')}"):
                if name:
                    found.setdefault("".join(str(name).split()), data)
    return found


def _decoded(data: bytes, said: object = None) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    declared = _CHARSET.search(data[:4096])
    name = declared[1].decode("ascii").lower().replace("_", "-") if declared else said.lower().replace("_", "-") if isinstance(said, str) else "utf-8"
    try:
        # A site often names another encoding than its server sent, and a browser saves in UTF-8.
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        if (russian := russian_text(data)) is not None:
            return russian
        for encoding in LEGACY_XML_ENCODINGS.get(name, ("gb18030", "cp950")):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    return data.decode(LEGACY_XML_ENCODINGS.get(name, ("gb18030",))[0], "replace")



def _own_text(node: etree._Element, letters: re.Pattern[str] = HAN) -> int:
    """The characters of the story, Chinese ones as a rule, that stand in the element itself or in its paragraphs; those of links count against it."""
    amount = len(letters.findall(node.text or "")) + sum(len(letters.findall(child.tail or "")) for child in node)
    for child in node:
        name = _name(child)
        text = "".join(child.itertext()) if isinstance(child.tag, str) else ""
        if name == "a":
            amount -= len(letters.findall(text))
        elif name in ("p", "span", "font", "b", "strong", "em", "i") or name == "div" and not any(_name(inner) in _LINES - {"br"} for inner in child):
            amount += len(letters.findall(text)) - 2 * sum(len(letters.findall("".join(link.itertext()))) for link in child.iter("a"))
    return amount


def _lines(node: etree._Element, marked: bool = False) -> list[str]:
    parts: list[str] = []
    # Tags that a page forgets to close stand in one another by the thousand, too deep for a call in a call.
    ahead: list[etree._Element | str] = [node]
    # A page of plain text has its line breaks as they are.
    plain = {inner for block in node.iter("pre") for inner in block.iter()}

    def spaced(text: str | None, printed: bool) -> str:
        return (text or "").replace("\r", "") if printed else re.sub(r"[ \t\r\n]+", " ", text or "")

    while ahead:
        element = ahead.pop()
        if isinstance(element, str):
            parts.append(element)
            continue
        if _name(element) in ("sup", "sub"):
            text = "".join(element.itertext())
            if (small := shifted("".join(parts[-6:]), text, lowered=_name(element) == "sub")) != text:
                parts.append(small)
                continue
        end = "\n" if _name(element) in _LINES else ""
        opening, closing = ("“", "”") if _name(element) == "q" else ("", " ") if _name(element) in ("td", "th") else (end, end)
        if marked and _name(element) in _HEADINGS:
            opening += HEADING * int(_name(element)[1])
        parts += [opening, spaced(element.text, element in plain)]
        ahead.append(closing)
        for child in reversed(element):
            ahead.append(spaced(child.tail, element in plain))
            if isinstance(child.tag, str) and _name(child) not in _NOT_STORY:
                ahead.append(child)
    return [line.strip(" \u00a0\u3000") for line in "".join(parts).split("\n")]


_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# What was struck out, the code of a field, and the older copy of a text box.
_NOT_PRINTED = frozenset(f"{_WORD}{name}" for name in ("del", "moveFrom", "instrText", "delText", "pPr", "sectPr", "rt")) | {
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"}


# The strict kind of the format has other names for the same elements.
_STRICT, _USUAL = b"http://purl.oclc.org/ooxml/wordprocessingml/main", _WORD[1:-1].encode()


def main_part(archive: zipfile.ZipFile) -> str:
    """Where the text of a DOCX is. Its folder names it, and Word on the web calls it word/document2.xml."""
    names = {info.filename.lower(): info for info in archive.infolist() if info.file_size <= _MAX_PAGE}
    if "word/document.xml" not in names and "_rels/.rels" in names:
        for link in _word_part(archive, names["_rels/.rels"]):
            if link.get("Type", "").endswith("/officeDocument"):
                return link.get("Target", "").lower().lstrip("/")
    return "word/document.xml"


def _word_part(archive: zipfile.ZipFile, entry: zipfile.ZipInfo) -> etree._Element:
    return etree.fromstring(archive.read(entry).replace(_STRICT, _USUAL), etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))


def _shift(run: etree._Element) -> int:
    """1 for raised text, -1 for lowered text and 0 for the line itself."""
    if (kind := run.find(f"{_WORD}rPr/{_WORD}vertAlign")) is not None:
        return {"superscript": 1, "subscript": -1}.get(kind.get(f"{_WORD}val", ""), 0)
    place = re.fullmatch(r"(-?)([0-9]+)", node.get(f"{_WORD}val", "")) if (node := run.find(f"{_WORD}rPr/{_WORD}position")) is not None else None
    return 0 if place is None or int(place[2]) == 0 else -1 if place[1] else 1


def word_cover(path: Path) -> bytes | None:
    """The picture that stands before all the text of a DOCX."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = {info.filename.lower(): info for info in archive.infolist() if info.file_size <= _MAX_PAGE}
            folder, _, main = main_part(archive).rpartition("/")
            root, links = (_word_part(archive, names[name]) for name in (f"{folder}/{main}", f"{folder}/_rels/{main}.rels"))
            for node in root.iter():
                if node.tag == f"{_WORD}t" and (node.text or "").strip():
                    return None
                if isinstance(node.tag, str) and node.tag.endswith("}blip"):
                    named = next((value for name, value in node.attrib.items() if name.endswith("}embed")), None)
                    target = next((link.get("Target", "") for link in links if link.get("Id") == named), "")
                    entry = names.get(target.lower().removeprefix("/") if target.startswith("/") else f"word/{target.lower()}")
                    return archive.read(entry) if entry is not None else None
    except (OSError, KeyError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError):
        pass
    return None


def word_credits(path: Path) -> tuple[str, str]:
    """The title and the author that the properties of a DOCX name. Word fills them in by itself, so the text has to say the same."""
    try:
        with zipfile.ZipFile(path) as archive:
            entry = next((info for info in archive.infolist() if info.filename.lower() == "docprops/core.xml" and info.file_size <= _MAX_PAGE), None)
            root = _word_part(archive, entry) if entry is not None else None
    except (OSError, zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError):
        root = None
    title, author = (" ".join((root.findtext(f"{{http://purl.org/dc/elements/1.1/}}{name}") or "").split()) if root is not None else "" for name in ("title", "creator"))
    return title, author


def word_lines(path: Path) -> list[str]:
    """The paragraphs of a DOCX as they are printed; an empty one stays, since it may part two scenes."""
    try:
        with zipfile.ZipFile(path) as archive:
            main = main_part(archive)
            entry = next((info for info in archive.infolist() if info.filename.lower() == main), None)
            if entry is None:
                raise ValueError(f"{path.name} не похож на документ Word.")
            if entry.file_size > _MAX_PAGE * 8:
                raise ValueError("Документ Word больше 256 МиБ.")
            root = _word_part(archive, entry)
            notes = {}
            beside = {info.filename.lower(): info for info in archive.infolist() if info.file_size <= _MAX_PAGE}
            numbering, styles = (_word_part(archive, beside[name]) if name in beside else None for name in ("word/numbering.xml", "word/styles.xml"))
            for kind in ("footnote", "endnote"):
                for info in archive.infolist():
                    if info.filename.lower() == f"word/{kind}s.xml" and info.file_size <= _MAX_PAGE:
                        notes.update({(kind, note.get(f"{_WORD}id")): " ".join("".join(note.itertext(f"{_WORD}t")).split())
                                      for note in _word_part(archive, info).iter(f"{_WORD}{kind}") if note.get(f"{_WORD}type") in (None, "normal")})
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, etree.XMLSyntaxError) as exc:
        raise ValueError(f"Документ {path.name} повреждён или закрыт паролем.") from exc
    parts: list[str] = []
    waiting: list[str] = []
    numbers = Numbers(numbering, styles)
    # Where the raised or lowered text begins that is still going on, and which of the two it is. Word keeps «[», «1» and «]» apart.
    small: tuple[int, int] | None = None

    def settle() -> None:
        nonlocal small
        if small is not None:
            start, shift = small
            parts[start:] = [shifted("".join(parts[max(0, start - 6):start]), "".join(parts[start:]), lowered=shift < 0)]
            small = None

    def visit(element: etree._Element) -> None:
        nonlocal small
        for node in element:
            if not isinstance(node.tag, str) or node.tag in _NOT_PRINTED:
                continue
            if node.tag == f"{_WORD}t":
                parts.append(node.text or "")
            elif node.tag in (f"{_WORD}footnoteReference", f"{_WORD}endnoteReference"):
                if note := notes.get((etree.QName(node).localname.removesuffix("Reference"), node.get(f"{_WORD}id"))):
                    waiting.append(note)
            elif node.tag == f"{_WORD}noBreakHyphen":
                parts.append("-")
            elif node.tag in (f"{_WORD}br", f"{_WORD}cr", f"{_WORD}tab"):
                parts.append(" " if node.tag.endswith("tab") else "\n")
            elif node.tag == f"{_WORD}r" and (hidden := node.find(f"{_WORD}rPr/{_WORD}vanish")) is not None and hidden.get(f"{_WORD}val") not in ("0", "false"):
                continue
            else:
                if node.tag == f"{_WORD}r" and (shift := _shift(node)) != (small[1] if small is not None else 0):
                    settle()
                    small = (len(parts), shift) if shift else None
                begun = len(parts)
                number = HEADING * numbers.level_of(node) + numbers.of(node) if node.tag == f"{_WORD}p" else ""
                visit(node)
                if node.tag == f"{_WORD}p":
                    settle()
                    if number and any(not part.isspace() for part in parts[begun:] if part):
                        parts.insert(begun, number)
                    parts.append("\n")
                    parts.append(note_lines(waiting))
                    waiting.clear()

    visit(root)
    return [line.strip(" \u00a0\u3000") for line in "".join(parts).rstrip("\n").split("\n")]


def own_cover(path: Path) -> bytes | None:
    """The cover that a book of Kindle or a DOCX has inside."""
    return kindle_cover(path) if path.suffix.lower() in KINDLE else word_cover(path) if path.suffix.lower() in NEW_WORD else None


def _unmarked(line: str) -> str:
    return line.lstrip(_BEFORE_HEADING) if line.startswith(HEADING) else line


def every_line(path: Path) -> list[str]:
    """The lines of a page in any language, of a document, a PDF or a Kindle book: a translation has no Chinese to tell the story by."""
    return [_unmarked(line) for line in _marked_lines(path)]


def signed_lines(path: Path) -> list[str]:
    """``every_line`` with the signs of headings, in either language."""
    return _signed(_marked_lines(path), letters=_LETTER)


def _signed(lines: list[str], least: int = 2, letters: re.Pattern[str] = HAN) -> list[str]:
    """The marked lines without their marks. Chapters that have a name and no number get the sign of a heading: «# 雪夜» is one for a TXT too."""
    headings = [_unmarked(line) for line in lines if line.startswith(HEADING) and letters.search(line)]
    named = [line for line in headings if txt_auto_title(line) is None and len(line) <= _LONGEST_NAME]
    if len(named) < least or len(named) * 2 <= len(headings):
        return [_unmarked(line) for line in lines]
    return [f"{'#' * min(3, len(line) - len(line.lstrip(HEADING)))} {text}" if line.startswith(HEADING) and letters.search(text := _unmarked(line)) else _unmarked(line)
            for line in lines]


def _marked_lines(path: Path) -> list[str]:
    if (advice := disguised(path)) is not None:
        raise ValueError(advice)
    if path.suffix.lower() in OLD_WORD | NEW_WORD:
        # The name often says one kind of Word and the file is of another.
        with path.open("rb") as stream:
            start = stream.read(512).lstrip()
        if start.startswith(b"{\\rtf"):
            return rtf_lines(path)
        if start.startswith(SIGNATURE):
            return old_word_lines(path)
        if path.suffix.lower() in NEW_WORD or start.startswith(b"PK"):
            return word_lines(path)
        if not start.startswith(b"<"):
            return old_word_lines(path)
    if path.suffix.lower() == ".pdf":
        return pdf_lines(path)
    if path.suffix.lower() == ".rtf":
        return rtf_lines(path)
    if path.suffix.lower() in ODT:
        return odt_lines(path)
    if path.suffix.lower() in MARKDOWN:
        return markdown_lines(path)
    credits: list[str] = []
    if path.suffix.lower() in KINDLE:
        text = f"<html><body>{kindle_page(path, credits)}</body></html>"
    elif path.stat().st_size > _MAX_PAGE * 8:
        raise ValueError("Страница больше 256 МиБ.")
    else:
        text = _page(path)
    root = etree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text), etree.HTMLParser(huge_tree=True, remove_comments=True)) if text.strip() else None
    body = root.find(".//body") if root is not None else None
    if body is not None:
        assert root is not None
        drop_unseen(root)
        read_drawn_characters(body, _UNKNOWN)
    lines = _lines(body, marked=True) if body is not None else []
    if credits and HAN.search(credits[0]) and not any(credits[0] in line for line in [line for line in lines if line][:_TITLE_PAGE]):
        # The book knows its title, though it has no page with it.
        lines[:0] = [f"《{credits[0]}》", *([f"作者：{credits[1]}"] if credits[1] else [])]
    return lines


def _story(path: Path, letters: re.Pattern[str], opens: Callable[[str], bool]) -> tuple[str, etree._Element | None, list[etree._Element]]:
    """The title of the page, the page and the parts of it that hold the story, without the menu and the notes of the site."""
    text = _page(path)
    if not text.strip():
        return "", None, []
    root = etree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text), etree.HTMLParser(huge_tree=True, remove_comments=True))
    if root is None:
        return "", None, []
    drop_unseen(root)
    read_drawn_characters(root, _UNKNOWN)
    title = "".join(root.xpath("//title//text()"))
    whole = len(letters.findall("".join(root.itertext())))
    for node in list(root.iter("div", "p", "section", "ul", "ins", "span", "table")):
        # A theme may call the whole page by such a name.
        if _ASIDE.search(f"{node.get('class', '')} {node.get('id', '')}") and len(letters.findall("".join(node.itertext()))) * 3 < whole:
            node.tag = "aside"
    for node in list(root.iter(*_NOT_STORY)):
        if (parent := node.getparent()) is not None:
            if node.tail:
                previous = node.getprevious()
                if previous is not None:
                    previous.tail = (previous.tail or "") + node.tail
                else:
                    parent.text = (parent.text or "") + node.tail
            parent.remove(node)
    elements = root.xpath("//*[not(ancestor-or-self::a)]")
    best = max(elements, key=lambda node: _own_text(node, letters)) if elements else root
    if _own_text(best, letters) <= 0:
        return "", None, []
    # A page with the whole book has a block for every chapter.
    chapters = [node for node in (best.getparent() if best.getparent() is not None else [best]) if node.tag == best.tag and _own_text(node, letters) > 0 and opens(next((line for line in _lines(node) if line), ""))]
    blocks = chapters if len(chapters) > 1 and best in chapters else [best]
    return title, root, blocks


def story_parts(path: Path) -> list[etree._Element]:
    """The parts of a saved page that hold the story in Chinese."""
    return _story(path, HAN, lambda line: txt_auto_title(line) is not None)[2]


def story_lines(path: Path, heads: Callable[[str], bool] | None = None) -> list[str]:
    """The heading of the chapter, if the page has one, and its paragraphs. ``heads`` tells a heading of a page in Russian."""
    letters = HAN if heads is None else _RUSSIAN
    opens = heads or (lambda line: txt_auto_title(line) is not None)
    if path.suffix.lower() in DOCUMENTS:
        return [line for line in _signed(_marked_lines(path)) if not site_line(line)]
    if path.stat().st_size > _MAX_PAGE:
        raise ValueError("Страница больше 32 МиБ.")
    title, root, blocks = _story(path, letters, opens)
    if root is None:
        return []
    lines = _signed([line for block in blocks for line in _from_page("\n".join(_lines(block, marked=True))).split("\n") if line and not site_line(_unmarked(line))], 3)
    if any(opens(line) for line in lines[:5]):
        return lines
    headings = [" ".join("".join(node.itertext()).split()) for node in root.iter(*_HEADINGS)]
    options = [*headings, *(part.strip() for part in _TITLE_PARTS.split(" ".join(title.split())))]
    heading = next((option for option in options if opens(option)), None)
    return [heading, *lines] if heading else lines
