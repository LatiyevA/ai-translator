"""Lines of a ready translation that nobody would look for in its original: those of the site, notes of the translator, an advertisement in every chapter."""

import re
from collections import Counter
from collections.abc import Sequence

from .markup import HAN
from .site_words import russian_site_line
from .txt_structure import site_line

_NOTE = re.compile(
    r"\W*(?:(?:прим(?:\.|ечани[еяй])\s*(?:пер|ред|корр|анл|от\s+(?:пер|ред|анл)|автора\s+перевода)|п\s?[./]\s?п\s?[.:]|т/п\s?:|t/?n\s?:|(?:от|слово|комментарий)\s+(?:переводчика|редактора|команды)\b)"
    r"|\[\d{1,3}\]\s+\w)", re.IGNORECASE)
_AUTHOR = re.compile(r"\W*(?:от|слово|слова|послесловие)\s+автора\b", re.IGNORECASE)
_AUTHOR_SPEAKS = re.compile(r"[（(【\[*\s]*(?:作者(?:有[话話](?:要)?[说說]|的[话話])|题外话|題外話|(?:PS|ps|Ps|P\.S|ＰＳ)\d*\s*[:：.。，,\s])")
_PICTURE = re.compile(r"[\[(<*]\s*(?:изображение|картинка|иллюстрация|рисунок|арт|фото|image|img)\s*\d*\s*[\])>*]", re.IGNORECASE)
_AUTHOR_THERE = re.compile("作者|题外话|題外話|[PpＰ][SsＳ]|求票|求订|求月票")
_LETTER = re.compile("[A-Za-zА-Яа-яЁё]")
_DATE = re.compile(r"\d{1,4}[./-]\d{1,2}[./-]\d{1,4}(?:[\s,в]+\d{1,2}:\d{2}(?::\d{2})?)?")
# «Глава 5. Дорога», «12. Снег»: the names of the chapters differ by their numbers.
_HEADING = re.compile(r"(?<!\w)(?:глава|гл\.|часть|том|книга|эпизод|раздел|chapter)\s*№?\s*\d|\W*\d+(?!\d*[./-]\d)", re.IGNORECASE)
# A cry or an answer may come five times in a story; a longer line does not.
_TIMES, _LEAST, _SIGNS = 5, 10, 4
# «Он кивнул и ничего не сказал.» comes again in a long novel, but not in every third chapter.
_OFTEN = 0.3
# The words of the author after a chapter are no longer than so many paragraphs.
_SPEECH = 12


def _plain(text: str) -> str:
    return re.sub(r"\d+", "#", " ".join(text.split())).casefold()


def added_lines(source: Sequence[str], translation: Sequence[str], chapters: int = 0) -> dict[int, bool]:
    """The places of such lines; a line is worth a remark unless it is an honest note."""
    author = any(_AUTHOR_THERE.search(text) for text in source)
    usual = max((amount for text, amount in Counter(source).items() if amount >= _TIMES and not site_line(text)), default=0)
    amounts = Counter(_plain(text) for text in translation if len(text) <= 600 and (_DATE.fullmatch(text.strip()) or len(_LETTER.findall(text)) >= _LEAST
                      and not text.lstrip().startswith(("—", "–", "-", "«")) and _HEADING.match(text) is None and re.search(r"(?<!\w)глава\s+\d", text, re.IGNORECASE) is None))
    least = max(_TIMES, 2 * usual + 1, int(chapters * _OFTEN))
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


def left_out(source: Sequence[str], headings: Sequence[bool], translation: Sequence[str]) -> set[int]:
    """The places of the lines of the original that translators leave out: 求月票！, the words of the author, an advertisement in every chapter.

    ``translation`` is given without the lines that have been added to it. Nothing is left out when it has paragraphs for these lines as well.
    """
    usual = max(Counter(translation).values(), default=0)
    amounts = Counter(_plain(text) for text, heading in zip(source, headings, strict=True) if not heading and len(HAN.findall(text)) >= _SIGNS)
    found = {place for place, (text, heading) in enumerate(zip(source, headings, strict=True))
             if not heading and (site_line(text) or amounts[_plain(text)] >= max(_TIMES, 2 * usual + 1, int(sum(headings) * _OFTEN)))}
    if not any(_AUTHOR.match(text) for text in translation):
        ends = [place for place, heading in enumerate(headings) if heading] + [len(source)]
        for place, text in enumerate(source):
            if not headings[place] and _AUTHOR_SPEAKS.match(text):
                end = next(end for end in ends if end > place)
                # The author may speak in the middle of a chapter, and the story goes on after it.
                found.update(range(place, end) if end - place <= _SPEECH else (place,))
    rest = len(source) - len(found) - len(translation)
    return found if abs(rest) < abs(rest + len(found)) and len(found) <= len(source) / 2 else set()
