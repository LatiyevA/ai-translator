"""Single paragraphs translated again at the reader's word; every later run of the book uses the new text."""

import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .formats import ANCHOR, Book, Unit, _mirror_key, _mirrored
from .markup import HAN
from .pipeline import (
    INVALID_TEXT, TERM_NOTES, TRANSLATION_SCHEMA, Glossary, Piece, Requests, _RequiredTerms, _blocks, _context_text, _normalize_form, _relevant, _tidy,
    _translations, changed_by_tidying, open_state_readonly,
)
from .pairs import book_paragraphs
from .renaming import Renames
from .seal import seal, sealed
from .txt_reading import typed_text

FIX_PROMPT = """Читатель недоволен русским переводом одного абзаца. Его китайский текст дан в blocks, нынешний перевод —
в draft. Поле remark содержит замечание читателя: учти его. Пустое поле remark значит, что абзац нужно перевести
заново, точнее и живее. Сверяйся с оригиналом: не придумывай событий и деталей и ничего не пропускай.
Сохраняй числа, отрицания, действующее лицо и направление действия. Используй формы из glossary, склоняй их по
грамматике. Поле style задаёт пожелания редактора. before и after — соседние абзацы готового перевода: новый текст
должен читаться с ними слитно, но повторять их не нужно. Верни одну запись с полным новым текстом абзаца.
Метки вида ⟦A1⟧ — границы разметки. Сохрани их число, вид и порядок. Каждая пара в link_labels указывает границы
непустой подписи ссылки. null означает край блока."""
SHOWN = 3
# Excel keeps so many characters of a cell.
MAX_SHEET_CELL = 32_000
# «是。 #2»: one of the paragraphs with the same text.
_NUMBERED = re.compile(r"(.*\S)\s+#([1-9][0-9]{0,4})", re.DOTALL)
# Stands for a remark where the reader took a new translation back.
UNFIXED = "--unfix"
_SENTENCE_END = tuple("。！？!?…”」』")


@dataclass(frozen=True)
class Wish:
    """What the reader wants of one paragraph: another translation, a text of their own or the earlier translation."""

    phrase: str
    remark: str = ""
    text: str | None = None
    undo: bool = False
    # Already known for a row of a table, so the phrase only names it for the reader.
    unit: Unit | None = None


def read_wishes(path: Path) -> list[Wish]:
    """One paragraph a line: «фраза», «фраза => замечание» or «фраза := свой текст». Lines with # are notes."""
    try:
        lines = typed_text(path).splitlines()
    except UnicodeDecodeError:
        raise ValueError(f"Файл исправлений {path} должен быть в кодировке UTF-8.") from None
    wishes = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        phrase, separator, value = min((line.partition(mark) for mark in ("=>", ":=")), key=lambda parts: len(parts[0]))
        if not phrase.strip() or separator == ":=" and not value.strip():
            raise ValueError(f"Файл исправлений {path}, строка {number}: ожидается «фраза => замечание» или "
                             "«фраза := свой текст».")
        wishes.append(Wish(phrase.strip(), text=value.strip()) if separator == ":=" else Wish(phrase.strip(), value.strip()))
    if not wishes:
        raise ValueError(f"В файле исправлений {path} нет ни одной фразы.")
    return wishes


def saved_renames(state: Path) -> dict[str, str]:
    """The names that the cache of the book renames."""
    if not state.is_file():
        return {}
    with open_state_readonly(state) as source:
        return Renames.stored(source).pairs


