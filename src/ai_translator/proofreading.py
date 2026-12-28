"""What a reader should look at in the finished translation. The checks read the text, ask the model nothing and change nothing."""

import re
import unicodedata
from collections import Counter, deque
from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median

from .addresses import Addresses
from .excerpts import doubt_kind, snippet
from .familiarity import Familiarity
from .formats import Unit
from .markup import HAN
from .gender import PLACES_SHOWN, GenderUse, noted_gender
from .known_names import is_known, known_names
from .names import CAPITALISED, LearnedNames, Strangers, misspelled
from .one_name import NamedThings
from .people import People
from .phrases import Phrases
from .roles import names_changed_roles
from .titles import Titles
from .pipeline import (
    BROKEN_OFF, CYRILLIC, LATIN, LATIN_WORD, Glossary, Group, Piece, Requests, _GroupResult, _normalize_form, _relevant, _renders,
    _renders_short, broken_off, paragraph_doubts, said_nearby,
)

# A rendering missing from fewer batches than this may be a pronoun or a synonym in its place.
RARELY_USED = 3
# A paragraph of this many characters is compared in length with the others, once there are enough of them to tell
# what is usual for this book and this model.
MEASURED_BLOCK = 40
MEASURED_BLOCKS = 20
# Real translations stay well within these bounds of the usual length; a lost or an added sentence does not.
TOO_SHORT, TOO_LONG = 0.6, 1.7
# Slips that no reader has to judge: --mend asks for a new text by itself.
SURE = frozenset(("grammar", "literal"))
# The share of the usual gender from which the rest are taken for slips.
SETTLED_GENDER = 0.8
# What to mend in a paragraph whose translation breaks off.
WHOLE = "Перевод обрывается посреди фразы: переведи абзац до конца."
# No title of a chapter is longer.
TITLE_LENGTH = 100
# Глава XVIII
_ROMAN = re.compile("M{0,3}(?:C[MD]|D?C{0,3})(?:X[CL]|L?X{0,3})(?:I[XV]|V?I{0,3})")


def _place(translation: str, word: str = "") -> str:
    """The words around ``word`` in a translation, which a reader without Chinese can judge the row by."""
    start = max(0, translation.replace("ё", "е").find(word))
    return snippet(translation, start, start + len(word), 40 if word else 80)


def same_title(one: str, other: str) -> bool:
    one, other = _normalize_form(one), _normalize_form(other)
    return len(one.split()) == len(other.split()) and (_renders(one, other) or _renders(other, one))


@dataclass
class _Wishes:
    """What to mend in a paragraph: the remarks for the model and the kinds of the rows that the report has about it."""

    piece: Piece
    remarks: dict[str, None] = field(default_factory=dict)
    kinds: list[str] = field(default_factory=list)
    # A new text of the paragraph shows at once whether such a slip is gone, so --mend asks for one by itself.
    sure: bool = False


