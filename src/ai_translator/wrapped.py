"""Russian texts cut into lines of a fixed width, as old electronic libraries keep them: the lines of a paragraph are put together."""

import re

_CYRILLIC = re.compile("[А-Яа-яЁё]")
_INDENT = re.compile(r"[ \t\u00a0\u3000]+(?=\S)")
_HAN = re.compile("[\u3400-\u9fff]")
_SPEECH = re.compile(r"\s*[—–-]\s")
_ENDS = re.compile(r"[.!?…:;][»”\")\]*]*\s*$")
_LEAST, _NARROWEST, _WIDEST = 20, 30, 140
# «Кто-» and «то» on the next line keep the hyphen, «сло-» and «во» do not.
_TAIL = re.compile(r"(?:то|либо|нибудь|таки|ка|де|с)(?![а-яё])", re.IGNORECASE)
_HEAD = re.compile(r"(?<![а-яё])(?:кое|кой|по|во|в|из|чуть|еле|едва|мало|давным|точь|бок|рука|нога|шаг|всё|все|вот|как|так|что|кто|где)-$", re.IGNORECASE)


def _width(lines: list[str]) -> int | None:
    """The width of the lines, or None for a text with a line to a paragraph."""
    told = [line.rstrip() for line in lines if _CYRILLIC.search(line)]
    if len(told) < _LEAST:
        return None
    lengths = sorted(map(len, told))
    width = lengths[-1 - len(lengths) // 200]
    if not _NARROWEST <= width <= _WIDEST or lengths[-1] > 1.5 * width:
        return None
    # A line that stops in the middle of a sentence was cut because the next word had no room.
    margin = min(_margin(line) for line in told)
    cut = [(line.rstrip(), after.split()[0]) for line, after in zip(lines, lines[1:])
           if _CYRILLIC.search(line) and after.strip() and not _ENDS.search(line) and _margin(after) == margin]
    full = sum(len(line) + 1 + len(word) > width - 1 for line, word in cut)
    return width if len(cut) >= max(10, 0.1 * len(told)) and full >= 0.85 * len(cut) else None


def _margin(line: str) -> int:
    return len(line) - len(line.lstrip())


def _joined(line: str, after: str) -> str:
    if line.endswith("-") and line[-2:-1].isalpha() and after[:1].islower():
        return line + after if _TAIL.match(after) or _HEAD.search(line) else line[:-1] + after
    return f"{line} {after}"


def whole_paragraphs(lines: list[str]) -> list[str]:
    """The text with a line to a paragraph; one that has it already is returned as it is."""
    if (width := _width(lines)) is None:
        return lines
    # A margin of the whole page is no indent.
    margin = min(_margin(line) for line in lines if line.strip())
    lines, width = [line[margin:] for line in lines], width - margin
    pairs = [(before, line) for before, line in zip(["", *lines], lines) if line.strip()]
    begun = [line for before, line in pairs if not before.strip() or _ENDS.search(before)]
    # Either the first line of a paragraph is set in, or an empty line parts them, or only a short line tells the end.
    indented = sum(_INDENT.match(line) is not None for line in begun) >= 0.3 * len(begun) and sum(_INDENT.match(line) is None for _, line in pairs) >= 0.2 * len(pairs)
    parted = not indented and sum(not line.strip() for line in lines) >= 0.05 * len(lines)
    found: list[str] = []
    before = ""
    for line in lines:
        text = line.strip()
        if text and before and not _HAN.search(before + text) and _goes_on(before, line, width, indented, parted):
            found[-1] = _joined(found[-1], text)
        else:
            found.append(text)
        before = line.rstrip() if text else ""
    return found


def _goes_on(before: str, line: str, width: int, indented: bool, parted: bool) -> bool:
    room = width - len(before) - 1 - len(line.split()[0])
    # A line cut much shorter than the others is a heading or a verse.
    if room > 0.4 * width or indented and _INDENT.match(line):
        return False
    return indented or parted or room < 1 and not (_ENDS.search(before) and _SPEECH.match(line))
