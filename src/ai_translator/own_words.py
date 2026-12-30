"""What a Russian text tells against itself, whether its original is at hand or not: slips, words that do not agree, a name written in two ways."""

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Sequence
from difflib import SequenceMatcher

from .commas import russian_commas
from .grammar import disagreement
from .leftovers import not_the_book
from .markup import HAN
from .marks import other_language, slip_of_marks
from .names import CAPITALISED, SYLLABLES, WORDS, declined, misspelled, one_letter_apart
from .palladius import respelled
from .gender import PLACES_SHOWN
from .pipeline import CYRILLIC, double_word, said_twice
from .site_words import russian_site_line
from .spelling import russian_spelling
from .tidy import russian_words
from .together import for_each

# A name that the text has as often is spelt as the translator wants it, and one that it has as rarely may be a slip.
_KNOWN, _RARE = 5, 2
# No list and no poem has lines as long.
_SENTENCE = 60
# The paragraph of this many letters is no phrase that a book repeats.
_REPEATED = 30
_SMALL, _ENDED = re.compile(r"[«\"(]?[а-яё]+(?:\s+[а-яё,]+){2}"), re.compile(r"[.!?…][»\")]*$")
_FOREIGN = re.compile(r"(?<![\w@./:-])[a-z]{3,}(?![\w@/:]|\.\w)")

# What only a peasant of the book may say; whether it is meant so is for the reader to tell.
_SAID = (
    (r"ложи(?:л|ла|ли|ть|т|м|шь)", "«класть», «клал»"), (r"их(?:ний|няя|нее|них|нему|нюю|ние)|е(?:в|й)онн\w+", "«их», «его», «её»"), (r"(?:по|у)бежу|победю|убедю|чудю|дерзю", "сказать иначе: такой формы у глагола нет"),
    (r"имел\w*(?:\s+\w+)?\s+роль", "«играть роль» или «иметь значение»"), (r"играл\w*(?:\s+\w+)?\s+значение", "«иметь значение» или «играть роль»"),
    (r"скуча(?:л|ла|ли|ю|ет|ть)\s+за\s+(?:тобой|ним|ней|вами|ними|домом|мамой|матерью)", "«скучать по»"), (r"(?:поставил\w*|ставил\w*)\s+(?:свою\s+)?роспись", "«подпись»"),
    (r"(?:одна|один|одно)\s+из\s+самый\s+\w+", "«один из самых»"), (r"в\s+двухтысячно\s+\w+", "«в две тысячи … году»"),
    (r"(?:с?дела)(?:л|ла|ли|ть|ет|ют)\s+(?:решение|внимание)", "«принять решение», «обратить внимание»"),
    (r"сме(?:ял|ят|ёт|ет|ю)\w*\s+с\s+(?:меня|тебя|него|неё|нее|нас|вас|них)", "«смеяться над»"), (r"име(?:л|ла|ло|ли|ет|ют)\s+место\s+быть", "«было» или «имело место»"),
    (r"(?:по)?чувствов\w+\s+чувство\s+\w+", "«почувствовал страх» или «испытал чувство страха»"), (r"свободн(?:ая|ую|ой|ые|ых)\s+ваканси\w+", "«вакансия»"),
    (r"(?:верну|возвра)\w+\s+обратно\s+назад", "«вернуться обратно»"), (r"снова\s+ещ[её]\s+раз", "«снова» или «ещё раз»"), (r"главн(?:ая|ой|ую)\s+суть", "«суть»"), (r"впервые\s+познакоми\w+", "«познакомились»"),
    (r"благодаря\s+(?:дождя|снега|ветра|совета|случая|меча|плана|силы|помощь|поддержку|тумана|артефакта|талисмана|амулета|таланта|опыта|лекарства|упорства)", "«благодаря дождю», «благодаря помощи»"),
    (r"(?:при|вы|у|верну|возвра)\w*(?:ш[её]л|шла|шли|хал|хала|хали|лся|лась|лись|бежал|бежала|бежали)\s+со?\s+(?:комнаты|леса|города|дворца|пещеры|школы|больницы|тюрьмы|машины|кареты|таверны|зала|деревни|Пекина|Шанхая|столицы|кабинета|спальни|кухни|магазина)",
     "«из комнаты», «из школы»"),
    (r"пара\s+(?:дн[её]м|часом|раза)", "«пара дней», «пара часов», «пара раз»"), (r"(?<!до\s)(?<!к\s)(?<!с\s)(?<!после\s)(?<!около\s)(?:тр[её]х|четыр[её]х)\s+дня|(?:тр[её]х|четыр[её]х)\s+(?:женщины|мужчины|девушки|года|часа|брата|сестры|меча|воина)", "поставить второе слово во множественное число"),
    (r"(?:тяжел[её]е|легче|больше|меньше|выше|ниже|старше|младше)\s+(?:двенадцать|\w+надцать|двадцать|тридцать|сорок|пять|шесть|семь|восемь|девять|десять)", "поставить число в родительный падеж"),
    (r"займи(?:те)?\s+мне(?!\s+(?:место|очередь|пост|\w+\s+место))", "«одолжи мне»"), (r"друг\s+друг", "«друг друга»"),
)
_WORDING = re.compile(rf"(?<![\w-])(?:{'|'.join(pattern for pattern, _ in _SAID)})(?![\w-])", re.IGNORECASE)


