"""Footnotes to the measures, titles and things of Chinese life that a translation names in Russian letters.

A mark is put into the translated text after the first mention, and each format turns it into a link when the book is ready.
"""

import re
from collections.abc import Callable, Iterable
from functools import partial
from typing import TYPE_CHECKING

from lxml import etree

from .emphasis import plain
from .markup import EPUB_TYPE, XLINK_HREF, _name
from .realia import Mentions, Term

if TYPE_CHECKING:
    from .formats import Unit

# Characters for private use, which no book prints.
_OPEN, _CLOSE = "\uf8f0", "\uf8f1"
_MARK = re.compile(f"{_OPEN}([0-9]+){_CLOSE}")
# A link cannot stand in another one, and headings go to the contents.
_NO_LINKS = frozenset(("a", "title", "h1", "h2", "h3", "h4", "h5", "h6", "subtitle", "option", "button", "textarea", "text", "tspan"))
Notes = dict[int, str]


def without_marks(text: str) -> str:
    """The words alone: no marks of the notes, of italics or of bold type."""
    return plain(_MARK.sub("", text))


class Footnotes:
    """Remembers the text that every paragraph gets, to put the marks into it once the book is ready."""

    def __init__(self, units: "Iterable[Unit]") -> None:
        self.texts: "list[tuple[Unit, Callable[[str], None], list[str]]]" = []
        for unit in units:
            # Only a paragraph can show its original; names, headings and lines of the contents cannot. One link cannot stand
            # in another, so a paragraph with a link leaves the note to the next mention.
            if unit.show_original is not None and not unit.link_labels:
                last: list[str] = []
                self.texts.append((unit, unit.replace, last))
                unit.replace = partial(self._replace, unit.replace, last)

    @staticmethod
    def _replace(write: Callable[[str], None], last: list[str], text: str) -> None:
        last[:] = [text]
        write(text)

    def place(self, own: Iterable[Term] = ()) -> Notes:
        """Mark the first mention of every term, those of the user's glossary too. The notes by number."""
        mentions = Mentions(own)
        notes: Notes = {}
        for unit, write, last in self.texts:
            if not last or last[0] == unit.source:
                continue
            text = last[0]
            marks = []
            for end, term, note, _ in sorted(mentions.take(unit.visible_text(unit.source), text)):
                notes[len(notes) + 1] = f"{term[:1].upper()}{term[1:]} — {note}."
                marks.append((end, len(notes)))
            for end, number in reversed(marks):
                text = f"{text[:end]}{_OPEN}{number}{_CLOSE}{text[end:]}"
            if marks:
                write(text)
        return notes


def _split(root: etree._Element, notes: Notes, link: Callable[[etree._Element, int], etree._Element]) -> list[int]:
    """Turn the marks under ``root`` into links. The numbers of the notes that got one."""
    placed: list[int] = []
    for node in list(root.iter()):
        for field in ("text", "tail"):
            text = getattr(node, field)
            if not text or _OPEN not in text:
                continue
            if not isinstance(node.tag, str) and field == "text":
                continue
            holder = node if field == "text" else node.getparent()
            if holder is None or any(_name(element) in _NO_LINKS for element in (holder, *holder.iterancestors())):
                setattr(node, field, without_marks(text))
                continue
            parts = _MARK.split(_MARK.sub(lambda mark: mark[0] if int(mark[1]) in notes else "", text))
            setattr(node, field, parts[0])
            place = 0 if field == "text" else holder.index(node) + 1
            for number, after in zip(map(int, parts[1::2]), parts[2::2], strict=True):
                reference = link(holder, number)
                reference.tail = after
                holder.insert(place, reference)
                place += 1
                placed.append(number)
    return sorted(placed)


# Some readers look for the attribute by the very name «epub:type».
_OPS = {"epub": etree.QName(EPUB_TYPE).namespace}


def link_page(root: etree._Element, notes: Notes, *, epub3: bool) -> bool:
    """The notes of one page of an EPUB, at its end. Whether the page has any."""
    body = root.find("{*}body")
    if body is None:
        return False
    space = f"{{{namespace}}}" if (namespace := etree.QName(body).namespace) else ""

    def link(_: etree._Element, number: int) -> etree._Element:
        raised = etree.Element(space + "sup")
        anchor = etree.SubElement(raised, space + "a", {"id": f"ai-ref-{number}", "href": f"#ai-note-{number}"}, nsmap=_OPS if epub3 else None)
        anchor.text = str(number)
        if epub3:
            anchor.set(EPUB_TYPE, "noteref")
        return raised

    placed = _split(body, notes, link)
    for number in placed:
        note = etree.SubElement(body, space + ("aside" if epub3 else "div"), {"id": f"ai-note-{number}"}, nsmap=_OPS if epub3 else None)
        if epub3:
            note.set(EPUB_TYPE, "footnote")
        line = etree.SubElement(note, space + "p")
        back = etree.SubElement(line, space + "a", href=f"#ai-ref-{number}")
        back.text, back.tail = str(number), f" {notes[number]}"
    return bool(placed)


def link_fb2(root: etree._Element, notes: Notes) -> None:
    """The notes of an FB2, in its body of notes."""
    namespace = etree.QName(root).namespace
    bodies = root.findall("{*}body")
    if not bodies:
        return
    own = next((body for body in bodies if body.get("name", "").strip().casefold() == "notes"), None)
    # The notes of the book itself have numbers too.
    sign = "" if own is None else "*"

    def add(parent: etree._Element, name: str, text: str | None = None, **attributes: str) -> etree._Element:
        node = etree.SubElement(parent, etree.QName(namespace, name).text, attributes)
        node.text = text
        return node

    def link(_: etree._Element, number: int) -> etree._Element:
        anchor = etree.Element(etree.QName(namespace, "a").text, {XLINK_HREF: f"#ai-note-{number}", "type": "note"},
                               nsmap={"l": etree.QName(XLINK_HREF).namespace})
        anchor.text = f"[{sign}{number}]"
        return anchor

    placed = sorted(number for body in bodies for number in _split(body, notes, link))
    if not placed:
        return
    if own is None:
        own = etree.Element(etree.QName(namespace, "body").text, name="notes")
        bodies[-1].addnext(own)
        add(add(own, "title"), "p", "Примечания")
    for number in placed:
        section = add(own, "section", id=f"ai-note-{number}")
        add(add(section, "title"), "p", f"{sign}{number}")
        add(section, "p", notes[number])


def with_notes(line: str, notes: Notes) -> tuple[str, list[str]]:
    """A line of a TXT without its marks, and the notes to print under it."""
    return without_marks(line), [f"* {notes[number]}" for number in map(int, _MARK.findall(line)) if number in notes]
