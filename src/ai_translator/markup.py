"""What the readers of the formats share: Chinese characters, languages and names of elements."""

import re
from collections.abc import Collection

from lxml import etree

XML_ID = "{http://www.w3.org/XML/1998/namespace}id"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
EPUB_TYPE = "{http://www.idpf.org/2007/ops}type"
XHTML = "{http://www.w3.org/1999/xhtml}"
HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]")
# Chinese files often declare a legacy charset but use characters of its superset; libxml2 then rejects the file.
LEGACY_XML_ENCODINGS = {
    **dict.fromkeys(("gb2312", "gbk", "cp936", "x-gbk", "gb-2312-80", "euc-cn", "csgb2312", "gb18030", "windows-936"),
                    ("gb18030",)),
    **dict.fromkeys(("big5", "big5-hkscs", "big5hkscs", "cp950", "x-big5", "csbig5", "windows-950"),
                    ("cp950", "big5hkscs")),
}


def _name(node: etree._Element) -> str:
    # A page saved by Word has tags like <o:p>, which are no names for lxml itself.
    return node.tag.rpartition("}")[2] if isinstance(node.tag, str) else ""


CHINESE_LANGUAGES = frozenset(("zh", "cmn", "zho", "chi", "cn", "yue", "hak", "nan", "wuu"))


def _chinese_language(value: str) -> bool:
    # Accept the common misspellings "cn" and "zh_TW" as well as BCP 47 tags. Pinyin (zh-Latn-pinyin) is Chinese
    # written in Latin letters, which stay as they are in the translation.
    parts = value.strip().lower().replace("_", "-").split("-")
    return parts[0] in CHINESE_LANGUAGES and "latn" not in parts[1:]


_RAISED = re.compile(r"\s*[\[【〔(（]?(?:[0-9]{1,3}|[*†‡①-⑳]{1,3}|注[0-9一二三四五六七八九十]{0,3})[\]】〕)）]?\s*")
# A word or a mark that a note may stand after; after 米 and м a raised 2 is a measure.
_NOTED = re.compile(r"(?:(?!米)[\u3400-\u9fff]|[，。！？；：、…—”’」』》）»!?.,;:)]|[а-яё]{3})\s*\Z", re.IGNORECASE)


def raised_note(before: str, text: str) -> bool:
    """Whether a raised text is the number of a note, which leads nowhere once the notes are gone."""
    return _RAISED.fullmatch(text) is not None and _NOTED.search(before[-8:]) is not None


_POWER, _INDEX = str.maketrans("0123456789+-−n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻ⁿ"), str.maketrans("0123456789+-−n", "₀₁₂₃₄₅₆₇₈₉₊₋₋ₙ")
_SMALL = re.compile(r"\s*([+−-]?(?:[0-9]{1,4}|n)[+−-]?)\s*")


def shifted(before: str, text: str, *, lowered: bool = False) -> str:
    """Raised or lowered text on a plain line: nothing of the number of a note, and 10⁸ and H₂O instead of 108 and H2O."""
    if not lowered and raised_note(before, text):
        return ""
    if re.search(r"(?:[0-9A-Za-z)）米]|\bк?м|\bсм)\Z", before) and (small := _SMALL.fullmatch(text)) is not None:
        return small[1].translate(_INDEX if lowered else _POWER)
    return text


_READING = re.compile(r"\s*EQ\b.*?\\s\s*\\up\s*[0-9]+\s*\([^()]*\)\s*[,;](?P<base>[^()]*)\)\s*", re.DOTALL | re.IGNORECASE)


def read_with(code: str) -> str:
    """The characters of a field of Word that prints their reading over them: EQ \\o\\ad(\\s\\up 10(lín),林). Other fields have nothing to say."""
    return found["base"].strip() if (found := _READING.fullmatch(code)) is not None else ""


def note_lines(notes: list[str]) -> str:
    """The notes of a paragraph after it: a TXT has no foot of the page."""
    notes = [re.sub(r"^(?:\[?[0-9]+[\]、.]?\s*)?(?:注(?:释)?|Прим\.|Примечание)\s*[:：]\s*", "", note) for note in notes]
    return "".join(f"（注：{note}）\n" if HAN.search(note) else f"(Примечание: {note})\n" for note in notes if note)


# As many of these as the heading is deep stand before a line that the document itself calls a heading.
HEADING = "\ufdd2"


def remove_keeping_tail(node: etree._Element) -> None:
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