def _forms(texts: Iterable[str]) -> dict[str, int]:
    """Every Chinese name of two or three words in the nominative, and how often the book has it in any case."""
    seen: Counter[str] = Counter()
    for text in texts:
        for match in CAPITALISED.finditer(text):
            run = match[0].replace("ё", "е")
            words = WORDS.split(run)
            if 2 <= len(words) <= 3 and all(map(SYLLABLES.fullmatch, words)):
                seen[run] += 1
    # The nominative is the form that the others are declined from.
    forms: dict[str, int] = {}
    for run in sorted(seen, key=lambda run: (len(run), -seen[run])):
        words = WORDS.split(run)
        base = next((name for name in forms if len(parts := WORDS.split(name)) == len(words) and all(map(declined, words, parts))), None)
        if base is None:
            forms[run] = seen[run]
        else:
            forms[base] += seen[run]
    return forms


def used_names(texts: Iterable[str]) -> tuple[list[str], list[str]]:
    """The names that the book uses all the time, and all those that it has more than once or twice."""
    forms = _forms(texts)
    return [name for name, times in forms.items() if times >= _KNOWN], [name for name, times in forms.items() if times > _RARE]


def spellings(texts: Sequence[str], renames: dict[str, str]) -> Iterator[tuple[int, str, str]]:
    """The slips; ``renames`` gets those that stand in the nominative, so that the name can be replaced in the whole book."""
    known, others = used_names(texts)
    if not known:
        return
    settled = [WORDS.split(name) for name in others]
    judged: dict[str, tuple[str, str] | None] = {}
    for place, text in enumerate(texts):
        for match in CAPITALISED.finditer(text):
            run = match[0]
            if run not in judged:
                words = WORDS.split(run.replace("ё", "е"))
                judged[run] = None
                if len(words) > 1 and not any(len(words) == len(name) and all(map(declined, words, name)) for name in settled):
                    judged[run] = next(((name, found) for name in known if (found := misspelled(name, run, others)) is not None), None)
            if (slip := judged[run]) is not None:
                if all(one == other or one[-1] == other[-1] and len(one) == len(other) for one, other in zip(WORDS.split(slip[1]), WORDS.split(slip[0]))):
                    renames[slip[1]] = slip[0]
                yield place, "name_misspelled", f"В книге обычно «{slip[0]}», а здесь «{slip[1]}»."


def english_names(texts: Sequence[str], renames: dict[str, str]) -> Iterator[tuple[int, str, str]]:
    """The names that came from an English translation: «Чен Лонг» is «Чэнь Лун» in Russian books."""
    times: Counter[str] = Counter()
    places: dict[str, int] = {}
    for place, text in enumerate(texts):
        for match in CAPITALISED.finditer(text):
            run = match[0].replace("ё", "е").split()
            for name in map(" ".join, zip(run, run[1:])):
                times[name] += 1
                places.setdefault(name, place)
    for name, place in places.items():
        if times[name] > _RARE and (usual := respelled(name)) is not None:
            renames[name] = usual
            yield place, "name_misspelled", f"Имя «{name}» записано с английского, в русских книгах пишут «{usual}». Таких мест {times[name]}."


def two_spellings(books: Sequence[Iterable[str]]) -> dict[str, str]:
    """The names that one of the books writes otherwise than another: the rarer spelling → the usual one."""
    found = [_forms(book) for book in books]
    whole: Counter[str] = Counter()
    for forms in found:
        whole.update(forms)
    known = [name for name, times in whole.items() if times >= _KNOWN]
    pairs: dict[str, str] = {}
    for place, one in enumerate(known):
        for other in known[place + 1:]:
            # Two people of one book may well have names one letter apart.
            if any(one in forms and other in forms for forms in found):
                continue
            first, second = WORDS.split(one), WORDS.split(other)
            changed = [pair for pair in zip(first, second) if pair[0] != pair[1]]
            if len(first) == len(second) and len(changed) == 1 and one_letter_apart(*changed[0]) and changed[0][0][0] == changed[0][1][0]:
                rare, usual = sorted((one, other), key=lambda name: whole[name])
                pairs[rare] = usual
    return pairs


TORN = "Абзац обрывается посреди фразы."


def ends(texts: Sequence[str]) -> Iterator[tuple[int, str, str]]:
    for place, text in enumerate(texts):
        ending = text.rstrip("»“”\"’)） ")[-1:]
        if len(text) < _SENTENCE or not (ending.isalpha() and ending.islower() or ending == ","):
            continue
        after = texts[place + 1].lstrip("«„“\"(") if place + 1 < len(texts) else ""
        if after[:1].islower():
            yield place, "unverified", "Абзац разорван: фраза продолжается в следующем."
        else:
            yield place, "unverified", TORN


