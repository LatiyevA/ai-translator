"""The text of a Markdown file without its marks: headings, emphasis, links, quotations and notes."""

import re
from html import unescape
from pathlib import Path

from .markup import HAN, HEADING, note_lines, shifted
from .txt_reading import read_txt_document

MARKDOWN = frozenset({".md", ".markdown"})
_HEADING = re.compile(r"\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*")
# A line under which a row of signs makes it a heading; a sentence has a scene end there.
_TITLE = re.compile(r"[^。！？!?.…”]{1,40}")
_UNDERLINE = re.compile(r"\s{0,3}(?:=+|-{3,})\s*")
_RULE = re.compile(r"\s{0,3}([-*_])(?:\s*\1){2,}\s*")
_LEAD = re.compile(r"^\s*(?:>\s?)+|^\s{0,3}[*+]\s+(?=\S)")
_NOTE = re.compile(r"\[\^([^\]\s]{1,100})\](:\s*)?")
_IMAGE = re.compile(r"!\[[^\[\]]{0,500}+\](?:\(\s*+<?(?P<at>[^)<>\"']{0,1000}+)>?\s*+(?:[\"'][^)]{0,1000}+)?\)|\[[^\]]{0,200}+\])|!\[\[(?P<inside>[^\[\]|]{1,1000}+)(?:\|[^\]]{0,200}+)?\]\]"
                    r"|<img\b[^<>]{0,2000}?\bsrc\s{0,9}=\s{0,9}[\"']?(?P<src>[^\"'<>\s]{1,1000}+)[^<>]{0,2000}+>", re.IGNORECASE)
# «title: 雪夜» at the head of a file for a site.
_CREDIT = re.compile(r"\s*(title|书名|書名|标题|標題|author|作者)\s*[:：]\s*(.+?)\s*", re.IGNORECASE)
_LINK = re.compile(r"\[([^\]]{1,1000})\]\((?:[^()\s]|\([^()]{0,200}\)){0,2000}+(?:\s+[\"'][^\"']*[\"'])?\)")
_TARGET = re.compile(r"\s{0,3}\[[^\]^]+\]:\s*\S+.*")
_BOLD = re.compile(r"(\*\*\*|\*\*|~~|(?<!\w)___|(?<!\w)__)(?=\S)(.+?)(?<=\S)\1")
_SLANTED = re.compile(r"(?<!\*)\*(?=[^\s*])([^*]+?)(?<=[^\s*])\*(?!\*)|(?<![\w_])_(?=[^\s_])([^_]+?)(?<=[^\s_])_(?![\w_])")
_CODE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_TAG = re.compile(r"</?[A-Za-z][^<>]{0,300}>|<!--.*?-->")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!>~|])")
_MARKED = re.compile(r"(?<![=\w])==(?=[^\s=])(.{1,1000}?)(?<=[^\s=])==(?![=\w])|(?<!=)==(?=[\u3400-\u9fff])([^=]{1,1000}+)==(?!=)")
_READING = re.compile(r"<r[tp]\b[^>]{0,99}>.{0,200}?</r[tp]>", re.IGNORECASE)
_SMALL = re.compile(r"<(su[pb])\b[^>]{0,99}>(.{0,200}?)</\1>|(?<=[0-9A-Za-z])([\^~])([0-9+-]{1,4}|n)\3", re.IGNORECASE)
# «|---|:-:|» under the names of the columns, and the cells of a row.
_COLUMNS = re.compile(r"\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*|\s*\|\s*:?-+:?\s*\|\s*")
_DEFINED = re.compile(r"\s{0,3}\[\^([^\]\s]+)\]:\s*(.*)")
# An escaped mark waits here while the others are taken away.
_HIDDEN = 0xF0000


def _plain(line: str) -> list[str]:
    # A backslash at the end breaks the line and is not printed.
    line = _ESCAPED.sub(lambda found: chr(_HIDDEN + ord(found[1])), line).rstrip()
    line = _READING.sub("", _IMAGE.sub("", line.removesuffix("\\")))
    line = _SMALL.sub(lambda found: shifted(line[max(0, found.start() - 6):found.start()], found[2] if found[1] else found[4],
                                            lowered=(found[1] or "").lower() == "sub" or found[3] == "~"), line)
    line = _LINK.sub(r"\1", line)
    line = _NOTE.sub(lambda note: f"{note[1]}. " if note[2] else "", line)
    line = _CODE.sub(r"\2", line)
    for _ in range(3):
        line = _BOLD.sub(r"\2", line)
    line = _MARKED.sub(lambda found: found[1] or found[2], line)
    line = _SLANTED.sub(lambda found: found[1] or found[2], line)
    parts = re.split(r"<br\s*/?>", line, flags=re.IGNORECASE)
    return ["".join(chr(ord(char) - _HIDDEN) if _HIDDEN < ord(char) < _HIDDEN + 128 else char for char in unescape(_TAG.sub("", part))).strip(" \t\u00a0\u3000") for part in parts]