class Proofreading:
    # The rows that ask the reader for a look at the text; the others tell what editing and review did.
    ATTENTION: dict[str, str] = {
        "meaning_changed": "смысл изменился", "number_changed": "числа и единицы", "speech_lost": "речь и вопросы", "grammar": "согласование слов", "literal": "переведено дословно", "unverified": "сверить с оригиналом", "glossary_unused": "термин не по глоссарию", "length_unusual": "необычная длина",
        "gender_changes": "род героя", "name_misspelled": "написание имени", "name_unexpected": "чужое имя", "latin_left": "латиница",
        "title_varies": "разные названия", "address_varies": "«ты» и «вы»",
        "left_untranslated": "остались на китайском", "draft_kept": "оставлен черновик"}

    def __init__(self, emit: Callable[[dict], object]):
        self.emit = emit
        self.parts = 0
        self.checked = 0
        self.findings = 0
        self.doubts: Counter[str] = Counter()
        # Glossary term: batches of the original that hold it, batches whose translation lacks its rendering, the
        # first such block.
        self.term_use: dict[str, tuple[int, int, Piece | None]] = {}
        # Russian letters per Chinese character in every long paragraph.
        self.lengths: list[tuple[float, Piece, str]] = []
        self.genders: GenderUse[Piece] | None = None
        # The paragraphs with a fix of the reader's: nothing about their text is worth reporting again.
        self.settled: set[int] = set()
        # The kinds of doubts that --mend-of has translated again as well.
        self.mended_kinds: frozenset[str] = frozenset()
        # Original → translation of every short line: a chapter is known to the reader by its Russian title.
        self.titles: dict[str, str] = {}
        # The characters without a note on their gender → for every slip, whether the book has them as a woman.
        self.unsure_genders: dict[str, list[bool]] = {}
        self.strangers: Strangers | None = None
        self.people = People({})
        self.renderings: dict[str, str] = {}
        self.things: NamedThings[Piece] = NamedThings()
        self.unexpected: Counter[str] = Counter()
        self.names: LearnedNames[Piece] | None = None
        # The people whom the glossary lacks, as the book writes them.
        self.learned: dict[str, str] = {}
        self.addresses: Addresses[tuple[Piece, str]] = Addresses()
        self.named: Titles[tuple[Piece, str]] = Titles(same_title)
        # The names of the reader's --rename, which the book has in place of the model's.
        self.respell: Callable[[str], str] = str
        # The spelling in the translation and the usual Russian name → the number of paragraphs.
        self.known: Counter[tuple[str, str]] = Counter()
        # The original of the batch before, which may name the person whom this one calls «he».
        self.source_before = ""
        self.known_latin: set[str] | None = None
        self.latin: dict[str, list[tuple[str, Piece, str]]] = {}
        # The paragraphs with remarks for the model, by the unit.
        self.wishes: dict[int, _Wishes] = {}
        self.phrases = Phrases()
        self.familiarity: Familiarity[tuple[Piece, str]] | None = None
        # Whether the characters of a paragraph with a slip of gender are women.
        self.women: dict[int, dict[str, bool]] = {}
        # The addresses of the paragraphs that were mended: their earlier rows are out of date.
        self.mended: set[tuple[int, int]] = set()

    def batch(self, group: Group, record: _GroupResult, fixes: list[str | None], glossary: Glossary, notes: dict[str, str] | None) -> None:
        """Look at one finished batch; ``fixes`` holds the reader's own text of every paragraph that has one."""
        # The report is about the text of the book, and the reader has seen to the paragraphs that they fixed.
        self.settled.update(id(piece.unit) for piece, fix in zip(group, fixes) if fix is not None)
        texts = [text if fix is None else fix if piece.first else ""
                 for piece, text, fix in zip(group, record.result, fixes)]
        if record.kept_draft is not None:
            stage, reason = record.kept_draft
            self.decision(group[0], stage, "draft_kept",
                          f"Пакет начинается здесь. Оставлен черновой перевод. {reason}")
        for key, reason in record.left.items():
            self.decision(group[key - 1], "translate", "left_untranslated",
                          f"Абзац остался на китайском. {reason}", "Переведи абзац на русский.", sure=True)
        for stage, reason in record.rejections:
            self.decision(group[0], stage, "rejected_then_accepted",
                          f"Пакет начинается здесь. Первый ответ отклонён: {reason}")
        self.parts += len(group)
        self.checked += len(record.checked)
        self.terms(group, record.source, texts, glossary)
        self.spellings(group, record.source, texts, glossary)
        self.measure(group, record.source, texts)
        self.characters(group, texts, glossary, notes)
        self.latin_words(group, record.source, texts, glossary)
        self.unexpected_names(group, record.source, texts, glossary)
        self.bracketed(group, record.source, texts)
        self.known_names(group, record.source, texts, glossary)
        self.misplaced(group, record.source, texts)
        self.changed_places(group, record.source, texts, glossary)
        for piece, text in zip(group, texts):
            self.phrases.read(piece.unit.visible_text(text))
        for key, stage, reason in record.notes:
            piece = group[key - 1]
            place = _place(piece.unit.visible_text(texts[key - 1]))
            if reason == BROKEN_OFF:
                self.wish(piece, WHOLE)
                self.decision(piece, stage, "unverified", reason, WHOLE, place, sure=True)
            else:
                sure = doubt_kind(reason) in SURE
                if sure or doubt_kind(reason) in self.mended_kinds:
                    self.wish(piece, reason)
                self.decision(piece, stage, doubt_kind(reason), reason, reason, place, sure=sure)
        for key, piece in enumerate(group, 1):
            choice = record.choices.get(key)
            edited_changed = record.edited is not None and record.draft[key - 1] != record.edited[key - 1]
            if choice is not None and (choice == "repaired" or edited_changed):
                reason = {"draft": "Сверка выбрала черновик.", "edited": "Сверка выбрала редактуру.",
                          "repaired": "Сверка внесла исправление."}[choice]
                self.decision(piece, "review", choice, reason)
            elif edited_changed:
                self.decision(piece, "edit", "changed_unreviewed", "Редактура изменила текст.")

    def title(self, unit: Unit, text: str) -> None:
        """Remember how the book words a short line: a chapter is known to the reader by its Russian title."""
        if len(unit.source) <= TITLE_LENGTH:
            self.titles.setdefault(" ".join(unit.visible_text(unit.source).split()), " ".join(unit.visible_text(text).split()))

    def finish(self, glossary: Glossary) -> None:
        """Report what only the whole book can tell."""
        self.unused_terms(glossary)
        self.unusual_lengths()
        self.changed_genders()
        self.left_latin()
        self.uneven_names()
        self.other_things(glossary)
        self.other_titles(glossary)
        self.other_ways()

    def other_ways(self) -> None:
        """Report where two people who say «ты» to each other in the rest of the book are on «вы», or the other way."""
        shown: Counter[tuple[str, str]] = Counter()
        for way in self.familiarity.others() if self.familiarity is not None else ():
            shown[way.speaker, way.listener] += 1
            if shown[way.speaker, way.listener] > PLACES_SHOWN:
                continue
            piece, translation = way.place
            here, usual = ("ты", "вы") if way.familiar else ("вы", "ты")
            self.decision(piece, "translate", "address_varies",
                          f"В реплике к персонажу «{way.listener}» {way.speaker} говорит «{here}», а в остальной книге «{usual}»: {way.usual} из {way.total}.",
                          f"{way.speaker} обращается к собеседнику на «{usual}», как в остальной книге.", _place(translation, way.written))

    def known_names(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Report the places and people that Russian calls in its own way: 北京 as «Бэйцзин»."""
        for piece, original, text in zip(group, source, result):
            translation = self.respell(piece.unit.visible_text(text))
            for found in known_names(original, translation, glossary):
                self.known[found.name, found.usual] += 1
                if self.known[found.name, found.usual] <= PLACES_SHOWN:
                    self.decision(piece, "translate", "name_misspelled", str(found), f"{found.original} — «{found.usual}».",
                                  _place(translation, found.written))

    def changed_places(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Report the characters who do to each other what the original says the other way round."""
        names = {term: ru for term, entry in glossary.items() if len(term) > 1 and CAPITALISED.fullmatch(ru := entry if isinstance(entry, str) else entry["ru"])}
        for piece, original, text in zip(group, source, result):
            translation = piece.unit.visible_text(text)
            if (turned := names_changed_roles(original, translation, names)) is not None:
                reason = f"В оригинале {turned[0]}, а в переводе всё наоборот: действует «{turned[1]}»."
                if "meaning_changed" in self.mended_kinds:
                    self.wish(piece, reason)
                self.decision(piece, "translate", "meaning_changed", reason, reason, _place(translation, turned[1]))

    def misplaced(self, group: Group, source: list[str], result: list[str]) -> None:
        """Report a paragraph that says what the translation of a paragraph just before it in the same answer says already."""
        last: deque[tuple[str, str]] = deque(maxlen=3)
        for piece, original, text in zip(group, source, result):
            translation = piece.unit.visible_text(text)
            repeated = next((found for before in last if (found := said_nearby(original, translation, *before)) is not None), None)
            if repeated is not None:
                self.decision(piece, "translate", "unverified",
                              "Та же фраза уже стоит в переводе соседнего абзаца, а оригиналы разные. Проверьте, не попал ли сюда чужой текст.",
                              "Переведи именно этот абзац: в прошлом переводе в нём стояла фраза из соседнего.", snippet(repeated, 0, 0, 80))
            last.append((original, translation))

    def renamable(self) -> list[tuple[str, str]]:
        """What the whole book can have renamed, the most frequent first. «Шаньси» for 陕西 may be right elsewhere, for 山西."""
        people = [(name, usual) for _, name, usual in self.names.unusual if self.respell(name) == name] if self.names is not None else []
        return people + [pair for pair, _ in self.known.most_common() if not is_known(pair[0])]

    def bracketed(self, group: Group, source: list[str], result: list[str]) -> None:
        for piece, original, text in zip(group, source, result):
            translation = piece.unit.visible_text(text)
            self.named.read(original, translation, (piece, translation))
            self.addresses.read(original, translation, (piece, translation))

    def other_titles(self, glossary: Glossary) -> None:
        """Report where the book gives another name to what it names in brackets, or to a form of address."""
        shown: Counter[str] = Counter()
        for address in self.addresses.others():
            shown[address.original] += 1
            if shown[address.original] <= PLACES_SHOWN:
                piece, translation = address.place
                self.decision(piece, "translate", "title_varies",
                              f"{address.original} в книге обычно «{address.usual}» ({address.times}), а здесь «{address.written}».",
                              f"{address.original} — «{address.usual}», как в остальной книге.", _place(translation, address.written))
        for slip in self.named.others():
            shown[slip.original] += 1
            # The rendering of a term is looked at with the glossary.
            if slip.original in glossary or shown[slip.original] > PLACES_SHOWN:
                continue
            piece, translation = slip.place
            self.decision(piece, "translate", "title_varies",
                          f"{slip.original} в книге обычно «{slip.usual}» ({slip.times}), а здесь «{slip.written}».",
                          f"{slip.original} переводится «{slip.usual}».", _place(translation, slip.written))

    def uneven_names(self) -> None:
        """Report where the book writes a person whom the glossary lacks otherwise than it usually does."""
        for slip in self.names.slips() if self.names is not None else ():
            self.learned[slip.term] = slip.name
            self.wish(slip.place, f"Имя {slip.term} пишется «{slip.name}».")
            self.decision(slip.place, "translate", "name_misspelled",
                          f"Имя {slip.term} в книге обычно пишется «{slip.name}» ({slip.usual}), а здесь «{slip.written}».",
                          f"Имя {slip.term} пишется «{slip.name}».", sure=True)

    def other_things(self, glossary: Glossary) -> None:
        """Report where a place or a school that the glossary lacks has another name than in the rest of the book."""
        shown: Counter[str] = Counter()
        for other in self.things.others({*glossary, *self.learned}):
            shown[other.term] += 1
            if shown[other.term] <= PLACES_SHOWN:
                self.decision(other.place, "translate", "title_varies",
                              f"{other.term} в книге обычно «{other.usual}» ({other.times}), а здесь «{other.written}».",
                              f"Название {other.term} переводится с «{other.usual}».")

    def terms(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Count the batches where the translation uses the rendering that the glossary gives for a term.

        A name may become a pronoun, so one batch without it means nothing; ``unused_terms`` looks at the book.
        Required terms are checked in every answer and need no counting.
        """
        relevant = {term: ru for term, ru in _relevant(glossary, source).items()
                    if len(term) > 1 and HAN.search(term)}
        if not relevant:
            return
        # The longest term wins: 青云门 is not a mention of 青云.
        pattern = re.compile("|".join(map(re.escape, sorted(relevant, key=lambda term: (-len(term), term)))))
        first: dict[str, Piece] = {}
        for piece, text in zip(group, source):
            for term in pattern.findall(text):
                first.setdefault(term, piece)
        translation = _normalize_form("\n".join(piece.unit.visible_text(text) for piece, text in zip(group, result)))
        for term, piece in first.items():
            rendering = relevant[term]
            if isinstance(rendering, dict) or not (form := _normalize_form(rendering)):
                continue
            seen, missing, place = self.term_use.get(term, (0, 0, None))
            used = _renders(form, translation) or _renders_short(form, translation)
            self.term_use[term] = (seen + 1, missing + (not used), place if used else place or piece)

    def spellings(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Report the paragraphs that call a character one letter differently from the glossary."""
        relevant = {term: ru for term, ru in _relevant(glossary, source).items() if isinstance(ru, str) and len(term) > 1}
        if not relevant:
            return
        pattern = re.compile("|".join(map(re.escape, sorted(relevant, key=lambda term: (-len(term), term)))))
        for piece, text, translation in zip(group, source, result):
            if not (terms := dict.fromkeys(pattern.findall(text))):
                continue
            translation = piece.unit.visible_text(translation)
            for term in terms:
                name = relevant[term]
                assert isinstance(name, str)
                others = (other for entry in glossary.values() if (other := entry if isinstance(entry, str) else entry["ru"]) != name)
                if (written := misspelled(name, translation, others)) is not None and written in self.respell(translation):
                    self.wish(piece, f"Имя {term} пишется «{name}».")
                    self.decision(piece, "translate", "name_misspelled",
                                  f"Вместо «{name}» ({term}) в переводе «{written}». Проверьте написание имени.",
                                  f"Имя {term} пишется «{name}».", _place(translation, written), sure=True)

    def unexpected_names(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Report a character whom the translation names although nothing in the original nearby does."""
        if self.strangers is None:
            renderings = {term: ru if isinstance(ru, str) else ru["ru"] for term, ru in glossary.items()}
            self.renderings = renderings
            self.strangers, self.names, self.people = Strangers(renderings), LearnedNames(renderings), People(renderings)
        assert self.names is not None
        here = "\n".join(source)
        nearby, self.source_before = f"{self.source_before}\n{here}", here
        for piece, original, translation in zip(group, source, result):
            translation = piece.unit.visible_text(translation)
            self.names.read(translation, original, piece)
            self.things.read(translation, original, piece)
            if (confused := self.people.confused(original, translation)) is not None and names_changed_roles(original, translation, self.renderings) is None:
                self.decision(piece, "translate", "name_unexpected", confused, confused, _place(translation))
            for name, written in self.strangers.find(translation, nearby):
                self.unexpected[name] += 1
                if self.unexpected[name] <= PLACES_SHOWN:
                    self.decision(piece, "translate", "name_unexpected",
                                  f"В переводе «{written}», а в оригинале рядом этого имени нет. Проверьте, о ком речь.",
                                  f"В оригинале нет имени «{name}»: сверь, о ком речь.", _place(translation, written))

    def latin_words(self, group: Group, source: list[str], result: list[str], glossary: Glossary) -> None:
        """Note the words in Latin letters that neither the original nor the glossary has."""
        if self.known_latin is None:
            self.known_latin = {word.casefold() for entry in glossary.values() for form in
                                ([entry] if isinstance(entry, str) else [entry["ru"], *entry["forms"]]) for word in LATIN_WORD.findall(form)}
        for piece, text, translation in zip(group, source, result):
            if not LATIN.search(translation) or not HAN.search(text):
                continue
            here = {word.casefold() for word in LATIN_WORD.findall(unicodedata.normalize("NFKC", text))}
            for word in dict.fromkeys(LATIN_WORD.findall(piece.unit.visible_text(translation))):
                # «XIV», «GB» and «ID» are signs more than words.
                if (len(word) > 3 or len(word) == 3 and not word.isupper()) and not _ROMAN.fullmatch(word):
                    if (key := word.casefold()) not in here and key not in self.known_latin:
                        self.latin.setdefault(key, []).append((word, piece, _place(piece.unit.visible_text(translation), word)))

    def left_latin(self) -> None:
        """Report the words in Latin letters: a name in pinyin or an English word that the model fell back on."""
        for places in self.latin.values():
            times = f" Таких абзацев {len(places)}." if len(places) > 1 else ""
            for number, (word, piece, place) in enumerate(places):
                self.wish(piece, f"Напиши «{word}» по-русски.")
                if number >= PLACES_SHOWN:
                    continue
                self.decision(piece, "translate", "latin_left",
                              f"В переводе слово латиницей «{word}», а в оригинале его нет.{times}", f"Напиши «{word}» по-русски.", place, sure=True)

    def unused_terms(self, glossary: Glossary) -> None:
        """Report the terms whose rendering is absent from at least half of the batches that call for it."""
        for term, (seen, missing, piece) in self.term_use.items():
            if piece is not None and missing >= RARELY_USED and missing * 2 >= seen:
                self.decision(piece, "translate", "glossary_unused",
                              f"Термин {term} в глоссарии переведён как «{glossary[term]}», но в переводе этой формы "
                              f"нет в {missing} из {seen} пакетов с этим термином. Здесь первый из них.")

    def characters(self, group: Group, result: list[str], glossary: Glossary, notes: dict[str, str] | None = None) -> None:
        """Note whether the text speaks of every character as a man or as a woman."""
        if self.genders is None:
            noted: dict[str, set[bool | None]] = {}
            for term, note in (notes or {}).items():
                if (entry := glossary.get(term)) is not None:
                    noted.setdefault(entry if isinstance(entry, str) else entry["ru"], set()).add(noted_gender(note))
            self.genders = GenderUse((entry if isinstance(entry, str) else entry["ru"] for entry in glossary.values()),
                                     {name: woman for name, (woman, *more) in noted.items() if woman is not None and not more})
            self.familiarity = Familiarity(entry if isinstance(entry, str) else entry["ru"] for entry in glossary.values())
        for piece, text in zip(group, result):
            self.genders.read(piece.unit.visible_text(text), piece)
            if self.familiarity is not None:
                translation = piece.unit.visible_text(text)
                self.familiarity.read(piece.unit.visible_text(piece.text), translation, (piece, translation))

    def changed_genders(self) -> None:
        """Report the places where a character who is a woman in the rest of the book «сказал», or the other way."""
        shown: Counter[str] = Counter()
        for doubt in self.genders.doubts(None) if self.genders is not None else ():
            remark = f"{doubt.name} — {'мужчина' if doubt.feminine else 'женщина'}."
            # Where the book itself wavers, only the reader knows which of the two the character is.
            sure = doubt.noted or doubt.usual >= doubt.total * SETTLED_GENDER
            if sure:
                self.women.setdefault(id(doubt.place.unit), {})[doubt.name] = not doubt.feminine
                self.wish(doubt.place, remark)
            shown[doubt.name] += 1
            if shown[doubt.name] > PLACES_SHOWN:
                continue
            if not doubt.noted and id(doubt.place.unit) not in self.settled:
                self.unsure_genders.setdefault(doubt.name, []).append(not doubt.feminine)
            self.decision(doubt.place, "translate", "gender_changes", str(doubt), remark, doubt.excerpt, sure=sure)

    def measure(self, group: Group, source: list[str], result: list[str]) -> None:
        for piece, text, translation in zip(group, source, result):
            characters, letters = len(HAN.findall(text)), len(CYRILLIC.findall(translation))
            # A paragraph with much Latin text in it, or one left in Chinese, says nothing about the usual length.
            if characters >= MEASURED_BLOCK and letters and len(LATIN.findall(text)) * 4 < characters:
                self.lengths.append((letters / characters, piece, _place(piece.unit.visible_text(translation))))

    def unusual_lengths(self) -> None:
        """Report the paragraphs far shorter or longer than this book's usual: a sentence may be lost or added."""
        if len(self.lengths) < MEASURED_BLOCKS:
            return
        usual = median(length for length, *_ in self.lengths)
        for length, piece, place in self.lengths:
            if length < usual * TOO_SHORT:
                reason = "Перевод заметно короче обычного для этой книги. Проверьте, не пропущены ли фразы."
                remark = "Переведи все фразы абзаца, ничего не пропуская."
            elif length > usual * TOO_LONG:
                reason = "Перевод заметно длиннее обычного для этой книги. Проверьте, нет ли в нём лишнего."
                remark = "Переведи только то, что есть в оригинале, ничего не добавляя."
            else:
                continue
            self.decision(piece, "translate", "length_unusual", reason, remark, place)

    def decision(self, piece: Piece, stage: str, status: str, reason: str, remark: str = "", translated: str = "", *,
                 sure: bool = False) -> None:
        """``remark`` says to the model what to mend in a new translation; ``translated`` quotes the present one.

        ``sure`` marks a slip, as opposed to a place that only the original can settle.
        """
        assert piece.address is not None, "Адреса вычитки задаются при разбиении."
        if remark and id(piece.unit) in self.settled:
            return
        section, block, part = piece.address
        self.findings += 1
        attention = status in self.ATTENTION
        self.doubts[status] += attention
        if remark:
            wishes = self.wishes.setdefault(id(piece.unit), _Wishes(piece))
            wishes.kinds.append(status)
            if status != "gender_changes":
                wishes.remarks.setdefault(remark)
        excerpt = " ".join(piece.unit.visible_text(piece.text).split())[:100]
        self.emit({"section": section, "block": block, "part": part, "original_excerpt": excerpt,
                   "stage": stage, "status": status, "reason": reason, "attention": attention,
                   **({"remark": remark} if remark else {}), **({"sure": True} if sure else {}),
                   **({"mended": True} if (section, block) in self.mended else {}),
                   **({"translation_excerpt": translated} if translated else {})})

    def wish(self, piece: Piece, remark: str) -> None:
        """Keep a sure slip of the paragraph for --mend, also when the report does not show the place."""
        wishes = self.wishes.setdefault(id(piece.unit), _Wishes(piece))
        wishes.remarks.setdefault(remark)
        wishes.sure = True

    def mendable(self) -> list[tuple[Piece, str]]:
        """The paragraphs with a sure slip in the order of the book, each with all its remarks for the model."""
        found = [(wishes.piece, " ".join(wishes.remarks)) for wishes in self.wishes.values()
                 if wishes.sure and id(wishes.piece.unit) not in self.settled]
        return sorted(found, key=lambda item: item[0].address or ())

    def still_wrong(self, piece: Piece, text: str, glossary: Glossary) -> bool:
        """Whether a new text of the paragraph has a sure slip as well."""
        found: list[dict] = []
        check = Proofreading(found.append)
        source = [piece.unit.visible_text(piece.unit.source)]
        check.spellings([piece], source, [text], {**self.learned, **glossary})
        check.latin_words([piece], source, [text], glossary)
        check.left_latin()
        if broken_off(source[0], piece.unit.visible_text(text)):
            return True
        if any(doubt_kind(reason) in self.mended_kinds | SURE for reason in paragraph_doubts(source[0], piece.unit.visible_text(text))):
            # The model says the same again, so it may be the check that is wrong.
            return True
        women = self.women.get(id(piece.unit), {})
        genders = GenderUse[Piece](women, women)
        genders.read(piece.unit.visible_text(text), piece)
        return bool(found) or next(genders.doubts(), None) is not None

    def replaced(self, piece: Piece, text: str, notes: list[str]) -> None:
        """The paragraph has a new text: its rows go, and ``notes`` say what the reader should check in it."""
        assert piece.address is not None
        kinds = self.wishes.pop(id(piece.unit)).kinds
        self.findings -= len(kinds)
        self.doubts.subtract(kind for kind in kinds if kind in self.ATTENTION)
        self.mended.add(piece.address[:2])
        for note in notes:
            self.decision(piece, "edit", doubt_kind(note), note, note, _place(piece.unit.visible_text(text)))

    def outdated(self, row: dict) -> bool:
        """Whether an emitted row speaks of a text that is no longer in the book."""
        return "remark" in row and not row.get("mended") and (row["section"], row["block"]) in self.mended

    def kinds(self) -> dict[str, int]:
        """How many rows of every kind ask for a look, in a fixed order."""
        return {status: self.doubts[status] for status in self.ATTENTION if self.doubts[status]}

    def rejection(self, requests: Requests, group: Group, stage: str) -> None:
        if requests.last_rejection is not None:
            self.decision(group[0], stage, "rejected_then_accepted",
                          f"Пакет начинается здесь. Первый ответ отклонён: {requests.last_rejection}")