def quotes(texts: Sequence[str]) -> Iterator[tuple[int, str, str]]:
    # A speech of several paragraphs opens in one of them and closes in another.
    open_ones = [text.count("«") - text.count("»") for text in texts]
    for place, balance in enumerate(open_ones):
        near = open_ones[max(0, place - 5):place] if balance < 0 else open_ones[place + 1:place + 6]
        if balance and not any(other * balance < 0 for other in near):
            yield place, "unverified", "Кавычка открыта и не закрыта или наоборот."


def _changed(text: str, mended: str) -> str:
    """The first words that the two texts write otherwise: «незнаю» → «не знаю»."""
    first, second = text.split(), mended.split()
    ways = SequenceMatcher(None, first, second, autojunk=False).get_opcodes()
    one, other = next((" ".join(first[start:end]), " ".join(second[begin:stop])) for way, start, end, begin, stop in ways if way != "equal")
    marks = " .,;:!?…«»„“\"()—"
    return f"«{one.strip(marks)}» вместо «{other.strip(marks)}»"


def slips(text: str, beside: str = "") -> list[tuple[str, str]]:
    """The kinds and the words of what one paragraph tells against itself.

    With ``beside`` the original is at hand, and the comparison with it has told the rest already.
    """
    if russian_site_line(text):
        return [("site_lines", "Строка сайта или переводчика, не часть книги.")]
    found = []
    # «Не смотря на него» may be about the eyes, and only the original tells.
    if (mended := russian_spelling(text, "看")) != text:
        found.append(("spelling", f"Опечатка: {_changed(text, mended)}."))
    if (mended := russian_words(text)) != text:
        found.append(("spelling", f"Латинские буквы в русском слове: «{_changed(text, mended).partition('» вместо «')[2]}."))
    if (mended := russian_commas(text)) != text:
        place = next(number for number, (one, other) in enumerate(zip(text, mended)) if one != other)
        found.append(("spelling", f"Нет запятой: «{mended[:place].split()[-1]}, {mended[place + 1:].split()[0]}»."))
    if (mark := slip_of_marks(text)) is not None:
        found.append(("spelling", mark))
    if (word := _WORDING.search(text)) is not None:
        found.append(("grammar", f"Так не говорят: «{word[0]}». Лучше {next(right for pattern, right in _SAID if re.fullmatch(pattern, word[0], re.IGNORECASE))}."))
    if beside:
        return found
    if (foreign := other_language(text)) is not None:
        found.append(("unverified", f"Абзац не на русском: «{foreign}»."))
    if (slip := disagreement(text)) is not None:
        found.append(("grammar", f"Слова не согласуются: «{slip}»."))
    if (double := double_word(text)) is not None:
        found.append(("unverified", f"Слово написано дважды: «{double}»."))
    if (repeated := said_twice(text, "")) is not None:
        found.append(("unverified", f"Дважды подряд одна и та же фраза: «{repeated[:60]}»."))
    if (aside := not_the_book("", text)) is not None:
        found.append(("site_lines", f"«{aside}»: похоже, это слова о самом переводе, а не текст книги."))
    if left := "".join(HAN.findall(text)):
        found.append(("left_untranslated", f"В переводе остались иероглифы: {left[:20]}."))
    return found


def words(texts: Sequence[str], beside: str = "") -> Iterator[tuple[int, str, str]]:
    foreign: defaultdict[str, list[int]] = defaultdict(list)
    told = for_each(slips, [(text, beside) for text in texts])
    for place, (text, found) in enumerate(zip(texts, told)):
        yield from ((place, kind, reason) for kind, reason in found)
        if any(kind == "site_lines" for kind, _ in found):
            continue
        if len(CYRILLIC.findall(text)) >= _REPEATED and text in texts[max(0, place - 3):place]:
            yield place, "unverified", "Абзац повторяет соседний."
        # A line of a poem or of a letter may begin so, and the line before it does not end then.
        if place and _SMALL.match(text) and _ENDED.search(texts[place - 1]):
            yield place, "spelling", f"Абзац начинается со строчной буквы: «{' '.join(text.split()[:3])}»."
        if CYRILLIC.search(text):
            for word in dict.fromkeys(_FOREIGN.findall(text)):
                foreign[word].append(place)
    for word, places in foreign.items():
        times = f" Таких абзацев {len(places)}." if len(places) > PLACES_SHOWN else ""
        for place in places[:PLACES_SHOWN]:
            yield place, "latin_left", f"Слово латиницей: «{word}».{times}"


# What a translation beside its original is not asked elsewhere.
_BESIDE = "beside"
_OF_ITSELF = ("spelling", "grammar", "name_misspelled")


def slips_beside(texts: Sequence[str]) -> list[tuple[int, str, str]]:
    """The slips of the paragraphs of a translation that has its original beside it."""
    renames: dict[str, str] = {}
    return list(dict.fromkeys(row for row in (*words(texts, _BESIDE), *spellings(texts, renames), *english_names(texts, renames)) if row[1] in _OF_ITSELF))
