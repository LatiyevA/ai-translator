"""A form whose sections fold: the settings that a person has made once do not stand between the book and the button."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import cast

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractButton, QFormLayout, QLayout, QLineEdit, QSizePolicy, QToolButton, QWidget


def _widgets(row: QWidget | QLayout | None) -> Iterator[QWidget]:
    if isinstance(row, QWidget):
        yield row
    elif row is not None:
        for place in range(row.count()):
            if (item := row.itemAt(place)) is not None:
                yield from _widgets(item.widget() or item.layout())


class SectionForm(QFormLayout):
    """Rows below a heading belong to it. A folded heading tells how many of its settings are in use."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._sections: dict[int, QToolButton] = {}
        self._folded: set[int] = set()
        # The rows that the chosen action has no use for, whether their section is folded or not.
        self._needless: set[int] = set()

    def add_section(self, name: str) -> QToolButton:
        heading = QToolButton()
        heading.setText(name)
        heading.setProperty("section", name)
        heading.setAccessibleName(f"Раздел «{name}»")
        heading.setToolTip("Свернуть или развернуть раздел")
        heading.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        heading.setArrowType(Qt.ArrowType.DownArrow)
        heading.setAutoRaise(True)
        heading.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        font = heading.font()
        font.setBold(True)
        heading.setFont(font)
        self.addRow(heading)
        row = self.rowCount() - 1
        self._sections[row] = heading
        heading.clicked.connect(lambda: self._fold(row, row not in self._folded))
        return heading

    def _place(self, row: QWidget | QLayout | int) -> int:
        if isinstance(row, int):
            return row
        found = self.getLayoutPosition(row) if isinstance(row, QLayout) else self.getWidgetPosition(row)
        return cast(tuple[int, object], found)[0]

    def _section(self, place: int) -> int | None:
        """The row of the heading that the row stands under."""
        return max((start for start in self._sections if start < place), default=None) if place not in self._sections else None

    def _below(self, start: int) -> range:
        return range(start + 1, min((other for other in self._sections if other > start), default=self.rowCount()))

    def setRowVisible(self, row: QWidget | QLayout | int, on: bool) -> None:
        place = self._place(row)
        (self._needless.discard if on else self._needless.add)(place)
        section = self._section(place)
        super().setRowVisible(place, on and section not in self._folded)
        if section is not None:
            self._name(section)

    def _used(self, start: int) -> int:
        """The settings of a section that a person has ticked or filled in."""
        used = 0
        for place in self._below(start):
            if place in self._needless:
                continue
            for role in (QFormLayout.ItemRole.SpanningRole, QFormLayout.ItemRole.FieldRole):
                if (item := self.itemAt(place, role)) is None:
                    continue
                for widget in _widgets(item.widget() or item.layout()):
                    used += (isinstance(widget, QAbstractButton) and widget.isCheckable() and widget.isChecked() and widget.isEnabled()
                             or isinstance(widget, QLineEdit) and bool(widget.text().strip()))
                break
        return used

    def _name(self, start: int) -> None:
        heading = self._sections[start]
        used = self._used(start) if start in self._folded else 0
        heading.setText(f"{heading.property('section')}{f' · задано: {used}' if used else ''}")

    def _fold(self, start: int, folded: bool) -> None:
        (self._folded.add if folded else self._folded.discard)(start)
        self._sections[start].setArrowType(Qt.ArrowType.RightArrow if folded else Qt.ArrowType.DownArrow)
        for place in self._below(start):
            super().setRowVisible(place, not folded and place not in self._needless)
        self._name(start)

    def folded_sections(self) -> list[str]:
        return [str(self._sections[start].property("section")) for start in sorted(self._folded)]

    def fold(self, names: Iterable[str]) -> None:
        """Fold the sections of these names and open the others."""
        names = set(names)
        for start, heading in self._sections.items():
            self._fold(start, heading.property("section") in names)

    def reveal(self, widget: QWidget) -> None:
        """Open the section that hides a field the person has to see."""
        for start in self._folded:
            for place in self._below(start):
                for role in (QFormLayout.ItemRole.SpanningRole, QFormLayout.ItemRole.FieldRole):
                    item = self.itemAt(place, role)
                    if item is not None and widget in _widgets(item.widget() or item.layout()):
                        self._fold(start, False)
                        return
