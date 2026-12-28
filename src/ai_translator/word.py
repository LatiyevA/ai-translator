"""A translation of a TXT as a Word document: headings, real footnotes and the cover."""

import re
import zipfile
from datetime import timezone
from pathlib import Path
from xml.sax.saxutils import quoteattr

from lxml import etree

from .ebook import Cover, Novel, Original, Picture, picture_size, typeset
from .emphasis import runs
from .footnotes import _MARK, without_marks

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_DRAWING = "http://schemas.openxmlformats.org/drawingml/2006"
_TYPES = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

# Sizes are in half-points, distances in twentieths of a point.
_HEADINGS = "".join(
    f'<w:style w:type="paragraph" w:styleId="Heading{level}"><w:name w:val="heading {level}"/><w:basedOn w:val="Normal"/><w:next w:val="BodyText"/><w:qFormat/>'
    f'<w:pPr><w:keepNext/><w:suppressAutoHyphens/><w:spacing w:before="360" w:after="240"/><w:jc w:val="center"/><w:outlineLvl w:val="{level - 1}"/></w:pPr>'
    f'<w:rPr><w:b/><w:sz w:val="{size}"/></w:rPr></w:style>' for level, size in ((1, 36), (2, 32), (3, 28)))
_STYLES = f"""<w:styles xmlns:w="{_W}">
<w:docDefaults>
<w:rPrDefault><w:rPr><w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman" w:cs="Times New Roman" w:eastAsia="SimSun"/><w:sz w:val="24"/><w:szCs w:val="24"/><w:lang w:val="ru-RU" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>
<w:pPrDefault><w:pPr><w:spacing w:after="0" w:line="300" w:lineRule="auto"/></w:pPr></w:pPrDefault>
</w:docDefaults>
<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>
<w:style w:type="character" w:default="1" w:styleId="DefaultParagraphFont"><w:name w:val="Default Paragraph Font"/><w:uiPriority w:val="1"/><w:semiHidden/></w:style>
<w:style w:type="paragraph" w:styleId="BodyText"><w:name w:val="Body Text"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:firstLine="567"/><w:jc w:val="both"/></w:pPr></w:style>
<w:style w:type="paragraph" w:customStyle="1" w:styleId="Original"><w:name w:val="Original"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:after="120"/><w:ind w:firstLine="567"/></w:pPr><w:rPr><w:color w:val="707070"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:spacing w:before="2400" w:after="240"/><w:jc w:val="center"/></w:pPr><w:rPr><w:b/><w:sz w:val="48"/></w:rPr></w:style>
<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/><w:pPr><w:jc w:val="center"/></w:pPr><w:rPr><w:sz w:val="28"/></w:rPr></w:style>
<w:style w:type="paragraph" w:customStyle="1" w:styleId="Picture"><w:name w:val="Picture"/><w:basedOn w:val="Normal"/><w:next w:val="BodyText"/><w:qFormat/><w:pPr><w:spacing w:before="240" w:after="240" w:line="240" w:lineRule="auto"/><w:jc w:val="center"/></w:pPr></w:style>
{_HEADINGS}
<w:style w:type="paragraph" w:styleId="FootnoteText"><w:name w:val="footnote text"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:line="240" w:lineRule="auto"/></w:pPr><w:rPr><w:sz w:val="20"/></w:rPr></w:style>
<w:style w:type="character" w:styleId="FootnoteReference"><w:name w:val="footnote reference"/><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>
</w:styles>"""
_SETTINGS = (f'<w:settings xmlns:w="{_W}"><w:autoHyphenation/><w:footnotePr><w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr>'
             '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat></w:settings>')
_HEADER = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
# A4 with fields of two centimetres and a half, less a little: the largest a cover may be, in EMU.
_WIDEST, _HIGHEST = 5_600_000, 8_400_000


def _node(parent: etree._Element, tag: str, text: str | None = None, **attributes: str) -> etree._Element:
    node = etree.SubElement(parent, f"{{{_W}}}{tag}", {f"{{{_W}}}{name}": value for name, value in attributes.items()})
    node.text = text
    return node


