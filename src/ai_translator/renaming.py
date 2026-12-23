"""Another spelling of a name in a finished translation, in every case and with no requests: «Чена Вея» becomes «Чэня Вэя»."""

import re
import sqlite3
from collections import Counter
from collections.abc import Iterable, Mapping
from contextlib import suppress

from .seal import seal, sealed

# The endings by case: nominative, genitive, dative, instrumental, prepositional; then the plural, «Чены».
_MASCULINE: dict[str, tuple[str, ...]] = {
    "": ("", "а", "у", "ом|ем|ём", "е", "ы|и", "ов|ей", "ам", "ами", "ах"),
    "ь": ("ь", "я", "ю", "ем|ём", "е", "и", "ей", "ям", "ями", "ях"),
    "й": ("й", "я", "ю", "ем|ём", "е", "и", "ев", "ям", "ями", "ях"),
}
_FEMININE: dict[str, tuple[str, ...]] = {
    "а": ("а", "ы|и", "е", "у", "ой|ою|ей|ею", "", "ам", "ами", "ах"),
    "я": ("я", "и", "е", "ю", "ей|ею|ёй", "ь", "ям", "ями", "ях"),
}
_WORD = re.compile(r"[^\W\d_]+")
# Markup may begin or end inside a name: Чен ⟦A1⟧Вей⟦A2⟧.
_MARKER = "⟦[^⟦⟧]*⟧"
_WORD_OR_MARKER = re.compile(rf"{_MARKER}|[^\W\d_]+")
_BETWEEN = {joint: rf"(?:{_MARKER})*{pattern}(?:{_MARKER})*" for joint, pattern in ((" ", "[ \u00a0]+"), ("-", "-"))}
_JOINT = re.compile(r"[ \u00a0]+|-")


def _class(word: str) -> tuple[str, dict[str, tuple[str, ...]]] | None:
    """The last letter that goes and the endings, or None for a name that never changes: Ли, Сяо, Ма."""
    last = word[-1].lower()
    if last in "ьй" and len(word) > 1:
        return last, _MASCULINE
    if last in "ая" and len(word) > 2:
        return last, _FEMININE
    return None if last in "аеёиоуыэюя" else ("", _MASCULINE)


class _Word:
    """One word of a name: its old forms by case and the new form of every case."""

    def __init__(self, old: str, new: str) -> None:
        self.old, self.new, self.same = old, new, old.lower() == new.lower()
        known, wanted = _class(old), _class(new)
        self.cases = {old.lower(): 0}
        self.forms: list[str] = []
        # Whether the text shows the case of this word, and whether the new one needs it.
        self.tells, self.asks = known is not None, wanted is not None and not self.same
        if known is not None:
            stem = old[:len(old) - len(known[0])].lower()
            # The first cases win where two of them look alike.
            for case, endings in enumerate(known[1][known[0]]):
                for ending in endings.split("|"):
                    self.cases.setdefault(stem + ending, case)
        if wanted is not None:
            stem = new[:len(new) - len(wanted[0])].lower()
            self.forms = [stem + endings.split("|")[0] for endings in wanted[1][wanted[0]]]
        if not self.same and known is not None and wanted is not None and known[1] is not wanted[1]:
            raise ValueError(f"Имена «{old}» и «{new}» склоняются по-разному, поэтому замена испортит падежи и согласование. "
                             "Измените перевод имени в глоссарии и переведите книгу снова.")

    @property
    def pattern(self) -> str:
        forms = sorted(self.cases, key=lambda form: (-len(form), form))
        return "(?:" + "|".join(re.sub("[её]", "[её]", re.escape(form)) for form in forms) + ")"

    def case(self, found: str) -> int:
        plain = found.lower().replace("ё", "е")
        return next(case for form, case in self.cases.items() if form.replace("ё", "е") == plain)

    def written(self, found: str, case: int) -> str:
        return found if self.same else _cased(self.forms[case] if self.forms else self.new.lower(), found, self.new)


def _words(old: str, new: str) -> list[_Word]:
    words = [_Word(before, after) for before, after in zip(_WORD.findall(old), _WORD.findall(new))]
    if any(word.asks and not word.tells for word in words) and not any(word.tells for word in words):
        raise ValueError(f"Имя «{old}» не склоняется, а «{new}» склоняется: по готовому тексту падеж не узнать. "
                         "Измените перевод имени в глоссарии и переведите книгу снова.")
    return words


def _cased(word: str, found: str, sample: str) -> str:
    """The new form with the capitals of the new name, or all in capitals as the text has it."""
    if len(found) > 1 and found.isupper():
        return word.upper()
    return "".join(letter.upper() if place < len(sample) and sample[place].isupper() else letter for place, letter in enumerate(word))


