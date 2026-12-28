"""The finished book as a table: every paragraph of the original beside its translation."""

import csv
import io
import re
import zipfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from string import ascii_uppercase
from xml.sax.saxutils import escape

from lxml import etree

from . import __version__
from .formats import Book, Unit
from .markup import HAN

COLUMNS = ("Глава", "Оригинал", "Перевод")
# The formats of the table: for Excel, for any program and for the translation memory of a CAT tool.
TABLES = (".xlsx", ".csv", ".tmx")
_CYRILLIC = re.compile("[А-Яа-яЁё]")
MAX_CELL = 2 ** 31 - 1
# Excel takes no longer text in a cell.
SHEET_CELL = 32_767


TITLE_JOINT = " · "


def translated_title(title: str, titles: dict[str, str]) -> str:
    """The Chinese title of a chapter in the words of the book. A short chapter may carry the headings of two."""
    return titles.get(title) or TITLE_JOINT.join(titles.get(part) or part for part in title.split(TITLE_JOINT))


def book_paragraphs(book: Book) -> Iterator[tuple[int, int, Unit, bool]]:
    """The section, the place in it and the unit of every paragraph, and whether it only repeats another one.

    Tables of contents and headers of pages repeat the text and are left out.
    """
    opened = set()
    for index, section in enumerate(book.sections):
        if book.narrative_sections and index not in book.narrative_sections:
            continue
        for place, unit in enumerate(section):
            repeats = False
            if book.narrative_sections and place == 0:
                # The name of an EPUB page: its own heading once more, or the name of the book on every page.
                original = unit.visible_text(unit.source).strip()
                repeats = original in opened or len(section) > 1 and section[1].visible_text(section[1].source).strip() == original
                opened.add(original)
            yield index, place, unit, repeats


def book_pairs(book: Book, translation: Callable[[Unit], str | None]) -> Iterator[tuple[str, str, str]]:
    """The chapter, the original and the translation of every paragraph that has one, in the order of the book.

    The chapter is named by its translated heading.
    """
    starts = {(section, start): chapter.title for chapter in book.chapters for section, start, _ in chapter.spans[:1]}
    paragraphs = list(book_paragraphs(book))
    parts = {part for name in starts.values() for part in name.split(TITLE_JOINT)}
    titles: dict[str, str] = {}
    for _, _, unit, _ in paragraphs:
        if (original := " ".join(unit.visible_text(unit.source).split())) in parts and (text := translation(unit)):
            titles.setdefault(original, " ".join(text.split()))
    title = ""
    for index, place, unit, repeats in paragraphs:
        original, text = unit.visible_text(unit.source).strip(), translation(unit)
        if (named := starts.get((index, place))) is not None:
            title = translated_title(named, titles)
        if text and original and not repeats:
            yield title, original, text.strip()


def _cell(text: str) -> str:
    """A spreadsheet runs a cell that starts like this as a formula, and the text comes from a book of unknown origin."""
    return "'" + text if text[:1] in ("=", "+", "@", "\t", "\r") or text[:1] == "-" and text[1:2].strip() else text


_SHEET = {
    "[Content_Types].xml": """<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>
<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>""",
    "_rels/.rels": """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>
</Relationships>""",
    "xl/workbook.xml": """<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" \
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
<sheets><sheet name="Книга" sheetId="1" r:id="rId1"/></sheets></workbook>""",
    "xl/_rels/workbook.xml.rels": """<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>""",
    # The first style wraps the text of a cell, the second one is the bold heading.
    "xl/styles.xml": """<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="3"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="49" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>
<xf numFmtId="49" fontId="1" fillId="0" borderId="0" xfId="0" applyNumberFormat="1" applyFont="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>""",
}
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
# What XML cannot hold at all.
_UNWRITABLE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def write_workbook(path: Path, rows: Iterable[tuple[str, ...]], columns: tuple[str, ...] = COLUMNS, widths: tuple[int, ...] = (24, 70, 70)) -> None:
    def line(number: int, cells: tuple[str, ...], style: int) -> str:
        texts = (escape(_UNWRITABLE.sub("", cell)[:SHEET_CELL]) for cell in cells)
        return f'<row r="{number}">' + "".join(f'<c r="{column}{number}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'
                                               for column, text in zip(ascii_uppercase, texts)) + "</row>"

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in _SHEET.items():
            archive.writestr(name, _HEAD + text)
        with archive.open("xl/worksheets/sheet1.xml", "w") as target:
            target.write((_HEAD + '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0">'
                          '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                          '<cols>' + "".join(f'<col min="{number}" max="{number}" width="{width}" customWidth="1"/>' for number, width in enumerate(widths, 1))
                          + '</cols><sheetData>' + line(1, columns, 2)).encode())
            for number, row in enumerate(rows, 2):
                target.write(line(number, row, 1).encode())
            target.write(b"</sheetData></worksheet>")