def _run(paragraph: etree._Element, text: str, italic: bool = False, bold: bool = False) -> None:
    if text:
        run = _node(paragraph, "r")
        if italic or bold:
            look = _node(run, "rPr")
            for name in ["b"] * bold + ["i"] * italic:
                _node(look, name)
        _node(run, "t", text).set(_SPACE, "preserve")


def _paragraph(parent: etree._Element, style: str, *, new_page: bool = False, apart: bool = False) -> etree._Element:
    paragraph = _node(parent, "p")
    properties = _node(paragraph, "pPr")
    _node(properties, "pStyle", val=style)
    if new_page:
        _node(properties, "pageBreakBefore")
    if apart:
        _node(properties, "spacing", before="280")
    return paragraph


def _picture(paragraph: etree._Element, cover: Cover, number: int = 1, filename: str = "", text: str = "Обложка") -> None:
    width, height = picture_size(cover)
    scale = min(_WIDEST / width, _HIGHEST / height)
    if number > 1:
        # An illustration keeps its own size, 96 pixels to an inch, if the page is wide enough.
        scale = min(scale, 9525)
    size = f'cx="{max(1, int(width * scale))}" cy="{max(1, int(height * scale))}"'
    name = f'id="{number}" name="{filename or cover.filename}" descr={quoteattr(text)}'
    link = (filename or cover.filename).partition(".")[0]
    _node(paragraph, "r").append(etree.fromstring(
        f'<w:drawing xmlns:w="{_W}" xmlns:r="{_R}" xmlns:wp="{_DRAWING}/wordprocessingDrawing" xmlns:a="{_DRAWING}/main" xmlns:pic="{_DRAWING}/picture">'
        f'<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent {size}/><wp:docPr {name}/>'
        f'<a:graphic><a:graphicData uri="{_DRAWING}/picture"><pic:pic><pic:nvPicPr><pic:cNvPr {name}/><pic:cNvPicPr/></pic:nvPicPr>'
        f'<pic:blipFill><a:blip r:embed="{link}"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext {size}/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        '</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>'))


def _document(book: Novel) -> tuple[bytes, bytes]:
    """The text and its footnotes."""
    root, notes = (etree.Element(f"{{{_W}}}{tag}", nsmap={"w": _W}) for tag in ("document", "footnotes"))
    for number, line in ((-1, "separator"), (0, "continuationSeparator")):
        note = _node(notes, "footnote", type=line, id=str(number))
        _node(_node(_node(note, "p"), "r"), line)
    body = _node(root, "body")
    if book.cover is not None:
        _picture(_paragraph(body, "Subtitle"), book.cover)
    _run(_paragraph(body, "Title", new_page=book.cover is not None), book.title)
    if book.author:
        _run(_paragraph(body, "Subtitle"), book.author)
    placed, drawn, pictures = 0, 1, book.pictures
    # A chapter begins on a page of its own, but not under the name of its volume.
    after_text = first = True
    for section in book.sections:
        if section.title:
            _run(_paragraph(body, f"Heading{min(3, max(1, section.level))}", new_page=after_text), without_marks(section.title))
            first = False
        separated = False
        for text in section.paragraphs:
            if not text:
                separated = True
                continue
            if isinstance(text, Picture):
                drawn += 1
                _picture(_paragraph(body, "Picture", new_page=first), text.image, drawn, pictures[text.image], text)
                separated = first = False
                continue
            original = isinstance(text, Original)
            paragraph = _paragraph(body, "Original" if original else "BodyText", new_page=first,
                                   apart=separated and not original)
            for part, italic, bold in runs(text if original else typeset(text)):
                parts = _MARK.split(part)
                _run(paragraph, parts[0], italic, bold)
                for number, after in zip(map(int, parts[1::2]), parts[2::2], strict=True):
                    if number in book.notes:
                        placed += 1
                        run = _node(paragraph, "r")
                        _node(_node(run, "rPr"), "rStyle", val="FootnoteReference")
                        _node(run, "footnoteReference", id=str(placed))
                        line = _paragraph(_node(notes, "footnote", id=str(placed)), "FootnoteText")
                        run = _node(line, "r")
                        _node(_node(run, "rPr"), "rStyle", val="FootnoteReference")
                        _node(run, "footnoteRef")
                        _run(line, f" {book.notes[number]}")
                    _run(paragraph, after, italic, bold)
            separated = first = False
        after_text = bool(section.paragraphs) or not section.title and after_text
    page = _node(body, "sectPr")
    _node(page, "pgSz", w="11906", h="16838")
    _node(page, "pgMar", top="1134", right="1134", bottom="1134", left="1418", header="709", footer="709", gutter="0")
    return _HEADER + etree.tostring(root, encoding="utf-8"), _HEADER + etree.tostring(notes, encoding="utf-8")


def write_docx(book: Novel, output: Path) -> None:
    document, notes = _document(book)
    core = etree.Element(f"{{{_PACKAGE}/metadata/core-properties}}coreProperties", nsmap={
        "cp": f"{_PACKAGE}/metadata/core-properties", "dc": "http://purl.org/dc/elements/1.1/", "dcterms": "http://purl.org/dc/terms/",
        "xsi": "http://www.w3.org/2001/XMLSchema-instance"})
    for tag, value in (("title", book.title), ("creator", book.author), ("language", "ru-RU")):
        etree.SubElement(core, f"{{http://purl.org/dc/elements/1.1/}}{tag}").text = value
    created = etree.SubElement(core, "{http://purl.org/dc/terms/}created")
    created.set("{http://www.w3.org/2001/XMLSchema-instance}type", "dcterms:W3CDTF")
    created.text = book.moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    images = [*([(book.cover, book.cover.filename)] if book.cover is not None else []), *book.pictures.items()]
    links = "".join(f'<Relationship Id="{name}" Type="{_R}/{kind}" Target="{target}"/>' for name, kind, target in (
        ("styles", "styles", "styles.xml"), ("settings", "settings", "settings.xml"), ("footnotes", "footnotes", "footnotes.xml"),
        *((name.partition(".")[0], "image", f"media/{name}") for _, name in images)))
    types = "".join(f'<Override PartName="/word/{name}.xml" ContentType="{_TYPES}.{kind}+xml"/>' for name, kind in (
        ("document", "document.main"), ("styles", "styles"), ("settings", "settings"), ("footnotes", "footnotes")))
    files: list[tuple[str, bytes]] = [
        ("[Content_Types].xml", _HEADER + (
            f'<Types xmlns="{_PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/><Default Extension="png" ContentType="image/png"/><Default Extension="jpg" ContentType="image/jpeg"/>'
            f'{types}<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>').encode()),
        ("_rels/.rels", _HEADER + (
            f'<Relationships xmlns="{_PACKAGE}/relationships"><Relationship Id="document" Type="{_R}/officeDocument" Target="word/document.xml"/>'
            f'<Relationship Id="core" Type="{_PACKAGE}/relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>').encode()),
        ("word/document.xml", document),
        ("word/_rels/document.xml.rels", _HEADER + f'<Relationships xmlns="{_PACKAGE}/relationships">{links}</Relationships>'.encode()),
        ("word/styles.xml", _HEADER + re.sub(r"\n", "", _STYLES).encode()),
        ("word/settings.xml", _HEADER + _SETTINGS.encode()),
        ("word/footnotes.xml", notes),
        ("docProps/core.xml", _HEADER + etree.tostring(core, encoding="utf-8")),
        *((f"word/media/{name}", image.data) for image, name in images)]
    with zipfile.ZipFile(output, "w") as archive:
        for name, content in files:
            archive.writestr(zipfile.ZipInfo(name), content, zipfile.ZIP_DEFLATED)