def read_drawn_characters(root: etree._Element, unknown: str = "") -> None:
    """Put a character in the place of its picture: books draw those that a font lacks, and the sentence needs the word.

    ``unknown`` stands for a picture that does not say which character it is.
    """
    # An FB2 calls it <image>, as SVG does, where it is no part of a line.
    for picture in list(root.iter("{*}img", "{*}image")):
        if picture.tag.startswith("{http://www.w3.org/2000/svg}"):
            continue
        character = (picture.get("alt") or "").strip()
        # The mark of a footnote and the word under an illustration are single characters as well.
        if character in tuple("图圖注註照") or next(picture.iterancestors("{*}a"), None) is not None:
            continue
        previous, parent = picture.getprevious(), picture.getparent()
        before = (previous.tail if previous is not None else parent.text if parent is not None else "") or ""
        after = picture.tail or ""
        if len(character) != 1 or not HAN.fullmatch(character):
            if not unknown or not HAN.fullmatch(before[-1:]) or not HAN.fullmatch(after[:1]):
                continue
            character = unknown
        if HAN.search(before[-3:] + after[:3]):
            picture.tail = character + after
            remove_keeping_tail(picture)


_PLAIN = frozenset(("span", "font"))
_LETTERS = _PLAIN | {"b", "strong", "i", "em", "u", "emphasis", "style"}


# The classes that a sheet lays out as blocks, so that two pieces stand on two lines.
_LAID_OUT = re.compile(r"\.([\w-]+)[^{}.,]*(?:,[^{}]*)?\{[^{}]*(?<![\w-])(?:display|float|position)\s*:", re.IGNORECASE)


# «.title span {…}»: a tag without a class has a look of its own.
_BY_NAME = re.compile(r"(?<![\w.#-])(span|font)(?![\w-])[^{};]*\{", re.IGNORECASE)


def laid_out(css: str) -> set[str]:
    """The names for ``join_same_letters`` to leave alone: such classes, and the tags that the sheet names."""
    return {*_LAID_OUT.findall(css), *(f"<{name.lower()}>" for name in _BY_NAME.findall(css))}


def join_same_letters(root: etree._Element, blocks: Collection[str] = ()) -> bool:
    """Put together the words that a converter has cut into pieces of one look: <span class="a">他</span><span class="a">来了</span>.

    Every piece would be a mark in the sentence that the model has to keep, and between them there is nothing to keep.
    Pieces of the classes ``blocks`` stay apart: a sheet makes lines of them.
    """
    joined = False
    blocks = {*blocks, *(name for sheet in root.iter("{*}style") for name in laid_out("".join(sheet.itertext())))}
    for node in list(root.iter()):
        # In a page <style> is a sheet, and in an FB2 the look of some words.
        if not isinstance(node.tag, str) or _name(node) not in _LETTERS or _name(node) == "style" and node.get("name") is None or node.getparent() is None:
            continue
        previous = node.getprevious()
        if previous is not None and previous.tag == node.tag and not previous.tail and dict(previous.attrib) == dict(node.attrib) \
                and node.get("id") is None and node.get(XML_ID) is None \
                and "display" not in node.get("style", "") and blocks.isdisjoint(node.get("class", "").split()):
            _add_text(previous, node.text)
            previous.extend(list(node))
            node.text = None
            remove_keeping_tail(node)
            joined = True
    for node in list(root.iter()):
        if isinstance(node.tag, str) and _name(node) in _PLAIN and not node.attrib and f"<{_name(node)}>" not in blocks and (parent := node.getparent()) is not None:
            _unwrap(node, parent)
            joined = True
    return joined


def _add_text(node: etree._Element, text: str | None) -> None:
    """Text after all that the element has."""
    if text and len(node):
        node[-1].tail = (node[-1].tail or "") + text
    elif text:
        node.text = (node.text or "") + text


def _unwrap(node: etree._Element, parent: etree._Element) -> None:
    """The contents of the element in its place."""
    place = parent.index(node)
    if place:
        parent[place - 1].tail = (parent[place - 1].tail or "") + (node.text or "")
    else:
        parent.text = (parent.text or "") + (node.text or "")
    node.text = None
    children = list(node)
    if children:
        children[-1].tail = (children[-1].tail or "") + (node.tail or "")
        node.tail = None
    for child in reversed(children):
        parent.insert(place, child)
    remove_keeping_tail(node)
