"""A finished book as a PDF for printing: a page of A5 with fields, numbers of the pages and the contents at the end, as Russian books have them."""

import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .ebook import Novel, Original, Picture, Section, _label, typeset
from .emphasis import runs
from .footnotes import _MARK, without_marks

if TYPE_CHECKING:
    from PySide6.QtGui import QTextDocument

NEEDS_QT = ("Чтобы сохранить PDF, нужна десктопная часть программы: uv sync --extra desktop, а в Linux ещё пакет libegl1. Без неё сохраните книгу страницей .html и напечатайте её "
            "в PDF из браузера.")
_FAMILIES = ["PT Serif", "Georgia", "Times New Roman", "Noto Serif", "Liberation Serif", "DejaVu Serif"]
_TEXT, _SMALL, _NOTE = 10.5, 9.0, 8.5
_HEADINGS = {1: 15.0, 2: 13.0}
_MARGINS = 16, 15, 16, 18
# The number stands so many millimetres below the text.
_NUMBER_BELOW = 5.0


def can_print() -> bool:
    """Whether Qt is there with all that it needs. Asked before a translation that is to become a PDF."""
    try:
        import PySide6.QtWidgets  # noqa: F401
    except ImportError:
        return False
    return True


def _chapters(book: Novel) -> Iterable[list[Section]]:
    """Every chapter begins a page; the parts inside it follow each other."""
    group: list[Section] = []
    for section in book.sections:
        if group and section.level <= 1:
            yield group
            group = []
        group.append(section)
    if group:
        yield group


