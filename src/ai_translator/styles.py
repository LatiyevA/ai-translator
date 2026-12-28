"""The styles of a Chinese EPUB for a Russian text: horizontal lines, whole words, other fonts."""

import codecs
import re
from collections.abc import Callable, Collection
from functools import partial

from lxml import etree

from .markup import LEGACY_XML_ENCODINGS, _chinese_language, _name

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