def parse_rename(text: str) -> tuple[str, str]:
    """«Чен Вей=Чэнь Вэй»; an empty right side takes the change back."""
    old, separator, new = (" ".join(part.split()) for part in text.partition("="))
    if not separator or not old:
        raise ValueError(f"Замена имени записывается так: «Чен Вей=Чэнь Вэй». Получено: «{text[:80]}».")
    if new:
        words, others = _WORD.findall(old), _WORD.findall(new)
        for name, parts in ((old, words), (new, others)):
            if not parts or "".join(_JOINT.split(name)) != "".join(parts):
                raise ValueError(f"В имени «{name}» могут быть только буквы, пробелы и дефисы.")
        if len(words) != len(others):
            raise ValueError(f"В именах «{old}» и «{new}» разное число слов. Заменить можно слово на слово.")
        if old.lower() == new.lower():
            raise ValueError(f"Имя «{old}» и новое написание совпадают.")
        _words(old, new)
    return old, new


class Renames:
    """The names that the reader wants otherwise, applied to every text that goes into the book."""

    def __init__(self, pairs: Mapping[str, str] | None = None) -> None:
        self.pairs = dict(pairs or {})
        # How many times each old name was found.
        self.found: Counter[str] = Counter()
        # The names of the latest change that an earlier one had put into the book.
        self.followed: set[str] = set()
        self.names = sorted(self.pairs, key=lambda old: (-len(old), old))
        self.words = [_words(old, self.pairs[old]) for old in self.names]
        patterns = []
        # «Чен Вей» goes before «Чен».
        for number, (old, words) in enumerate(zip(self.names, self.words)):
            joined = words[0].pattern + "".join(_BETWEEN["-" if joint == "-" else " "] + word.pattern
                                                for joint, word in zip(_JOINT.findall(old), words[1:]))
            # A name begins with a capital, so «чен» inside a sentence is another word.
            patterns.append(f"(?P<n{number}>{'(?=[A-ZА-ЯЁ])' if old[0].isupper() else ''}(?i:{joined}))")
        self.pattern = re.compile(rf"(?<!\w)(?:{'|'.join(patterns)})(?!\w)") if patterns else None

    def apply(self, text: str, *, count: bool = True) -> str:
        """The text with the new names. Done twice it changes nothing more."""
        if self.pattern is None:
            return text
        if count:
            self.found.update(self.names[self._number(match)] for match in self.pattern.finditer(text))
        return self.pattern.sub(self._renamed, text)

    @staticmethod
    def _number(match: re.Match[str]) -> int:
        return int((match.lastgroup or "n0")[1:])

    def _renamed(self, match: re.Match[str]) -> str:
        number = self._number(match)
        words, written = self.words[number], [part for part in _WORD_OR_MARKER.findall(match[0]) if part[0] != "⟦"]
        # A name that does not change by case, Ли Вея, learns it from the word beside it.
        shown = next((word.case(found) for word, found in zip(words, written) if word.tells), 0)
        pairs = iter(zip(words, written))

        def renamed(part: re.Match[str]) -> str:
            if part[0][0] == "⟦":
                return part[0]
            word, found = next(pairs)
            return word.written(found, word.case(found) if word.tells else shown)
        return _WORD_OR_MARKER.sub(renamed, match[0])

    def changed(self, wanted: Iterable[tuple[str, str]]) -> "Renames":
        """These names with the new ones among them.

        A name that was renamed already goes on to its last spelling, so the pairs always begin with what the model wrote.
        """
        pairs, followed = dict(self.pairs), set()
        for old, new in wanted:
            known = next((name for name in pairs if name.lower() == old.lower()), None)
            if known is not None:
                del pairs[known]
            elif not new:
                raise ValueError(f"Имя «{old}» в этой книге не заменялось, возвращать нечего.")
            if not new:
                continue
            if any(value.lower() == old.lower() for value in pairs.values()):
                followed.add(old)
                pairs = {name: new if value.lower() == old.lower() else value for name, value in pairs.items()}
                # Back to the first spelling.
                pairs = {name: value for name, value in pairs.items() if name.lower() != value.lower()}
            if any(name.lower() == new.lower() for name in pairs):
                raise ValueError(f"Имя «{new}» само заменяется в этой книге. Сначала отмените ту замену: «{new}=».")
            pairs[old] = new
        changed = Renames(pairs)
        changed.followed = followed
        return changed

    def missing(self, wanted: Iterable[tuple[str, str]]) -> list[str]:
        """The wanted names that the text did not have. One that only an earlier rename had made is forgotten."""
        absent = [old for old, new in wanted if new and old in self.pairs and not self.found[old]]
        for old in self.followed.intersection(absent):
            del self.pairs[old]
        return [old for old in absent if old not in self.followed]

    @classmethod
    def stored(cls, db: sqlite3.Connection) -> "Renames":
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'renames'").fetchone():
            return cls()
        pairs: dict[str, str] = {}
        for old, new, mark in db.execute("SELECT old, new, mac FROM renames"):
            # A later version may refuse what this one accepted, and that is no reason to stop a translation.
            with suppress(ValueError):
                if sealed("rename", old, new, mark):
                    pairs.update([parse_rename(f"{old}={new}")])
        return cls(pairs)

    def save(self, db: sqlite3.Connection) -> None:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS renames (old TEXT PRIMARY KEY, new TEXT NOT NULL, mac TEXT NOT NULL)")
            db.execute("DELETE FROM renames")
            db.executemany("INSERT INTO renames VALUES (?, ?, ?)", [(old, new, seal("rename", old, new)) for old, new in self.pairs.items()])
