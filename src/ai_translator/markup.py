"""What the readers of the formats share: Chinese characters, languages and names of elements."""

import re


from lxml import etree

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