def write_pdf(book: Novel, output: Path) -> None:
    if not can_print():
        raise ValueError(NEEDS_QT)
    from PySide6.QtCore import QMarginsF, QPointF, QRectF, QSizeF, Qt, QUrl
    from PySide6.QtGui import (
        QFont, QFontMetricsF, QGuiApplication, QImage, QPageLayout, QPageSize, QPainter, QPdfWriter, QTextBlockFormat, QTextCharFormat, QTextCursor,
        QTextDocument, QTextImageFormat,
    )
    from PySide6.QtWidgets import QApplication

    if QGuiApplication.instance() is None:
        if sys.platform.startswith("linux") and not os.environ.get("QT_QPA_PLATFORM"):
            # A command needs fonts, not a screen.
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
        # Qt keeps no reference to the application, and without one it has no fonts.
        # The one of the window, so that a window may still be opened later in the same process.
        write_pdf.application = QApplication(["ai-translator"])  # type: ignore[attr-defined]

    paper = QPdfWriter(str(output))
    paper.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A5), QPageLayout.Orientation.Portrait, QMarginsF(*_MARGINS), QPageLayout.Unit.Millimeter))
    paper.setTitle(f"{book.title} — {book.author}" if book.author else book.title)
    paper.setCreator("ai-translator")
    width, height = float(paper.width()), float(paper.height())
    millimetre = paper.resolution() / 25.4

    def font(size: float, *, italic: bool = False) -> QFont:
        found = QFont()
        found.setFamilies(_FAMILIES)
        found.setStyleHint(QFont.StyleHint.Serif)
        found.setPointSizeF(size)
        found.setItalic(italic)
        return found

    def characters(size: float, **options: bool) -> QTextCharFormat:
        look = QTextCharFormat()
        look.setFont(font(size, **options))
        return look

    def block(alignment: Qt.AlignmentFlag, *, indent: float = 0.0, above: float = 0.0, below: float = 0.0) -> QTextBlockFormat:
        look = QTextBlockFormat()
        look.setAlignment(alignment)
        look.setTextIndent(indent * millimetre)
        look.setTopMargin(above * millimetre / stretch)
        look.setBottomMargin(below * millimetre / stretch)
        look.setLineHeight(118.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        return look

    def document() -> tuple["QTextDocument", QTextCursor]:
        page = QTextDocument()
        page.documentLayout().setPaintDevice(paper)
        page.setDocumentMargin(0)
        page.setDefaultFont(font(_TEXT))
        page.setPageSize(QSizeF(width, height))
        return page, QTextCursor(page)

    # Qt stretches pictures and the space above and below a paragraph from the screen to the paper, and leaves the indents alone.
    stretch = 1.0
    page, cursor = document()
    cursor.insertBlock(block(Qt.AlignmentFlag.AlignLeft, above=1.0))
    plain, _ = document()
    QTextCursor(plain).insertBlock()
    tops = [sheet.documentLayout().blockBoundingRect(sheet.lastBlock()).top() for sheet in (page, plain)]
    stretch = max(1.0, (tops[0] - tops[1]) / millimetre)
    centre, justified = Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignJustify

    def put(cursor: QTextCursor, text: str, shape: QTextBlockFormat, look: QTextCharFormat) -> None:
        if cursor.position():
            cursor.insertBlock(shape, look)
        else:
            cursor.setBlockFormat(shape)
            cursor.setBlockCharFormat(look)
        above = QTextCharFormat(look)
        above.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSuperScript)
        for part, italic, bold in runs(text):
            own = look
            if italic or bold:
                own = QTextCharFormat(look)
                own.setFontItalic(italic)
                own.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
            written = 0
            for mark in _MARK.finditer(part):
                cursor.insertText(part[written:mark.start()], own)
                cursor.insertText(mark[1], above)
                written = mark.end()
            cursor.insertText(part[written:], own)

    images: dict[Any, Any] = {}

    def draw(cursor: QTextCursor, picture: Any, tallest: float) -> None:
        image = images.get(picture)
        if image is None:
            image = images[picture] = QImage.fromData(picture.data)
        if image.isNull():
            return
        name = f"picture-{picture.data[:0].hex()}{len(picture.data)}-{hash(picture)}"
        cursor.document().addResource(QTextDocument.ResourceType.ImageResource, QUrl(name), image)
        # A small picture is printed as it is, at 150 dots to the inch, and a large one takes the page.
        scale = min(width / image.width(), tallest / image.height(), paper.resolution() / 150)
        look = QTextImageFormat()
        look.setName(name)
        look.setWidth(image.width() * scale / stretch)
        look.setHeight(image.height() * scale / stretch)
        shape = QTextBlockFormat()
        shape.setAlignment(centre)
        shape.setTopMargin(3 * millimetre / stretch)
        shape.setBottomMargin(3 * millimetre / stretch)
        if cursor.position():
            cursor.insertBlock(shape)
        else:
            cursor.setBlockFormat(shape)
        cursor.insertImage(look)

    painter = QPainter()
    if not painter.begin(paper):
        raise OSError(f"Не удалось создать PDF: {output}")
    printed = 0

    def print_pages(page: "QTextDocument") -> None:
        nonlocal printed
        # Every line is drawn once and on its own page: a page drawn as a whole has the edges of its neighbours too, and a search finds them.
        sheets: list[list[tuple[Any, float, float]]] = [[] for _ in range(page.pageCount())]
        paragraph = page.begin()
        while paragraph.isValid():
            shape = paragraph.layout()
            for place in range(shape.lineCount()):
                line, start = shape.lineAt(place), shape.position()
                number = min(len(sheets) - 1, int((start.y() + line.y() + line.height() / 2) // height))
                sheets[number].append((line, start.x(), start.y() - number * height))
            paragraph = paragraph.next()
        for sheet in sheets:
            if printed:
                paper.newPage()
            printed += 1
            for line, x, y in sheet:
                line.draw(painter, QPointF(x, y))
            painter.setFont(font(_SMALL))
            painter.drawText(QRectF(0, height + _NUMBER_BELOW * millimetre, width, 6 * millimetre), centre, str(printed))

    try:
        if book.cover is not None and not (image := QImage.fromData(book.cover.data)).isNull():
            whole = paper.pageLayout().fullRectPixels(paper.resolution())
            inside = paper.pageLayout().paintRectPixels(paper.resolution())
            scale = min(whole.width() / image.width(), whole.height() / image.height())
            size = QSizeF(image.width() * scale, image.height() * scale)
            painter.drawImage(QRectF((whole.width() - size.width()) / 2 - inside.x(), (whole.height() - size.height()) / 2 - inside.y(), size.width(), size.height()), image)
            paper.newPage()
            printed += 1
        for text, size_, top in ((book.author, 13.0, 0.25), (book.title, 22.0, 0.34)):
            painter.setFont(font(size_))
            painter.drawText(QRectF(0, height * top, width, height * 0.5), centre | Qt.TextFlag.TextWordWrap, text)
        printed += 1
        contents: list[tuple[int, str, int]] = []
        for group in _chapters(book):
            page, cursor = document()
            notes: list[int] = []
            headings: list[tuple[int, str, int]] = []
            for section in group:
                if section.title:
                    put(cursor, section.title, block(centre, above=9 if cursor.position() else 4, below=6), characters(_HEADINGS.get(max(1, section.level), 11.5)))
                    headings.append((max(1, section.level), without_marks(_label(section)), cursor.position()))
                separated = False
                for text in section.paragraphs:
                    if isinstance(text, Picture):
                        draw(cursor, text.image, height * 0.9)
                    elif isinstance(text, Original):
                        look = characters(_SMALL)
                        look.setForeground(Qt.GlobalColor.darkGray)
                        put(cursor, text, block(justified, below=1.5), look)
                    elif text:
                        put(cursor, typeset(text), block(justified, indent=5, above=5 if separated else 0), characters(_TEXT))
                        notes += [int(number) for number in _MARK.findall(text)]
                    separated = not text
            for place, number in enumerate(number for number in dict.fromkeys(notes) if number in book.notes):
                put(cursor, f"{number}. {book.notes[number]}", block(justified, above=0 if place else 6), characters(_NOTE))
            if not cursor.position():
                continue
            layout = page.documentLayout()
            contents += [(level, title, printed + 1 + int(layout.blockBoundingRect(page.findBlock(position)).top() // height)) for level, title, position in headings]
            print_pages(page)
        if len(contents) > 1:
            metrics = QFontMetricsF(font(_SMALL), paper)
            line, dot = metrics.lineSpacing() * 1.25, metrics.horizontalAdvance(".")
            row = 3.5
            lines = int(height // line)
            for place, (level, title, number) in enumerate(contents):
                if not place or row >= lines:
                    paper.newPage()
                    printed += 1
                    painter.setFont(font(_HEADINGS[1]))
                    if not place:
                        painter.drawText(QRectF(0, 0, width, 4 * line), centre, "Содержание")
                    else:
                        row = 0
                    painter.setFont(font(_SMALL))
                    painter.drawText(QRectF(0, height + _NUMBER_BELOW * millimetre, width, 6 * millimetre), centre, str(printed))
                left = min(level - 1, 5) * 4 * millimetre
                end = metrics.horizontalAdvance(str(number))
                shown = metrics.elidedText(title, Qt.TextElideMode.ElideRight, width - left - end - 4 * dot)
                baseline = row * line + metrics.ascent()
                painter.drawText(QPointF(left, baseline), shown)
                # The dots stand under each other on every line.
                first = int((left + metrics.horizontalAdvance(shown)) / (2 * dot)) + 1
                for step in range(first, int((width - end - dot) / (2 * dot))):
                    painter.drawText(QPointF(step * 2 * dot, baseline), ".")
                painter.drawText(QPointF(width - end, baseline), str(number))
                row += 1
    finally:
        painter.end()
    if not output.exists() or not output.stat().st_size:
        raise OSError(f"Не удалось записать PDF: {output}")
