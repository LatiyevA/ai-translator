"""A place of a text quoted in a report."""


def snippet(text: str, start: int, end: int, around: int = 40) -> str:
    """The text from ``start`` to ``end`` with a little of its surroundings, on one line and in whole Russian words."""
    first, last = max(0, start - around), min(len(text), end + around)
    while 0 < first < start and _inside_word(text, first):
        first += 1
    while end < last < len(text) and _inside_word(text, last):
        last -= 1
    return ("…" if first else "") + " ".join(text[first:last].split()) + ("…" if last < len(text) else "")


def _inside_word(text: str, place: int) -> bool:
    # Chinese has no spaces, so only letters with a case are kept together.
    return all(character.isalpha() and character.lower() != character.upper() for character in text[place - 1:place + 1])
