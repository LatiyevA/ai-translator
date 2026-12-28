"""The text of a Markdown file without its marks: headings, emphasis, links, quotations and notes."""

import re
from html import unescape
from pathlib import Path

from .txt_reading import read_txt_document

MARKDOWN = frozenset({".md", ".markdown"})
_HEADING = re.compile(r"\s{0,3}#{1,6}\s+(.*?)\s*#*\s*")
_UNDERLINE = re.compile(r"\s{0,3}(?:=+|-{3,})\s*")
_RULE = re.compile(r"\s{0,3}([-*_])(?:\s*\1){2,}\s*")
_LEAD = re.compile(r"^\s*(?:>\s?)+|^\s{0,3}[*+]\s+(?=\S)")
_NOTE = re.compile(r"\[\^([^\]\s]+)\](:\s*)?")
_IMAGE = re.compile(r"!\[[^\]]*\](?:\([^)]*\)|\[[^\]]*\])")
_LINK = re.compile(r"\[([^\]]+)\]\((?:[^()\s]|\([^()]*\))*(?:\s+[\"'][^\"']*[\"'])?\)")
_TARGET = re.compile(r"\s{0,3}\[[^\]^]+\]:\s*\S+.*")
_BOLD = re.compile(r"(\*\*\*|\*\*|~~|(?<!\w)___|(?<!\w)__)(?=\S)(.+?)(?<=\S)\1")
_SLANTED = re.compile(r"(?<!\*)\*(?=[^\s*])([^*]+?)(?<=[^\s*])\*(?!\*)|(?<![\w_])_(?=[^\s_])([^_]+?)(?<=[^\s_])_(?![\w_])")
_CODE = re.compile(r"(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_TAG = re.compile(r"</?[A-Za-z][^<>]{0,300}>|<!--.*?-->")
_ESCAPED = re.compile(r"\\([\\`*_{}\[\]()#+\-.!>~|])")
# An escaped mark waits here while the others are taken away.
_HIDDEN = 0xF0000


def _plain(line: str) -> list[str]:
    line = _ESCAPED.sub(lambda found: chr(_HIDDEN + ord(found[1])), line)
    line = _IMAGE.sub("", line)
    line = _LINK.sub(r"\1", line)
    line = _NOTE.sub(lambda note: f"{note[1]}. " if note[2] else "", line)
    line = _CODE.sub(r"\2", line)
    for _ in range(3):
        line = _BOLD.sub(r"\2", line)
    line = _SLANTED.sub(lambda found: found[1] or found[2], line)
    parts = re.split(r"<br\s*/?>", line, flags=re.IGNORECASE)
    return ["".join(chr(ord(char) - _HIDDEN) if _HIDDEN < ord(char) < _HIDDEN + 128 else char for char in unescape(_TAG.sub("", part))).strip(" \t\u00a0\u3000") for part in parts]


def markdown_lines(path: Path) -> list[str]:
    source = [line.rstrip("\r\n") for line in read_txt_document(path, None, fingerprint=False).lines]
    if source and source[0].strip() == "---" and "---" in (closing := [line.strip() for line in source[1:200]]):
        # The table of an author's site: title, date and tags.
        source = source[closing.index("---") + 2:]
    lines: list[str] = []
    for line in source:
        if line.strip().startswith("```") or _TARGET.fullmatch(line):
            continue
        if _UNDERLINE.fullmatch(line) and lines and lines[-1]:
            continue
        if _RULE.fullmatch(line):
            lines.append("***")
            continue
        heading = _HEADING.fullmatch(line)
        lines += _plain(heading[1] if heading else _LEAD.sub("", line, count=1))
    return lines
