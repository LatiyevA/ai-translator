"""The story of a saved web page: its heading and its paragraphs, without the menu and the notes of the site."""

import re
from pathlib import Path

from lxml import etree

from .markup import HAN, LEGACY_XML_ENCODINGS, _name
from .txt_reading import _from_page
from .txt_structure import site_line, txt_auto_title

PAGE_SUFFIXES = frozenset((".html", ".htm", ".xhtml", ".shtml"))
_MAX_PAGE = 32 * 1024 * 1024
_CHARSET = re.compile(rb"<meta[^>]{0,200}?charset\s*=\s*[\"']?\s*([A-Za-z0-9_-]+)", re.IGNORECASE)
_NOT_STORY = frozenset("script style noscript template iframe svg nav aside footer form button select option textarea head".split())
# «ad», «ad-top», «comments»: blocks that a site names for what they are.
_ASIDE = re.compile(r"(?:^|[\s_-])(?:ads?|adv|advert\w*|adsbygoogle|banner|recommend\w*|related|comments?|breadcrumbs?|share|toolbar|pagination|pager|copyright)(?=$|[\s_-])", re.IGNORECASE)
_LINES = frozenset("p div br h1 h2 h3 h4 h5 h6 li ul ol dl dd dt tr table section article main blockquote header hr center pre".split())
_HEADINGS = ("h1", "h2", "h3")
# 第十二章 初见_雪夜_笔趣阁
_TITLE_PARTS = re.compile(r"\s*[_|–—»>]\s*|\s+-\s+|(?<=[\u4e00-\u9fff])-(?=[\u4e00-\u9fff])")


def _decoded(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace")
    declared = _CHARSET.search(data[:4096])
    name = declared[1].decode("ascii").lower().replace("_", "-") if declared else "utf-8"
    try:
        # A site often names another encoding than its server sent, and a browser saves in UTF-8.
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        for encoding in LEGACY_XML_ENCODINGS.get(name, ("gb18030", "cp950")):
            try:
                return data.decode(encoding)
            except UnicodeDecodeError:
                continue
    return data.decode(LEGACY_XML_ENCODINGS.get(name, ("gb18030",))[0], "replace")


def _own_text(node: etree._Element) -> int:
    """The Chinese characters that stand in the element itself or in its paragraphs; those of links count against it."""
    amount = len(HAN.findall(node.text or "")) + sum(len(HAN.findall(child.tail or "")) for child in node)
    for child in node:
        name = _name(child)
        text = "".join(child.itertext()) if isinstance(child.tag, str) else ""
        if name == "a":
            amount -= len(HAN.findall(text))
        elif name in ("p", "span", "font", "b", "strong", "em", "i") or name == "div" and not any(_name(inner) in _LINES - {"br"} for inner in child):
            amount += len(HAN.findall(text)) - 2 * sum(len(HAN.findall("".join(link.itertext()))) for link in child.iter("a"))
    return amount


def _lines(node: etree._Element) -> list[str]:
    parts: list[str] = []

    def visit(element: etree._Element) -> None:
        breaks = _name(element) in _LINES
        if breaks:
            parts.append("\n")
        parts.append(re.sub(r"[ \t\r\n]+", " ", element.text or ""))
        for child in element:
            if isinstance(child.tag, str) and _name(child) not in _NOT_STORY:
                visit(child)
            parts.append(re.sub(r"[ \t\r\n]+", " ", child.tail or ""))
        if breaks:
            parts.append("\n")

    visit(node)
    return [line.strip(" \u00a0\u3000") for line in "".join(parts).split("\n")]


def story_lines(path: Path) -> list[str]:
    """The heading of the chapter, if the page has one, and its paragraphs."""
    if path.stat().st_size > _MAX_PAGE:
        raise ValueError("Страница больше 32 МиБ.")
    text = _decoded(path.read_bytes())
    if not text.strip():
        return []
    root = etree.fromstring(re.sub(r"^\s*<\?xml[^>]*\?>", "", text), etree.HTMLParser(huge_tree=True, remove_comments=True))
    if root is None:
        return []
    title = "".join(root.xpath("//title//text()"))
    whole = len(HAN.findall("".join(root.itertext())))
    for node in list(root.iter("div", "p", "section", "ul", "ins", "span", "table")):
        # A theme may call the whole page by such a name.
        if _ASIDE.search(f"{node.get('class', '')} {node.get('id', '')}") and len(HAN.findall("".join(node.itertext()))) * 3 < whole:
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
    best = max(elements, key=_own_text) if elements else root
    if _own_text(best) <= 0:
        return []
    lines = [line for line in _from_page("\n".join(_lines(best))).split("\n") if line and not site_line(line)]
    if any(txt_auto_title(line) is not None for line in lines[:5]):
        return lines
    headings = [" ".join("".join(node.itertext()).split()) for node in root.iter(*_HEADINGS)]
    options = [*headings, *(part.strip() for part in _TITLE_PARTS.split(" ".join(title.split())))]
    heading = next((option for option in options if txt_auto_title(option) is not None), None)
    return [heading, *lines] if heading else lines
