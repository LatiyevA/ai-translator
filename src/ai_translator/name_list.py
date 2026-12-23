"""The list of names and terms at the end of a translated book: its reader meets dozens of Chinese names."""

from collections.abc import Iterable

NAME_LIST_TITLE = "Имена и термины"
# A name that the book mentions once needs no reminder.
MENTIONS = 2


def name_lines(glossary: dict, texts: Iterable[str]) -> list[str]:
    """A line for every name and every explained term of the book, in the order of the Russian alphabet.

    ``texts`` are the paragraphs of the original. A term such as «внутренняя сила» says nothing new without a note.
    """
    text = "\n".join(texts)
    listed: dict[str, tuple[list[str], str]] = {}
    for term, entry in glossary.items():
        russian, note, spellings = (entry, "", [term]) if isinstance(entry, str) else (
            entry["ru"], entry.get("note", ""), [term, *entry.get("aliases", [])])
        if not note and russian == russian.lower() or sum(text.count(spelling) for spelling in set(spellings)) < MENTIONS:
            continue
        originals, earlier = listed.get(russian, ([], ""))
        listed[russian] = ([*originals, term], earlier or " ".join(note.split()).rstrip("."))
    return [f"{russian} ({', '.join(originals)})" + (f" — {note}" if note else "")
            for russian, (originals, note) in sorted(listed.items(), key=lambda item: item[0].casefold().replace("ё", "е"))]