def write_wishes(path: Path, entries: list[tuple[str, str]], renames: Mapping[str, str] | None = None) -> None:
    """The original of every fixed paragraph and its text, as ``read_wishes`` takes them; ``renames`` stand in a note."""
    lines = ["# Исправленные абзацы: оригинал := текст книги. Файл для --fix-file."]
    if renames:
        lines += ["# Заменённые имена, их переносит отдельная команда: " + " ".join(f'--rename "{old}={new}"' for old, new in renames.items())]
    for source, text in entries:
        lines.append(f"{phrase_of(source)} := {_typed(text)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_list(path: Path, wishes: Iterable[Wish]) -> None:
    """The wishes as ``read_wishes`` takes them, one line each."""
    lines = [f"{phrase_of(wish.phrase)} := {_typed(wish.text)}" if wish.text is not None else f"{phrase_of(wish.phrase)} => {_typed(wish.remark)}"
             for wish in wishes]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_doubts(path: Path, rows: Iterable[tuple[str, str, str]]) -> None:
    """The proofreading rows (what was noticed, the original, the remark) as ``read_wishes`` takes them.

    A paragraph with several rows gets one line, because every line is a request of its own.
    """
    paragraphs: dict[str, tuple[list[str], list[str]]] = {}
    for reason, source, remark in rows:
        reasons, remarks = paragraphs.setdefault(phrase_of(source), ([], []))
        reasons.extend(map(_typed, reason.splitlines()))
        remarks.append(_typed(remark))
    lines = ["# Места, которые стоит проверить: оригинал => замечание для модели. Файл для --fix-file.",
             "# Удалите строки абзацев, где всё верно: каждая оставшаяся строка — новый перевод абзаца."]
    for phrase, (reasons, remarks) in paragraphs.items():
        lines += ["", *(f"# {reason}" for reason in reasons), f"{phrase} => {' '.join(dict.fromkeys(remarks))}"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def phrase_of(source: str) -> str:
    """The original as the start of a line. The search for a phrase ignores such marks, so nothing is lost."""
    return _typed(re.sub("=>|:=", " ", source)).lstrip("# ")


def saved_fixes(state: Path, book: Book) -> list[tuple[str, str]]:
    """What ``write_wishes`` takes: the fixes of the book in its cache, read without changing it."""
    if not state.is_file():
        return []
    with open_state_readonly(state) as source:
        return Fixes(source, book).entries()


@dataclass
class _Paragraph:
    unit: Unit
    # The model's own translation and the one the book gets, which differ in a fixed paragraph.
    own: str
    text: str


class Fixes:
    def __init__(self, db: sqlite3.Connection, book: Book, *, track: bool = False, renames: Renames | None = None) -> None:
        """The stored fixes; with ``track`` the paragraphs of the finished book are kept to look for a phrase.

        ``renames`` replaces the stored spellings of the names.
        """
        self.renames = Renames.stored(db) if renames is None else renames
        self.book = book
        self.stored: dict[str, str] = {}
        if db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fixes'").fetchone():
            self.stored = {key: body for key, body, mark in db.execute("SELECT key, body, mac FROM fixes")
                           if sealed("fix", key, body, mark)}
        self.remarks: dict[str, str] = {}
        if track and db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'fix_remarks'").fetchone():
            self.remarks = dict(db.execute("SELECT key, mark FROM fix_remarks"))
        self.track = track
        # The originals of the fixed paragraphs; a title counts once, although the tables of contents repeat it.
        self.applied: set[str] = set()
        self.paragraphs: dict[int, _Paragraph] = {}
        self._keys: dict[int, str] = {}
        self._searched: dict[str, str] = {}
        if self.stored or track:
            # The place of the paragraph may move when the book gets new chapters, so the text names it.
            seen: Counter[str] = Counter()
            for section in book.sections:
                for unit in section:
                    seen[unit.source] += 1
                    identity = f"{seen[unit.source]}\0{unit.source}".encode("utf-8", errors="surrogatepass")
                    self._keys[id(unit)] = hashlib.sha256(identity).hexdigest()

    def of(self, unit: Unit) -> str | None:
        """The stored fix of the paragraph, if it still fits the original."""
        fixed = self.stored.get(self._keys.get(id(unit), ""))
        return None if fixed is None or ANCHOR.findall(fixed) != ANCHOR.findall(unit.source) else fixed

    def apply(self, unit: Unit, text: str) -> str:
        """The text for the book: the fix of this paragraph, if there is one, with the names as the reader wants them."""
        text = self.renames.apply(text)
        if (fixed := self.of(unit)) is not None:
            self.applied.add(_title(unit) or unit.source)
            fixed = self.renames.apply(fixed)
        if self.track:
            self.paragraphs[id(unit)] = _Paragraph(unit, text, text if fixed is None else fixed)
        return text if fixed is None else fixed

    def entries(self) -> list[tuple[str, str]]:
        """The original and the text of every fixed paragraph in the order of the book, a repeated title once."""
        entries: dict[str, tuple[str, str]] = {}
        # One of several paragraphs with the same text needs its number to be found again.
        texts = [(id(unit), _searched(unit.visible_text(unit.source))) for _, _, unit, repeats in book_paragraphs(self.book) if not repeats]
        amounts, seen, numbers = Counter(text for _, text in texts), Counter[str](), {}
        for identity, text in texts:
            seen[text] += 1
            if amounts[text] > 1:
                numbers[identity] = f" #{seen[text]}"
        for section in self.book.sections:
            for unit in section:
                key = self._keys.get(id(unit), "")
                if (fixed := self.stored.get(key)) is not None:
                    title = _title(unit)
                    entries.setdefault(title or key, (ANCHOR.sub("", unit.visible_text(unit.source)) + (numbers.get(id(unit), "") if title is None else ""),
                                                      ANCHOR.sub("", unit.visible_text(fixed))))
        return list(entries.values())

    def without_terms(self, glossary: Glossary) -> list[str]:
        """The fixed paragraphs that lack a required form, for example of a name changed in the glossary since then."""
        def named(text: str) -> str:
            return self.renames.apply(text, count=False)

        # A text of the reader has the name as the book writes it now, whatever the glossary says to the model.
        required = _RequiredTerms({term: {**entry, "ru": named(entry["ru"]), "forms": list(map(named, entry["forms"]))}
                                   for term, entry in glossary.items() if isinstance(entry, dict)}, whole_words=True)
        lacking = []
        for section in self.book.sections:
            for unit in section:
                fixed = self.stored.get(self._keys.get(id(unit), ""))
                if fixed is not None and required.missing(ANCHOR.sub("", unit.visible_text(unit.source)),
                                                                   named(ANCHOR.sub("", unit.visible_text(fixed)))) is not None:
                    lacking.append(_excerpt(unit.visible_text(fixed)))
        return lacking

    def find(self, phrase: str) -> tuple[Unit, bool]:
        """The only paragraph with the phrase, and whether the phrase is only in what a fix has replaced already.

        A Chinese phrase, as the proofreading report quotes it, is looked for in the original. «是。 #2» is the second
        of several paragraphs that are all just that.
        """
        if (numbered := _NUMBERED.fullmatch(phrase.strip())) is not None and (same := self._same(numbered[1])):
            if (number := int(numbered[2])) > len(same):
                raise ValueError(f"Абзацев с текстом «{_excerpt(numbered[1])}» в книге {len(same)}, а указан № {number}.")
            return same[number - 1], False
        wanted = _searched(phrase)
        if not wanted:
            raise ValueError("Укажите фразу из перевода.")
        original = HAN.search(phrase) is not None
        for replaced in (False,) if original else (False, True):
            found = [(paragraph.unit, text) for paragraph in self.paragraphs.values()
                     if (not replaced or paragraph.own != paragraph.text)
                     and wanted in (text := self._compared(paragraph.unit.visible_text(
                         paragraph.unit.source if original else paragraph.own if replaced else paragraph.text)))]
            if len(found) > 1:
                found = [(unit, text) for unit, text in found if text == wanted] or found
            if len(found) > 1 and len(titles := {_title(unit) for unit, _ in found}) == 1 and None not in titles:
                # One title above the chapter, in the tables of contents and in the page's own header.
                found = [max(found, key=lambda item: (len(item[0].markup_markers), self._in_the_text(item[0])))]
            if len(found) > 1 and len({text for _, text in found}) == 1 and found[0][1] == wanted:
                raise ValueError(f"Абзацев с этим самым текстом в книге несколько: {len(found)}. "
                                 f"Добавьте к фразе номер нужного по порядку в книге, например: {_excerpt(phrase)} #2")
            if len(found) > 1:
                places = "; ".join(f"«{_excerpt(self.text(unit))}»" for unit, _ in found[:SHOWN])
                more = f" и ещё {len(found) - SHOWN}" if len(found) > SHOWN else ""
                raise ValueError(f"Фраза встречается в нескольких абзацах: {places}{more}. Скопируйте больше текста, "
                                 "чтобы она указывала на один абзац.")
            if found:
                return found[0][0], replaced
        raise ValueError("Фраза не найдена в готовом переводе. Скопируйте её из книги без изменений, из одного абзаца. "
                         "Параметры запуска должны быть теми же, что при переводе.")

    def table_wishes(self, rows: list[tuple[str, str, str]]) -> tuple[list[Wish], list[str]]:
        """The paragraphs that the reader has changed in the table of --save-pairs, and the originals the book does not have."""
        book: dict[str, list[Unit]] = {}
        for _, _, unit, repeats in book_paragraphs(self.book):
            if not repeats and id(unit) in self.paragraphs:
                book.setdefault(self._compared(unit.visible_text(unit.source)), []).append(unit)
        table: dict[str, list[tuple[str, str]]] = {}
        for _, original, translation in rows:
            table.setdefault(self._compared(original), []).append((original, _typed(translation)))
        wishes, strange = [], []
        for key, cells in table.items():
            units = book.get(key, [])
            texts = [_typed(self.text(unit)) for unit in units]
            if len(cells) != len(texts):
                # Nobody can tell which of the equal paragraphs is gone from the table.
                strange += [original for original, translation in cells if translation and translation not in texts]
                continue
            for number, ((original, translation), text, unit) in enumerate(zip(cells, texts, units), 1):
                # A spreadsheet cuts a long cell off.
                if translation and translation != text and not (len(translation) > MAX_SHEET_CELL and text.startswith(translation[:MAX_SHEET_CELL])):
                    wishes.append(Wish(f"{original} #{number}" if len(cells) > 1 else original, text=translation, unit=unit))
        return wishes, strange

    def _compared(self, text: str) -> str:
        """``_searched``, kept for the next phrase of a list."""
        if (found := self._searched.get(text)) is None:
            found = self._searched[text] = _searched(text)
        return found

    def _same(self, phrase: str) -> list[Unit]:
        """The paragraphs whose whole text is the phrase, in the order of the book."""
        wanted, original = _searched(phrase), HAN.search(phrase) is not None
        return [unit for _, _, unit, repeats in book_paragraphs(self.book) if not repeats and id(unit) in self.paragraphs and wanted
                and self._compared(unit.visible_text(unit.source) if original else self.text(unit)) == wanted]

    def _in_the_text(self, unit: Unit) -> bool:
        return any(unit is other for section in self.book.narrative_sections for other in self.book.sections[section])

    def text(self, unit: Unit) -> str:
        return unit.visible_text(self.paragraphs[id(unit)].text)

    def own(self, unit: Unit) -> str:
        return self.paragraphs[id(unit)].own

    def ask(self, requests: Requests, stage: str, unit: Unit, remark: str, glossary: Glossary, notes: dict[str, str],
            own_terms: Glossary, *, renew: bool = True, unchecked: list[tuple[int, str]] | None = None) -> str:
        """A new translation of the paragraph from the model of the given stage.

        Without ``renew`` the same remark on the same text gets its stored answer. ``unchecked`` receives what the
        reader should compare with the original.
        """
        settings = requests.settings
        section = next(index for index, units in enumerate(self.book.sections) if any(unit is other for other in units))
        units = self.book.sections[section]
        place = next(index for index, other in enumerate(units) if other is unit)
        piece = Piece(unit, unit.source, True, True, section, section, tuple(unit.link_labels), tuple(unit.positioned_labels))
        relevant = _relevant(glossary, [unit.visible_text(unit.source)])
        strict = {term: entry for term, entry in relevant.items() if isinstance(entry, dict)}
        payload: dict[str, Any] = {
            "fandom": settings.fandom, "style": settings.style, "blocks": _blocks([piece]),
            "glossary": {term: entry["ru"] if isinstance(entry, dict) else entry for term, entry in relevant.items()},
            "before": self._around(units[:place][::-1], settings.preceding_chars, _title(unit), last=True),
            "after": self._around(units[place + 1:], settings.following_chars, _title(unit), last=False),
            "draft": self.paragraphs[id(unit)].text, "remark": _typed(remark),
        }
        instructions = FIX_PROMPT
        if explained := {term: notes[term] for term in relevant if term in notes}:
            payload["term_notes"] = explained
            instructions += TERM_NOTES
        if strict:
            payload["required_terms"] = strict
            instructions += "\nСохрани явное употребление required_terms, выбирая ru или одну из forms."
        def validate(response: dict) -> list[str]:
            if unchecked is None:
                return _translations(response, [piece], payload["glossary"], strict)
            unchecked.clear()
            return _translations(response, [piece], payload["glossary"], strict, unchecked, True)

        text, = requests.run(stage, instructions, payload, TRANSLATION_SCHEMA, validate, renew=renew)
        return _tidy(text, unit.visible_text(unit.source), changed_by_tidying(own_terms))

    def written(self, unit: Unit, text: str) -> str:
        """The reader's own text of the paragraph with the markup of the book put back into it."""
        text = _typed(text)
        if not text or INVALID_TEXT.search(text) or ANCHOR.search(text):
            raise ValueError("Свой текст абзаца пуст или содержит недопустимые символы.")
        marked = _with_markers(self.paragraphs[id(unit)].text, text)
        for first, last in unit.link_labels:
            label = marked.split(first, 1)[1] if first else marked
            if not ANCHOR.sub("", label.split(last, 1)[0] if last else label).strip():
                raise ValueError("В абзаце есть ссылка, а в новом тексте для неё не осталось слов. Сохраните слова ссылки.")
        return marked

    def _around(self, units: list[Unit], limit: int, title: str | None, *, last: bool) -> str:
        """The finished text next to the paragraph, up to the limit; ``units`` start with the nearest one."""
        texts: list[str] = []
        for unit in units:
            if limit <= 0 or id(unit) not in self.paragraphs:
                break
            if _title(unit) is not None and _title(unit) == title:
                continue
            text = _context_text(Piece(unit, self.paragraphs[id(unit)].text, True, True, 0, 0))
            texts.append(text[-limit:] if last else text[:limit])
            limit -= len(text) + 1
        return "\n".join(reversed(texts) if last else texts)

    def save(self, db: sqlite3.Connection, unit: Unit, text: str | None) -> None:
        """Store the new text of the paragraph, or with None return it to the model's own.

        A title is changed wherever the book repeats it.
        """
        title = _title(unit)
        targets = [unit] if title is None else [
            paragraph.unit for paragraph in self.paragraphs.values() if _title(paragraph.unit) == title]
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS fixes (key TEXT PRIMARY KEY, body TEXT NOT NULL, mac TEXT NOT NULL)")
            for target in targets:
                key = self._keys[id(target)]
                if text is None:
                    db.execute("DELETE FROM fixes WHERE key = ?", (key,))
                    self._put(target, self.own(target))
                elif (value := _mirrored(text, unit, target)) is not None:
                    db.execute("INSERT OR REPLACE INTO fixes VALUES (?, ?, ?)", (key, value, seal("fix", key, value)))
                    self._put(target, value)

    def remember(self, db: sqlite3.Connection, unit: Unit, remark: str) -> None:
        """Note that a list has this paragraph done, so the rest of the list can go on after a spent limit."""
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS fix_remarks (key TEXT PRIMARY KEY, mark TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO fix_remarks VALUES (?, ?)", (self._keys[id(unit)], self._mark(unit, remark)))

    def settled(self, unit: Unit, remark: str) -> bool:
        """Whether --mend should leave the paragraph alone: the reader returned it to this very text, or the model's
        answer to this remark was no better."""
        return self.remarks.get(self._keys[id(unit)]) in (self._mark(unit, UNFIXED), self._mark(unit, remark))

    def done(self, unit: Unit, remark: str) -> bool:
        """Whether the paragraph still has the text that the model gave for this very remark."""
        return self.remarks.get(self._keys[id(unit)]) == self._mark(unit, remark)

    def _mark(self, unit: Unit, remark: str) -> str:
        return hashlib.sha256(json.dumps([_typed(remark), self.paragraphs[id(unit)].text]).encode()).hexdigest()

    def _put(self, unit: Unit, text: str) -> None:
        text = self.renames.apply(text)
        self.paragraphs[id(unit)].text = text
        unit.replace(text)


def _with_markers(marked: str, text: str) -> str:
    """Put the markup markers of the earlier text between the same words of the new one."""
    markers, plain, end = [], "", 0
    for match in ANCHOR.finditer(marked):
        plain += marked[end:match.start()]
        markers.append((len(plain), match[0]))
        end = match.end()
    plain += marked[end:]
    if not markers:
        return text
    # Compared by words, since single letters match by chance and would tear a word apart.
    before, after = (re.findall(r"\d+|[^\W\d]+|\s+|[^\w\s]", value) for value in (plain, text))
    places = [0]
    for word in before:
        places.append(places[-1] + len(word))
    moved: dict[int, int] = {}
    starts = [0]
    for word in after:
        starts.append(starts[-1] + len(word))
    for tag, first, last, start, stop in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if tag == "equal":
            # A marker may stand inside a word, as before the number of a footnote.
            for place in range(places[first], places[last] + 1):
                moved.setdefault(place, starts[start] + place - places[first])
            continue
        for index in range(first, last + 1):
            # Inside a changed stretch only its edges have a place in the new text.
            moved.setdefault(places[index], starts[start + index - first if last - first == stop - start else
                                                   start if index == first else stop])
    result, end = "", 0
    for place, marker in markers:
        known = max(edge for edge in moved if edge <= place)
        position = max(end, moved[known])
        result += text[end:position] + marker
        end = position
    return result + text[end:]


def _title(unit: Unit) -> str | None:
    """The original of a title, by which its copies are found; None for a paragraph of the text."""
    source = _mirror_key(unit)
    return None if source is None or len(source) > 60 or source.endswith(_SENTENCE_END) else source


def _typed(text: str) -> str:
    """One line of what the reader typed. On macOS the window passes «й» as two characters, и and a breve."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _searched(text: str) -> str:
    """The words of the text as compared: a reader may copy it with other quotes, dashes or spaces."""
    return " ".join("".join(char if char.isalnum() else " " for char in _normalize_form(text)).split())


def equal_numbers(words: list[str]) -> list[int]:
    """The number of every paragraph among those with the same words, 0 for the only one."""
    seen: Counter[str] = Counter()
    numbers = []
    for word in words:
        seen[word] += 1
        numbers.append(seen[word])
    return [number if seen[word] > 1 else 0 for word, number in zip(words, numbers)]


Pairs = list[tuple[str, str, str]]


def other_texts(pairs: Pairs, rival: Pairs) -> dict[int, str]:
    """What another translation of the book says where it differs, by the number of the pair."""
    def keys(rows: Pairs) -> list[tuple[str, int]]:
        words = [_searched(original) for _, original, _ in rows]
        return list(zip(words, equal_numbers(words)))

    texts = {key: text.strip() for key, (_, _, text) in zip(keys(rival), rival)}
    return {place: other for place, (key, (_, _, text)) in enumerate(zip(keys(pairs), pairs))
            if (other := texts.get(key)) and other.split() != text.split()}


def _excerpt(text: str, limit: int = 60) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"
