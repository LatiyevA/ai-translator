"""A translation that is checked without its original: its own words, its names and the numbers of its chapters."""

from collections import Counter
from collections.abc import Iterator, Sequence
from pathlib import Path

from .added_lines import told_once
from .checking import KIND_NAMES, Check, Pair, Paragraph, bilingual, read_translation
from .gender import GenderUse
from .own_words import TORN, ends, english_names, quotes, spellings, used_names, words
from .pipeline import CYRILLIC

# A gap larger than this is another numbering.
_LOST_CHAPTERS = 30
_SENTENCE_ENDS = tuple("。！？!?….”」』\"')）》】～~")


def _chapters(paragraphs: Sequence[Paragraph]) -> Iterator[tuple[int, str, str]]:
    before, heading = None, ""
    for place, paragraph in enumerate(paragraphs):
        if (number := paragraph.opens) is None:
            continue
        if before is not None and before + 1 < number <= before + 1 + _LOST_CHAPTERS:
            lost = f"нет главы {before + 1}" if number == before + 2 else f"нет глав с {before + 1} по {number - 1}"
            yield place, "chapters", f"После главы {before} идёт глава {number}: {lost}."
        elif number == before and paragraph.text != heading:
            yield place, "chapters", f"Две главы подряд под номером {number}."
        before, heading = number, paragraph.text


def _genders(texts: Sequence[str]) -> Iterator[tuple[int, str, str]]:
    use: GenderUse[int] = GenderUse(used_names(texts)[0])
    for place, text in enumerate(texts):
        use.read(text, place)
    for doubt in use.doubts():
        yield doubt.place, "gender_changes", str(doubt)


class OwnCheck(Check):
    """A translation that is looked over by itself, since nobody has its original."""

    kind_names = KIND_NAMES | {"unverified": "фразы и кавычки"}

    def __init__(self, translation: Path) -> None:
        paragraphs = read_translation(translation)
        if not any(CYRILLIC.search(item.text) for item in paragraphs):
            raise ValueError(f"В книге {translation.name} нет русского текста. Без оригинала проверяется готовый перевод, а с ним укажите обе книги: сначала оригинал.")
        self.translation, self.original, self.encoding = translation, translation, None
        self.entries, self.terms = {}, {}
        self.pairs, chapter = [], ""
        for place, item in enumerate(paragraphs, 1):
            chapter = item.text if item.begins else chapter
            self.pairs.append(Pair("", item.text, chapter, place, item.begins))
        self.paragraphs = self.translated = len(paragraphs)
        self.matched = 1.0
        # A bilingual book has its original in itself.
        self.beside = Check(translation, translation) if bilingual(translation) else None
        if self.beside is not None:
            own = {pair.place: pair for pair in self.beside.pairs if pair.translation}
            self.pairs = [own.get(pair.place, pair) if own.get(pair.place, pair).translation == pair.translation else pair for pair in self.pairs]
        # The wrong spelling of a name → the usual one.
        self.renames: dict[str, str] = {}
        texts = [" ".join(item.text.split()) for item in paragraphs]
        rows = [*words(texts), *spellings(texts, self.renames), *english_names(texts, self.renames), *_genders(texts), *_chapters(paragraphs), *ends(texts), *quotes(texts)]
        self.found = [(self.pairs[place], kind, reason) for place, kind, reason in told_once(sorted(dict.fromkeys(rows), key=lambda row: row[0]), texts)]
        if self.beside is not None:
            # A line that the original leaves without an end is no torn one.
            self.found = [row for row in self.found if row[2] != TORN or not row[0].source or row[0].source.rstrip()[-1:] in _SENTENCE_ENDS]
            told = {(pair.place, reason) for pair, _, reason in self.found}
            self.found = sorted([*self.found, *(row for row in self.beside.found if (row[0].place, row[2]) not in told)], key=lambda row: row[0].place)
        self.kinds = Counter(kind for _, kind, _ in self.found)

    @property
    def mendable(self) -> int:
        return 0

    def amounts(self) -> str:
        if self.beside is not None:
            return f"Абзацев в переводе {self.translated}, он сверен с оригиналом из самой книги."
        return f"Абзацев в переводе {self.translated}, оригинала нет, поэтому смысл не сверялся."
