"""What is said and what is told, apart: a quality of the speech is no quality of the one who speaks."""

import re
from functools import lru_cache
from itertools import product

_QUOTED = re.compile("“([^“”]*)”|「([^「」]*)」|『([^『』]*)』")
# «— Не ходи, — сказал он. — Там темно.»: a dash after the end of a phrase begins another part.
_DASH = re.compile(r"(?:^|(?<=[.,!?…:»”]))\s*[—–]\s+")
_QUOTES = re.compile("«([^«»]*)»|“([^“”]*)”|„([^„“]*)“")
# More parts than these are a conversation that nobody can take apart for sure.
_MOST, _UNSURE = 14, 5
_WORD = re.compile(r"[^\W\d_]")


def _here(source: str) -> list[tuple[bool, str]] | None:
    """The parts of the original in order: whether it is speech, and its words."""
    parts: list[tuple[bool, str]] = []
    end = 0
    for found in _QUOTED.finditer(source):
        parts += [(False, source[end:found.start()]), (True, found[1] or found[2] or found[3] or "")]
        end = found.end()
    parts.append((False, source[end:]))
    # Words inside a sentence are a name or a thought: 他说的“朋友”是谁？
    if any(not spoken and _QUOTED.sub("", words).strip("，。：:,. ") and place + 1 < len(parts) and not re.search("[：:，,。！？…”」]$|(?:道|说|问|喊)$", words.rstrip())
           for place, (spoken, words) in enumerate(parts)):
        return None
    return [(spoken, words) for spoken, words in parts if _WORD.search(words)]


def _there(translation: str, order: tuple[bool, ...]) -> list[tuple[bool, str]] | None:
    """The same of the translation, when only one way of telling them apart fits the original."""
    text, spoken = translation.strip(), sum(order)
    if not _DASH.search(text):
        parts, end = [], 0
        for found in _QUOTES.finditer(text):
            parts += [(False, text[end:found.start()]), (True, found[1] or found[2] or found[3] or "")]
            end = found.end()
        parts.append((False, text[end:]))
        return [(speech, words) for speech, words in parts if _WORD.search(words)]
    pieces = [piece for piece in _DASH.split(text)]
    opened = not pieces[0].strip()
    pieces = [piece.strip() for piece in pieces if piece.strip()]
    if not pieces or len(pieces) > _MOST:
        return None
    ways: list[tuple[bool, ...]] = []
    for place, piece in enumerate(pieces):
        before = pieces[place - 1] if place else ""
        first = _WORD.search(piece)
        ways.append((opened,) if not place else (False,) if first is not None and first[0].islower() and before[-1:] in ",!?…" and "»" not in before else
                    (True,) if before.endswith(":") else (True, False))
    if sum(len(way) > 1 for way in ways) > _UNSURE:
        return None
    # Two parts of the story never stand side by side: nothing would divide them.
    fitting = [way for way in product(*ways) if sum(way) == spoken and not any(not one and not other for one, other in zip(way, way[1:]))
               and (not all(order) or all(way))]
    # The order of the original decides between several.
    if len(fitting) != 1 and order not in fitting:
        return None
    return list(zip(fitting[0] if len(fitting) == 1 else order, pieces))


@lru_cache(maxsize=64)
def spoken_apart(source: str, translation: str) -> tuple[tuple[str, str], ...]:
    """The speeches side by side with their translations, and then the story around them. Empty when it is not sure which is which."""
    if (ours := _here(source)) is None or not any(speech for speech, _ in ours):
        return ()
    said, told = [words for speech, words in ours if speech], [words for speech, words in ours if not speech]
    if (theirs := _there(translation, tuple(speech for speech, _ in ours))) is None:
        return ()
    said_there, told_there = [words for speech, words in theirs if speech], [words for speech, words in theirs if not speech]
    if len(said) != len(said_there) or bool(told) != bool(told_there):
        return ()
    pairs = list(zip(said, said_there))
    pairs += zip(told, told_there) if len(told) == len(told_there) else [("".join(told), " ".join(told_there))] if told else []
    return tuple(pairs)
