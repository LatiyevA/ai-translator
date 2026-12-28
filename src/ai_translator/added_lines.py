"""Lines of a ready translation that nobody would look for in its original: those of the site, notes of the translator, an advertisement in every chapter."""

import re
from collections import Counter
from collections.abc import Sequence

from .site_words import russian_site_line

_NOTE = re.compile(
    r"\W*(?:(?:прим(?:\.|ечани[еяй])\s*(?:пер|ред|корр|анл|от\s+(?:пер|ред|анл)|автора\s+перевода)|п\s?[./]\s?п\s?[.:]|т/п\s?:|t/?n\s?:|(?:от|слово|комментарий)\s+(?:переводчика|редактора|команды)\b)"
    r"|\[\d{1,3}\]\s+\w)", re.IGNORECASE)
_AUTHOR = re.compile(r"\W*(?:от|слово|слова|послесловие)\s+автора\b", re.IGNORECASE)
_PICTURE = re.compile(r"[\[(<*]\s*(?:изображение|картинка|иллюстрация|рисунок|арт|фото|image|img)\s*\d*\s*[\])>*]", re.IGNORECASE)
_AUTHOR_THERE = re.compile("作者|题外话|題外話|[PpＰ][SsＳ]|求票|求订|求月票")
_LETTER = re.compile("[A-Za-zА-Яа-яЁё]")
_DATE = re.compile(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}(?:[\s,в]+\d{1,2}:\d{2}(?::\d{2})?)?")
# «Глава 5. Дорога», «12. Снег»: the names of the chapters differ by their numbers.
_HEADING = re.compile(r"(?<!\w)(?:глава|гл\.|часть|том|книга|эпизод|раздел|chapter)\s*№?\s*\d|\W*\d+(?!\d*[./-]\d)", re.IGNORECASE)
# A cry or an answer may come five times in a story; a longer line does not.
_TIMES, _LEAST = 5, 10


def _plain(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split())).casefold()


def added_lines(source: Sequence[str], translation: Sequence[str]) -> dict[int, bool]:
    """The places of such lines; a line is worth a remark unless it is an honest note."""
    author = any(_AUTHOR_THERE.search(text) for text in source)
    usual = max(Counter(source).values(), default=0)
    amounts = Counter(_plain(text) for text in translation if len(text) <= 600 and (_DATE.fullmatch(text.strip()) or len(_LETTER.findall(text)) >= _LEAST
                      and not text.lstrip().startswith(("—", "–", "-", "«")) and _HEADING.match(text) is None and re.search(r"(?<!\w)глава\s+\d", text, re.IGNORECASE) is None))
    least = max(_TIMES, 2 * usual + 1)
    if sum(amount for amount in amounts.values() if amount >= least) > len(translation) / 2:
        # A book that says one thing over and over is no translation with an advertisement.
        amounts.clear()
    found = {}
    for place, text in enumerate(translation):
        if russian_site_line(text):
            found[place] = True
        elif len(text) <= 600 and (_NOTE.match(text) or not author and _AUTHOR.match(text)) or _PICTURE.fullmatch(text.strip()):
            found[place] = False
        elif amounts[_plain(text)] >= least:
            found[place] = True
    return found


def told_once(rows: Sequence[tuple[int, str, str]], texts: Sequence[str]) -> list[tuple[int, str, str]]:
    """The remarks with those on one and the same line, which stands in every chapter, made one."""
    same: dict[tuple[str, str], list[tuple[int, str, str]]] = {}
    for row in rows:
        if row[1] in ("site_lines", "not_in_original"):
            same.setdefault((_plain(texts[row[0]]), row[1]), []).append(row)
    first = {group[0]: len(group) for group in same.values() if len(group) > 2}
    gone = {row for group in same.values() if len(group) > 2 for row in group[1:]}
    return [(*row[:2], f"{row[2]} Таких строк {first[row]}.") if row in first else row for row in rows if row not in gone]
