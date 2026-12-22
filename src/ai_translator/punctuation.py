"""Russian marks for the Chinese punctuation that a model leaves in its translation."""

import re

from .formats import ANCHOR, HAN

_PLAIN = {"，": ",", "、": ",", "。": ".", "！": "!", "？": "?", "：": ":", "；": ";", "（": "(", "）": ")", "％": "%", "\u3000": " "}
_OPENING, _CLOSING = "《「『〈", "》」』〉"
_CHINESE = re.compile(rf"[{''.join(_PLAIN)}{_OPENING}{_CLOSING}]|…{{2,}}|—{{2,}}")
_CYRILLIC = re.compile("[А-Яа-яЁё]")
_MARKS = rf"(?:{ANCHOR.pattern})*"
_BEFORE = re.compile(rf"([^⟦⟧]){_MARKS}$")
_AFTER = re.compile(rf"{_MARKS}([^⟦⟧])")


def _word(character: str) -> bool:
    return character.isalnum()


def russian_punctuation(text: str) -> str:
    """«Он сказал：“Да。”» with Russian marks and the spaces they need: a full-width mark carries its space inside.

    Marks beside a Chinese character belong to a quotation of the original and stay. So does everything in a text
    with letters but no Russian ones, such as an address or an English line.
    """
    if not _CHINESE.search(text) or not _CYRILLIC.search(text) and any(map(str.isalpha, ANCHOR.sub("", text))):
        return text
    parts: list[str] = []
    end = depth = 0
    for match in _CHINESE.finditer(text):
        parts.append(text[end:match.start()])
        end = match.end()
        mark = match[0]
        found = _BEFORE.search(text, max(0, match.start() - 200), match.start())
        before = found[1] if found else ""
        found = _AFTER.match(text, end)
        after = found[1] if found else ""
        if HAN.fullmatch(before or " ") or HAN.fullmatch(after or " "):
            parts.append(mark)
            continue
        depth += text.count("«", match.start() - len(parts[-1]), match.start()) - text.count(
            "»", match.start() - len(parts[-1]), match.start())
        leading = trailing = False
        if mark[0] == "…":
            mark = "…"
        elif mark[0] == "—":
            mark = "—"
            leading, trailing = _word(before), _word(after)
        elif mark in _OPENING:
            mark = "„" if depth > 0 else "«"
            depth += 1
            leading = _word(before) or before in ",.!?:;…)"
        elif mark in _CLOSING:
            depth -= 1
            mark = "“" if depth > 0 else "»"
            trailing = _word(after) or after in "—("
        else:
            mark = _PLAIN[mark]
            if mark == "(":
                leading = _word(before) or before in ",.!?:;…»"
            elif mark == ")":
                trailing = _word(after) or after in "—«"
            elif mark in ",.!?:;":
                # 12：30 is a time and 3，5 a decimal.
                numeric = mark in ",.:" and before.isdecimal() and after.isdecimal()
                trailing = not numeric and (_word(after) or after != "" and after in "«„—(《「『〈（")
        if leading and before:
            # The space goes before the markup that opens here: «слово ⟦A1⟧(». A mark follows its word otherwise.
            parts.append(" ")
        parts.append(mark)
        if trailing:
            parts.append(" ")
    parts.append(text[end:])
    return "".join(parts)