def _write_memory(path: Path, rows: Iterator[tuple[str, str, str]]) -> None:
    """TMX 1.4, which translation programs read as a memory: every paragraph is a unit in two languages."""
    def text(value: str) -> str:
        return escape(_UNWRITABLE.sub("", value))

    with path.open("w", encoding="utf-8", newline="\n") as target:
        target.write(_HEAD + f'<tmx version="1.4">\n<header creationtool="ai-translator" creationtoolversion="{__version__}" segtype="paragraph" '
                     'o-tmf="ai-translator" adminlang="ru" srclang="zh-CN" datatype="plaintext"/>\n<body>\n')
        for chapter, original, translation in rows:
            note = f'<prop type="x-chapter">{text(chapter)}</prop>' if chapter else ""
            target.write(f'<tu>{note}<tuv xml:lang="zh-CN"><seg>{text(original)}</seg></tuv><tuv xml:lang="ru-RU"><seg>{text(translation)}</seg></tuv></tu>\n')
        target.write("</body>\n</tmx>\n")


def _read_memory(data: bytes, name: str) -> list[tuple[str, str, str]]:
    found = []
    try:
        root = etree.fromstring(data, etree.XMLParser(resolve_entities=False, no_network=True))
        if etree.QName(root).localname != "tmx":
            raise ValueError
    except (etree.XMLSyntaxError, ValueError):
        raise ValueError(f"Файл {name} не похож на TMX.") from None
    for unit in root.iterfind("body/tu"):
        texts = {}
        for version in unit.iterfind("tuv"):
            language = (version.get("{http://www.w3.org/XML/1998/namespace}lang") or version.get("lang") or "").lower()[:2]
            if (segment := version.find("seg")) is not None:
                texts[language] = "".join(segment.itertext()).strip()
        if texts.get("zh"):
            found.append(((unit.findtext("prop[@type='x-chapter']") or "").strip(), texts["zh"], texts.get("ru", "")))
    if not found:
        raise ValueError(f"В файле {name} нет пар на китайском и русском.")
    return found


def write_pairs(path: Path, rows: Iterator[tuple[str, str, str]], kind: str = ".csv") -> None:
    """``kind`` is one of ``TABLES``; ``path`` may be a temporary file with another name."""
    if kind == ".xlsx":
        write_workbook(path, rows)
        return
    if kind == ".tmx":
        _write_memory(path, rows)
        return
    write_text_table(path, rows)


def write_text_table(path: Path, rows: Iterable[tuple[str, ...]], columns: tuple[str, ...] = COLUMNS) -> None:
    # Excel needs the mark at the start to read the Chinese and the Russian text.
    with path.open("w", encoding="utf-8-sig", newline="") as target:
        writer = csv.writer(target)
        writer.writerow(columns)
        writer.writerows(tuple(map(_cell, row)) for row in rows)


def table_cells(path: Path) -> list[list[str]]:
    """The cells of a CSV or an XLSX that has the columns «Оригинал» and «Перевод», whoever saved it last."""
    data = path.read_bytes()
    if data[:2] == b"PK":
        from .term_table import workbook_rows

        return [cells for _, cells in workbook_rows(data)]
    # A paragraph may be longer than the limit that the module sets for a cell.
    csv.field_size_limit(MAX_CELL)
    try:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(f"Сохраните таблицу {path.name} как «CSV UTF-8» или XLSX: в другой кодировке иероглифы теряются.") from None
    # A spreadsheet may save the file with the delimiter of its own language.
    return max((list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter)) for delimiter in ",;\t"),
               key=lambda rows: len(set(rows[0]) & set(COLUMNS)) if rows else 0)


def _columns(rows: list[list[str]]) -> tuple[int, int] | None:
    """The column in Chinese and the one in Russian of a table where the first line is a pair already."""
    if not rows or HAN.search("".join(rows[0])) is None:
        return None
    found: list[int] = []
    for ours, other in ((HAN, _CYRILLIC), (_CYRILLIC, HAN)):
        amounts = [sum(place < len(row) and ours.search(row[place]) is not None and other.search(row[place]) is None for row in rows) for place in range(max(map(len, rows)))]
        if max(amounts) < 0.8 * len(rows):
            return None
        found.append(amounts.index(max(amounts)))
    return found[0], found[1]


def read_pairs(path: Path) -> list[tuple[str, str, str]]:
    """The rows of a table that ``write_pairs`` made, with the texts as the book has them.

    A spreadsheet may have saved it since: with other delimiters, columns of its own or as XLSX. A TMX may come from
    a translation program.
    """
    if path.suffix.lower() == ".tmx" and not (data := path.read_bytes()).startswith(b"PK"):
        return _read_memory(data, path.name)
    rows = table_cells(path)
    heading = [cell.strip() for cell in rows[0]] if rows else []
    if (columns := _columns(rows)) is not None:
        # The table of somebody else has no line that names the columns.
        return [("", _text(row[columns[0]]), _text(row[columns[1]])) for row in rows if len(row) > max(columns) and row[columns[0]]]
    if not {"Оригинал", "Перевод"} <= set(heading):
        raise ValueError(f"В таблице {path.name} нет столбцов «Оригинал» и «Перевод».")
    places = [heading.index(name) if name in heading else len(heading) for name in COLUMNS]
    found = []
    for row in rows[1:]:
        chapter, original, translation = (_text(row[place]) if place < len(row) else "" for place in places)
        if original:
            found.append((chapter, original, translation))
    return found


def _text(cell: str) -> str:
    return cell[1:] if cell[:1] == "'" and _cell(cell[1:]) == cell else cell