def _notes(source: list[str]) -> tuple[dict[str, str], list[str]]:
    """The notes that the text points to, and the lines without them."""
    whole = "\n".join(source)
    notes: dict[str, str] = {}
    rest: list[str] = []
    name = None
    for line in source:
        if (found := _DEFINED.fullmatch(line)) is not None and found[1] not in notes and re.search(re.escape(f"[^{found[1]}]") + "(?!:)", whole) is not None:
            name = found[1]
            notes[name] = " ".join(_plain(found[2]))
        elif name is not None and line.startswith(("    ", "\t")) and line.strip():
            notes[name] += " " + " ".join(_plain(line))
        else:
            name = name if not line.strip() else None
            rest.append(line)
    return notes, rest


def _tables(source: list[str]) -> set[int]:
    """The numbers of the lines that are rows of a table: it has a line of dashes under its heading."""
    rows: set[int] = set()
    for number, line in enumerate(source):
        if number and _COLUMNS.fullmatch(line) and "|" in source[number - 1]:
            end = number + 1
            while end < len(source) and "|" in source[end]:
                end += 1
            rows.update(range(number - 1, end))
    return rows


def _titled(head: list[str], lines: list[str]) -> list[str]:
    """The title and the author that the head of the file names, unless the text begins with them."""
    said = {("title" if found[1].lower() in ("title", "书名", "書名", "标题", "標題") else "author"): found[2].strip("\"'《》 ") for line in reversed(head) if (found := _CREDIT.fullmatch(line)) is not None}
    if not HAN.search(title := said.get("title", "")) or any(title in line for line in [line for line in lines if line][:12]):
        return lines
    return [f"《{title}》", *([f"作者：{said['author']}"] if said.get("author") else []), "", *lines]


def markdown_pictures(path: Path) -> list[tuple[str, str]]:
    """What the lines say and where their pictures are, in the order of the file."""
    found: list[tuple[str, str]] = []
    for line in read_txt_document(path, None, fingerprint=False).lines:
        found += [("", place) for match in _IMAGE.finditer(line) if (place := (match["at"] or match["inside"] or match["src"] or "").strip())]
        found.append((" ".join(_plain(line.rstrip("\r\n"))), ""))
    return found


def markdown_lines(path: Path) -> list[str]:
    source = [line.rstrip("\r\n") for line in read_txt_document(path, None, fingerprint=False).lines]
    head: list[str] = []
    if source and source[0].strip() == "---" and "---" in (closing := [line.strip() for line in source[1:200]]):
        # The table of an author's site: title, date and tags.
        head, source = closing[:closing.index("---")], source[closing.index("---") + 2:]
    lines: list[str] = []
    notes, source = _notes(source)
    waiting: list[str] = []
    table = _tables(source)
    for number, line in enumerate([*source, ""]):
        if waiting and (not line.strip() or _HEADING.fullmatch(line) or _RULE.fullmatch(line)):
            # The notes stand under their paragraph, which may take several lines.
            lines += note_lines(waiting).splitlines()
            waiting = []
        if number == len(source) or number in table and _COLUMNS.fullmatch(line):
            continue
        if number in table:
            lines.append(" ".join(filter(None, (" ".join(_plain(cell)) for cell in re.split(r"(?<!\\)\|", line)))))
            continue
        waiting += [notes[found[1]] for found in _NOTE.finditer(line) if found[1] in notes]
        if line.strip().startswith("```") or _TARGET.fullmatch(line):
            continue
        if _UNDERLINE.fullmatch(line) and lines and lines[-1]:
            if _TITLE.fullmatch(lines[-1]) and not lines[-1].startswith(HEADING):
                lines[-1] = HEADING * (1 if "=" in line else 2) + lines[-1]
            continue
        if _RULE.fullmatch(line):
            lines.append("***")
            continue
        heading = _HEADING.fullmatch(line)
        plain = _plain(heading[2] if heading else _LEAD.sub("", line, count=1))
        if heading and plain[0]:
            plain[0] = HEADING * len(heading[1]) + plain[0]
        lines += plain
    return _titled(head, lines)
