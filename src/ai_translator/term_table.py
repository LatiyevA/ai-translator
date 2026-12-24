"""A glossary kept as a plain table: a CSV or an XLSX from a spreadsheet, or lines such as «林黛玉 = Линь Дайюй»."""

import csv
import re
import zipfile
from collections.abc import Callable
from io import BytesIO, StringIO

from lxml import etree

from .formats import HAN

Row = tuple[int, list[str]]
RUSSIAN = re.compile("[А-Яа-яЁё]")
# A book with its translation takes some tens of megabytes; a larger file is something else.
MAX_SHEET = 128 * 1024 * 1024
MAX_COLUMNS = 64
_MARK = re.compile(r"\s*(?:=>|->|→|⇒|=|\s[-–—]\s|[:：])\s*")
_CELL = re.compile("([A-Z]+)[0-9]+")


def _cells(delimiter: str) -> Callable[[str], list[Row]]:
    def split(text: str) -> list[Row]:
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter)
        rows, first = [], 1
        for cells in reader:
            rows.append((first, cells))
            first = reader.line_num + 1
        return rows
    return split


def _pairs(text: str) -> list[Row]:
    """Lines with a sign between the two names; a second dash begins a note."""
    return [(number, _MARK.split(line, maxsplit=2)) for number, line in enumerate(text.splitlines(), 1)]


def text_rows(text: str) -> list[Row]:
    """The rows of the text, divided the way that gives the most pairs of a Chinese and a Russian cell."""
    best: list[Row] = []
    most = 0
    for split in (_cells("\t"), _cells(";"), _cells(","), _pairs):
        try:
            rows = [(number, [cell.strip() for cell in cells]) for number, cells in split(text)
                    if any(cell.strip() for cell in cells) and not cells[0].lstrip().startswith("#")]
        except csv.Error:
            continue
        pairs = sum(any(HAN.search(cell) and not RUSSIAN.search(cell) for cell in cells)
                    and any(RUSSIAN.search(cell) and not HAN.search(cell) for cell in cells) for _, cells in rows)
        if pairs > most:
            best, most = rows, pairs
    return best


def workbook_rows(data: bytes) -> list[Row]:
    """The first sheet of an XLSX."""
    def tree(name: str) -> etree._Element:
        if archive.getinfo(name).file_size > MAX_SHEET:
            raise ValueError("Таблица слишком большая.")
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        return etree.fromstring(archive.read(name), parser)

    def text(node: etree._Element) -> str:
        # Japanese and Chinese spreadsheets keep the reading of a word next to it.
        return "".join(part.text or "" for part in node.iter("{*}t")
                       if not any(etree.QName(parent).localname == "rPh" for parent in part.iterancestors()))

    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = archive.namelist()
            book = tree("xl/workbook.xml")
            links = {link.get("Id"): link.get("Target", "") for link in tree("xl/_rels/workbook.xml.rels")}
            sheet = book.find("{*}sheets/{*}sheet")
            if sheet is None:
                raise ValueError("В таблице нет листов.")
            target = next((links[value] for key, value in sheet.attrib.items()
                           if etree.QName(key).localname == "id" and value in links), "")
            name = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
            shared = [text(item) for item in tree("xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in names else []
            rows = []
            for position, row in enumerate(tree(name).iterfind("{*}sheetData/{*}row"), 1):
                cells: list[str] = []
                for cell in row.iterfind("{*}c"):
                    # An empty cell is left out of the file, so the address tells the column.
                    place = _CELL.fullmatch(cell.get("r", ""))
                    column = len(cells)
                    if place is not None:
                        column = 0
                        for letter in place[1]:
                            column = column * 26 + ord(letter) - 64
                        column -= 1
                    if not len(cells) <= column < MAX_COLUMNS:
                        continue
                    cells += [""] * (column - len(cells))
                    value = cell.findtext("{*}v") or ""
                    cells.append((shared[int(value)] if cell.get("t") == "s" and value else
                                  text(cell) if cell.get("t") == "inlineStr" else value).strip())
                if any(cells):
                    rows.append((int(row.get("r") or position), cells))
            return rows
    except (zipfile.BadZipFile, KeyError, IndexError, etree.XMLSyntaxError, NotImplementedError, RuntimeError):
        raise ValueError("Не удалось прочитать таблицу XLSX. Сохраните её как CSV в кодировке UTF-8.") from None


def table_entries(rows: list[Row]) -> dict[str, object]:
    """The entries of a glossary, as its JSON file has them.

    The columns may come in any order and with others among them, such as pinyin: the Chinese one and the Russian
    ones are told by their letters. The first Russian column is the translation, the second one the note.
    """
    width = max((len(cells) for _, cells in rows), default=0)

    def filled(letters: re.Pattern[str], other: re.Pattern[str]) -> list[int]:
        return [sum(column < len(cells) and letters.search(cells[column]) is not None and other.search(cells[column]) is None
                    for _, cells in rows) for column in range(width)]

    chinese = filled(HAN, RUSSIAN)
    term_column = chinese.index(max(chinese)) if any(chinese) else 0
    # The headings say nothing about what the columns hold.
    rows = [(number, cells) for number, cells in rows if term_column < len(cells) and HAN.search(cells[term_column])]
    russian = filled(RUSSIAN, HAN)
    if not any(russian):
        raise ValueError("В таблице не нашлось столбца с китайскими терминами и столбца с русским переводом.")
    columns = [column for column in range(width) if column != term_column and russian[column] * 2 > max(russian)]
    noted = [column for column in range(width) if column not in (term_column, columns[0]) and russian[column]]
    entries: dict[str, object] = {}
    lines: dict[str, int] = {}
    for number, cells in rows:
        term, translation, note = ((cells[column] if column is not None and column < len(cells) else "")
                                   for column in (term_column, columns[0], noted[0] if noted else None))
        if not translation:
            # The name has no translation yet.
            continue
        entry = {"ru": translation, "strict": False, "note": note} if note else translation
        if entries.setdefault(term, entry) != entry:
            raise ValueError(f"Термин {term!r} переведён по-разному в строках {lines[term]} и {number}.")
        lines.setdefault(term, number)
    return entries
