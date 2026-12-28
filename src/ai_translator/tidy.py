"""Small repairs of an accepted translation: marks and formatting that the model brought and the book does not have."""

import html
import re
import unicodedata

from .formats import ANCHOR
from .markup import HAN

_PLAIN = {"，": ",", "、": ",", "。": ".", "！": "!", "？": "?", "：": ":", "；": ";", "（": "(", "）": ")", "％": "%", "\u3000": " "}
# Глава １, А＆Б, ［1］: letters, digits and signs as wide as a Chinese character.
_PLAIN = {**{chr(code): chr(code - 0xFEE0) for code in range(0xFF01, 0xFF5F)}, **_PLAIN, "・": "·", "⋯": "…"}
_OPENING, _CLOSING = "《「『〈", "》」』〉"
_CHINESE = re.compile(rf"[…⋯]{{2,}}|—{{2,}}|[{''.join(_PLAIN)}{_OPENING}{_CLOSING}]")
_CYRILLIC = re.compile("[А-Яа-яЁё]")
_MARKS = rf"(?:{ANCHOR.pattern})*"
_BEFORE = re.compile(rf"([^⟦⟧]){_MARKS}$")
_AFTER = re.compile(rf"{_MARKS}([^⟦⟧])")


_ENTITY = re.compile(r"&(?:[a-zA-Z]{2,8}|#[0-9]{1,6}|#x[0-9a-fA-F]{1,5});")
_LINE_TAG = re.compile(r"<br ?/?>", re.IGNORECASE)
_TAG = re.compile(r"</?(?:p|b|i|u|em|strong|span|div|h[1-6])>", re.IGNORECASE)
_STRONG = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1", re.DOTALL)
_EMPHASIS = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])")
# <<Привет!>> from a keyboard without «».
_ANGLES = re.compile(r"<<(?=\S)([^<>\n]{1,1000}?)(?<=\S)>>")
_HEADING = re.compile(r"#{1,6} +(?=\S)")


# Latin letters printed exactly like Russian ones. A model may put one inside a Russian word: the C in «Cтарик».
_LOOKALIKES = str.maketrans("ABCEHKMOPTXYaceopxy", "АВСЕНКМОРТХУасеорху")
_MIXED_WORD = re.compile(r"(?=[А-Яа-яЁё]*[A-Za-z])(?=[A-Za-z]*[А-Яа-яЁё])[A-Za-zА-Яа-яЁё]+")
_SEPARATE_LETTER = re.compile(r"(?<![\w-])[ABCKOYacoy](?= [а-яё])")
_LATIN = re.compile("[A-Za-z]")
# «й» and «ё» written as a letter and a mark above it.
_APART = re.compile("[Ии]\u0306|[Ее]\u0308")


def russian_words(text: str) -> str:
    """The words that mix Russian letters with Latin ones of the same look, written in Russian letters alone.

    The reader sees no difference, but a search, a hyphenation or a comparison with the glossary does.
    A word with any other Latin letter, such as «VIPы», stays.
    """
    if _LATIN.search(text) is None:
        return text

    def russian(match: re.Match[str]) -> str:
        word = match[0].translate(_LOOKALIKES)
        return match[0] if _LATIN.search(word) else word

    return _MIXED_WORD.sub(russian, text)


def russian_letters(text: str, source: str) -> str:
    """russian_words, and the one-letter words too, «c другом», if the original has no Latin letters of its own.

    «й» and «ё» in two characters are joined, since a search for the usual letters misses them as well.
    """
    text = _APART.sub(lambda match: unicodedata.normalize("NFC", match[0]), text)
    if _LATIN.search(text) is None or not _CYRILLIC.search(text):
        return text
    text = russian_words(text)
    if _LATIN.search(unicodedata.normalize("NFKC", source)):
        return text
    return _SEPARATE_LETTER.sub(
        lambda match: match[0].translate(_LOOKALIKES) if not _LATIN.search(text[:match.start()].rstrip()[-1:]) else match[0],
        text)


def without_formatting(text: str, source: str) -> str:
    """Drop Markdown, HTML tags and entities, and an escaped line break, unless the original uses the same signs.

    The book has its own formatting, so these would be printed as they are: «**Он ушёл.**».
    """
    if "\\n" in text and "\\" not in source:
        text = text.replace("\\n", "\n")
    if "<<" in text and "<" not in source:
        text = _ANGLES.sub(r"«\1»", text)
    if "<" in text and "<" not in source:
        text = _TAG.sub("", _LINE_TAG.sub("\n", text))
    if "&" in text and "&" not in source:
        text = _ENTITY.sub(lambda match: html.unescape(match[0]), text)
    if "*" not in source and "__" not in source:
        text = _EMPHASIS.sub(r"\1", _STRONG.sub(r"\2", text))
    if text.startswith("#") and not source.lstrip().startswith(("#", "＃")):
        text = _HEADING.sub("", text, count=1) if _HEADING.match(text) else text
    return text


# ‘Да’ in single quotes; an apostrophe has a letter on both sides.
_SINGLE = re.compile("(?<![\\w’])‘([^‘’\n]{1,1000})’(?!\\w)")
_QUOTES = re.compile('[«»„“”"]')
_CLOSING_MARKS = {"«": "»", "„": "“”", "“": "”", '"': '"'}


def russian_quotes(text: str) -> str:
    """“Да” and "да" become «да», and „да“ inside another quotation, so every batch of a book quotes alike.

    A block whose quotation marks do not pair up stays as it is, as does a quotation with no Russian letters.
    """
    for _ in range(text.count("‘") and 3):
        # The inner ones first.
        text = _SINGLE.sub(lambda match: f"“{match[1]}”" if _CYRILLIC.search(match[1]) else match[0], text)
    marks = list(_QUOTES.finditer(text))
    if not any(match[0] in '“”"' for match in marks) and not re.search("«[^»]*«", text):
        return text
    # Places of the open quotations, and the finished pairs with the number of quotations around each.
    waiting: list[int] = []
    pairs: list[tuple[int, int, int]] = []
    for match in marks:
        mark, place = match[0], match.start()
        opens = mark in "«„" or mark == "“" and not (waiting and text[waiting[-1]] == "„")
        if mark == '"':
            found = _BEFORE.search(text, max(0, place - 200), place)
            opens = found is None or found[1].isspace() or found[1] in "(«„“\"—–-["
            if waiting and found is not None and found[1] == '"' and re.match(r"[\s.,!?…:;)»]|\Z", text[place + 1:place + 2]):
                # The second of the two that end «Он сказал: "Это "Дракон""».
                opens = False
        if opens:
            waiting.append(place)
        elif waiting and mark in _CLOSING_MARKS[text[waiting[-1]]]:
            start = waiting.pop()
            pairs.append((start, place, len(waiting)))
        else:
            return text
    if waiting:
        return text
    # „Да“ alone is a quotation of the first order as well.
    outer = '“"' if "«" in text else '“"„'
    converted = [(start, stop) for start, stop, _ in pairs if text[start] in outer and _CYRILLIC.search(text, start, stop)]
    changed: dict[int, str] = {}
    for start, stop, depth in pairs:
        inside = any(first < start and stop < last for first, last in converted)
        # «Он сказал: «Иди»» is «Он сказал: „Иди“» in a printed book.
        if (start, stop) in converted or text[start] == "«" and (inside or depth == 1 and text[stop] == "»"):
            changed[start], changed[stop] = ("„", "“") if depth else ("«", "»")
    return "".join(changed.get(place, character) for place, character in enumerate(text)) if changed else text


_HYPHEN = re.compile(rf"((?:\A|\n)(?:{ANCHOR.pattern}|[ \u00a0])*|[ \u00a0])(?:--?|–)(?=[ \u00a0])")


def russian_dashes(text: str, source: str) -> str:
    """«- Да, - сказал он» with the dashes of Russian dialogue: «— Да, — сказал он». A range, 5 - 7, stays."""
    if not _CYRILLIC.search(text) or any(mark in source for mark in "-–"):
        return text

    def dash(match: re.Match[str]) -> str:
        before, after = text[:match.end(1)].rstrip()[-1:], text[match.end():].lstrip()[:1]
        return match[0] if before.isdecimal() and after.isdecimal() else match[1] + "—"

    return _HYPHEN.sub(dash, text)


# «в в доме»: no phrase of Russian has these words twice; a stammer is written with a dash or an ellipsis, and a capital
# may be an initial: «с С. Ли».
_TWICE = re.compile(r"(?<![\w-])(в|во|на|с|со|к|ко|из|от|по|за|до|для|при|под|над|и)((?: \1)+)(?![\w-])", re.IGNORECASE)
# «Ко мне», «со мной», «во вторник»: before these words the preposition always has its vowel.
_FLEETING = re.compile(r"(?<![\w-])(к|с|в|о|над|под|перед)(?= (?:(мне|мной|мною)|(всем|всеми|всём|всему|всей|всех|вторник|время|времени|времена|втором|вторую|двор(?:е|а)?|"
                       r"сне|рту|льду|льдом|многом|многих|стороны|стола|ста|льва|лба))(?![\w-]))", re.IGNORECASE)
_SPACED_DOTS = re.compile(r"(?<=[\w»!?])[ \u00a0]?\.(?:[ \u00a0]\.){2,}(?!\w)")
# «Хорошо.» Она ушла: the stop of a quotation stands after it.
_STOP_INSIDE = re.compile(r"(?:(?<=[а-яё]{3})|(?<=[« ][Дд]а)|(?<=[« ][Нн]у))\.»(?=\Z|\n|[ \u00a0]+[А-ЯЁ«])")
_STOP_INSIDE_AUTHOR = re.compile(r"(?<=[а-яё]{2})\.»[ \u00a0]?,?[ \u00a0]?[—–-](?=[ \u00a0][а-яё])")
# «А--» breaks off, «он--она» has lost the spaces of its dash.
_TWO_HYPHENS_END = re.compile(r"(?<=[А-Яа-яЁё])--+(?=\s|\Z|[»!?])")
_TWO_HYPHENS = re.compile(r"(?<=[а-яё])--+(?=[а-яё])")
_AFTER_BRACKET = re.compile(r"(?<!\w)(\([А-Яа-яЁё][^()\n]{3,200}\))(?=[а-яё]{2})")
_DOTS = re.compile(r"(?:(?<![.!?])\.{3,}|…)[.…]*")
# «Он ушёл..» is neither a stop nor an ellipsis; «и т. д..» is left to the reader.
_TWO_DOTS = re.compile(r"(?:(?<=[а-яё]{3})|(?<=\b(?:[Дд]а|[Нн]у|[Нн]о|[Нн]е|[Оо]н|[Тт]ы|[Мм]ы|[Вв]ы|[Ии]х|[Её]ё)))\.\.(?![.a-zа-яё0-9])")
# «Да…Нет.» and «Он ушёл … Она ждала».
_DOTS_BEFORE_CAPITAL = re.compile("(?<=[а-яё])…(?=[А-ЯЁ](?:[а-яё]| ))")
_SPACE_BEFORE_DOTS = re.compile(r"(?<=[а-яё])[ \u00a0]+…(?=\s|\Z|[»“)])")
# Two marks where one of them is a slip: «Он,, ушёл», «Он ушёл,.», «Кто?!.» and «Он сказал: «Иди.».».
_TWO_MARKS = re.compile(r",(?:[ \u00a0]?,)+|,[ \u00a0]?(?=\.(?![.\w]))|(?<=[!?])\.(?![.\w])|(?<=[А-Яа-яё]{3})\.(?=»\.(?!\.))")
_INVISIBLE = "\u200b\u00ad\u2060\ufeff"
_SPACES = "[ \u00a0]"
# «Идём !» and «Он ушёл , а», but not a smile, « :)», an extension, « .txt», or « …и вот».
_SPACE_BEFORE = re.compile(rf"(?<=[\w»“)!?…]){_SPACES}+(?=,(?!\d)|[!?](?![^\WА-ЯЁ])|;(?![\w)(])|[.:](?![.\w)(]| ?[0-9]))")
_SPACE_INSIDE = re.compile(rf"(?<=[«„]){_SPACES}+|{_SPACES}+(?=[»“])|(?<=\(){_SPACES}+(?=[А-Яа-яЁё])|(?<=[А-Яа-яЁё.!?…]){_SPACES}+(?=\))")
# «Он ушёл,а она», «Что?Нет» and «Он ушёл.Она».
_SPACE_AFTER = re.compile("(?<=[а-яё»)])[,;:](?=[А-Яа-яЁё«„])|(?<=[а-яё»)])[!?](?=[А-Яа-яЁё«„])|(?<=[а-яё]{2})\\.(?=[А-ЯЁ][а-яё ])")
_OPENING_DASH = re.compile(rf"((?:\A|\n)(?:{ANCHOR.pattern}|{_SPACES})*)(?:[–—](?=[^\W\d_]|[«„…])|-(?=[А-ЯЁ«]))")
_AUTHOR_DASH = re.compile(rf"(?<=[,.!?…»:]){_SPACES}?(?:[–—]|(?<=,)-(?=[ а-яё]))(?:{_SPACES}?(?=[А-Яа-яЁё«„]))")
_CLOSE_DASH = re.compile("(?<=[а-яё])—(?=[а-яё])")
# «Он —лучший» and «Он— лучший».
_HALF_CLOSE_DASH = re.compile(rf"(?<=[а-яё»)]){_SPACES}[—–](?=[А-Яа-яЁё«])|(?<=[а-яё»)])—{_SPACES}(?=[А-Яа-яЁё«])")


_SAID = (r"(?:(?:сказал|ответил|спросил|спрашивал|переспросил|проговорил|крикнул|воскликнул|вскрикнул|закричал|прошептал|шепнул|пробормотал|"
         r"буркнул|заметил|добавил|повторил|продолжил|велел|приказал|возразил|вздохнул|подтвердил|объяснил|пояснил|кивнул)[аи]?|"
         r"произн(?:[её]с|есл[аи])|(?:усмехнул|рассмеял|отозвал|откликнул|поинтересовал|удивил|согласил|улыбнул)(?:ся|ась|ись))(?!\w)")
# «Идём. — сказал он» and «Идём, — Сказал он»: the words of the author go on with the sentence.
_STOP_BEFORE_AUTHOR = re.compile(rf"((?<!\w)[А-Яа-яЁё]*[а-яё]|»)\. — (?={_SAID})")
# «Пошли!- сказал он».
_HYPHEN_AUTHOR = re.compile(rf"(?<=[а-яё»])([.!?…,])-[ \u00a0]?(?={_SAID})")
_ABBREVIATIONS = frozenset("а б в г д е к м н п р с т ч др пр гг вв см им ул тыс млн млрд руб коп стр гл проф акад".split())
_CAPITAL_AUTHOR = re.compile(rf"(?<=, — )(?=[А-Я][а-яё])((?i:{_SAID}))")


# The other words take the vowel after some of the prepositions only: «ко всем», but «к двору», and «о всех» is as good as «обо всех».
_AFTER_FLEETING = {"к": "всем всему всей", "с": "всем всеми всей всех стороны стола ста льдом лба", "в": "всем всём всей всех вторник время времени времена втором вторую "
                   "двор дворе сне рту льду многом многих"}


def _with_vowel(match: re.Match[str]) -> str:
    word, mine, other = match[1].lower(), match[2], match[3]
    if mine is None and other.lower() not in _AFTER_FLEETING.get(word, "").split():
        return match[0]
    vowel = {"о": "бо"}.get(word, "о")
    return match[0] + (vowel.upper() if match[0].isupper() and len(match[0]) > 1 else vowel)


# «ушёл(домой)», but not «герой(и)» with an ending.
_BRACKET = re.compile(r"(?<=[а-яё])\((?=[А-Яа-яё][^()\n]{3,200}\))")


# «Он вошёл…и сел», but «по…помогите» and «не…не надо» of a stammer.
_DOTS_INSIDE = re.compile(r"(?<![\w-])([а-яё]{2,})…(?=([а-яё]+))", re.IGNORECASE)


def _apart(match: re.Match[str]) -> str:
    before, after = match[1].lower(), match[2].lower()
    return match[0] if after.startswith(before[:2]) or before.startswith(after[:2]) and len(after) > 1 else f"{match[0]} "


def russian_spacing(text: str, source: str) -> str:
    """«— Идём , —сказал он !?» with the spaces and marks of a printed book: «— Идём, — сказал он?!»."""
    if not _CYRILLIC.search(text):
        return text
    for character in _INVISIBLE:
        if character in text and character not in source:
            text = text.replace(character, "")
    text = _SPACED_DOTS.sub("…", text)
    # First, so that «Он... !» loses the space as «Он… !» does.
    text = _SPACE_BEFORE_DOTS.sub("…", _TWO_DOTS.sub("…", _DOTS.sub("…", text)))
    text = _SPACE_INSIDE.sub("", _SPACE_BEFORE.sub("", text))
    text = _TWO_MARKS.sub(lambda match: "," if match[0][-1] == "," and len(match[0]) > 1 else "", text)
    text = _DOTS_BEFORE_CAPITAL.sub("… ", _SPACE_AFTER.sub(lambda match: match[0] + " ", text))
    text = _DOTS_INSIDE.sub(_apart, _AFTER_BRACKET.sub(r"\1 ", _BRACKET.sub(" (", text)))
    text = _FLEETING.sub(_with_vowel, text)
    text = _TWICE.sub(lambda match: match[1] if match[2].islower() else match[0], text)
    if "“" in source or "「" in source or "『" in source:
        text = _STOP_INSIDE.sub("».", _STOP_INSIDE_AUTHOR.sub("», —", text))
    if not any(mark in source for mark in "-–"):
        text = _HYPHEN_AUTHOR.sub(lambda match: f"{',' if match[1] == '.' else match[1]} — ", _TWO_HYPHENS.sub(" — ", _TWO_HYPHENS_END.sub("—", text)))
        text = _OPENING_DASH.sub(r"\1— ", text)
        text = _HALF_CLOSE_DASH.sub(" — ", _CLOSE_DASH.sub(" — ", _AUTHOR_DASH.sub(" — ", text)))
        text = _STOP_BEFORE_AUTHOR.sub(lambda match: match[0] if match[1] in _ABBREVIATIONS else f"{match[1]}, — ", text)
        text = _CAPITAL_AUTHOR.sub(lambda match: match[1][0].lower() + match[1][1:], text)
    if "  " in text and not re.search(r"\S(?:  |\t|\u3000)", source):
        text = re.sub(r"(?<=\S) {2,}(?=\S)", " ", text)
    return re.sub(r"(?<![!?])!\?(?![!?])", "?!", _DOTS.sub("…", text))


_PARTICLE = re.compile(r"(?<![\w-])((?:к|ч)(?:то|его|ого|ему|ому|ем|ём|ом)|как(?:ой|ая|ое|ие|ого|ую|им|их|ими|ом)?|где|куда|когда|откуда|почему|зачем|чей|чья|ч[ьъ][её]|чьи|сколько)"
                       r"(?: - ?| -)(то|нибудь|либо)(?![\w-])", re.IGNORECASE)
_PREPOSITION = re.compile(r"(?<![\w-])(из)(?: - ?| -)(за|под)(?![\w-])", re.IGNORECASE)
_LOST_DASH = re.compile(r"(?<=[а-яё»)]) -(?=[а-яё]{3,})")
_LOST_HYPHEN = re.compile(r"(?<=[а-яё]) -(?=(?:то|таки|ка|де|нибудь|либо)(?![\w-]))")
_LAUGH = re.compile(r"(?<![\w-])([А-Яа-яЁё]{1,3})((?:(?: - ?| -)[а-яё]{1,3}){1,9})(?![\w-])")
_SHOUT = re.compile(r"([!?])\1{3,}")
_YEARS = re.compile(r"(?<![\w.-])(1[0-9]{3}|20[0-9]{2})-(1[0-9]{3}|20[0-9]{2})(?![\w-])")
# «10-15 лет», but «5-6 дней», which stands for «пять-шесть», and «5-ти летний».
_RANGE = re.compile(r"(?<![\w.,–-])([0-9]{1,4})-([0-9]{1,4})(?=[ \u00a0](?:лет|год|месяц|недел|дн[еяё]|час|минут|секунд|раза?(?!\w)|человек|метр|шаг|верст|вёрст|"
                    r"юан|рубл|процент|градус|страниц|тысяч|(?:км|кг|см|м|л|г)(?!\w)))")
_ENDING = re.compile(r"(?<![\w-])([0-9]+)-(?:ти|и|х|ми)[ -](?=(?:летн(?![а-яё]+ (?:месяц|дн|ноч|вечер|утр|каникул))|годов|метров|этажн|дневн|часов|минутн|"
                     r"килограммов|километров|тысячн|процентн|звёздн|ступенчат)(?:[ыи]й|ая|яя|[ое]е|[ыи]е|[ое]го|[ое]му|[ое]й|ую|юю|[ое]м|[ыи]м|[ыи]х|[ыи]ми)(?!\w))")
# «20-ый век» is «20-й век», and «ему за 30-ть» has an ending that nothing needs.
_ORDINAL = re.compile(r"(?<![\w-])([0-9]+)-(?:(ый|ой|ий)|(ого|его)|(ому|ему)|(ая|яя)|(ое|ее|ые|ие)|(ых|их)|(ым|им)|(ую|юю)|(ть))(?![\w-])")
_ORDINAL_ENDINGS = ("-й", "-го", "-му", "-я", "-е", "-х", "-м", "-ю", "")
# «1999г.» and «5кг».
_UNIT = re.compile(r"(?<=[0-9])(?=(?:(?:гг?|р|руб|коп|тыс|млн|млрд|мин|сек|шт|стр)\.|(?:км|кг|см|мм)(?!\w)))")
_MINUS = re.compile(r"(?<=[А-Яа-яЁё] )-(?=[0-9]{1,3}(?:[.,][0-9]+)?(?: ?°| градус))")
_POINT = re.compile(r"(?<![\w.,])([0-9]{1,6})\.([0-9]{1,3})(?=[ \u00a0](?:метр|километр|сантиметр|миллиметр|грамм|килограмм|тонн|литр|градус|процент|"
                    r"тысяч|миллион|миллиард|раза(?!\w)|балл|кв\.|км(?!\w)|кг(?!\w)|см(?!\w)|м(?!\w))| ?%)")
# Only a round sum: other long numbers are often a telephone or an account.
_THOUSANDS = re.compile(r"(?<![\w.,№#-])([1-9][0-9]{1,3}0{3,9})(?=[ \u00a0][а-яё])")


def russian_hyphens(text: str) -> str:
    """«кто -то», «из - за» and «ха - ха» written together. Goes before the dashes, which would part them for good."""
    if " -" not in text:
        return text

    def laugh(match: re.Match[str]) -> str:
        parts = [match[1], *re.findall("[а-яё]+", match[2])]
        return "-".join(parts) if len({part.lower() for part in parts}) == 1 else match[0]

    text = _PREPOSITION.sub(r"\1-\2", _PARTICLE.sub(r"\1-\2", text))
    # «Он -старший брат» has lost a space of its dash.
    text = _LOST_HYPHEN.sub("-", text)
    return _LOST_DASH.sub(" — ", _LAUGH.sub(laugh, text))


def printed_numbers(text: str) -> str:
    """Numbers and signs as Russian books print them: 1 000 000, 3,5 метра, −5 градусов, 1937–1945, «Стой!!!»."""
    if not _CYRILLIC.search(text):
        return text
    text = _SHOUT.sub(lambda match: match[1] * 3, text)
    if not re.search("[0-9]", text):
        return text
    text = _RANGE.sub(lambda match: f"{match[1]}–{match[2]}" if int(match[1]) + 1 < int(match[2]) else match[0], _ENDING.sub(r"\1-", text))
    text = _UNIT.sub("\u00a0", _ORDINAL.sub(lambda match: match[1] + _ORDINAL_ENDINGS[(match.lastindex or 2) - 2], text))
    text = _POINT.sub(r"\1,\2", _MINUS.sub("−", _YEARS.sub(r"\1–\2", text)))
    return _THOUSANDS.sub(lambda match: f"{int(match[1]):,}".replace(",", "\u00a0"), text)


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
        if mark[0] in "…⋯":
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


# Words that a text without «ё» writes with «е» and that are then no other word: «все» and «небо» are not here.
_YO_WORDS = """
ещё её неё моё твоё своё твоём своём чьё чьём ничьё причём почём нипочём вперёд насчёт вдвоём втроём живьём днём путём
огнём дождём конём трёх четырёх четырём шёл пошёл пришёл ушёл вошёл нашёл подошёл зашёл дошёл прошёл перешёл сошёл отошёл
обошёл произошёл привёл увёл повёл идёт пойдёт придёт уйдёт найдёт подойдёт войдёт зайдёт дойдёт пройдёт произойдёт
идёшь пойдёшь придёшь уйдёшь найдёшь идём пойдём придём уйдём найдём идёте пойдёте придёте найдёте живёт живёшь живём
живёте даёт даёшь даём даёте ждёт ждёшь ждём ждёте несёт несёшь ведёт ведёшь зовёт зовёшь поёт поёшь бьёт бьёшь пьёт
пьёшь пьём льёт убьёт убьёшь убьём умрёт умрёшь умрём возьмёт возьмёшь возьмём возьмёте поймёт поймёшь поймём поймёте
начнёт начнёшь начнём вернёт вернёшь вернём остаётся остаёшься удаётся сдаётся придётся найдётся начнётся вернётся
вернёшься вернёмся смеётся смеёшься бьётся
ребёнок самолёт полёт счёт отчёт расчёт актёр партнёр лёд объём приём подъём ёлка огонёк паренёк кошелёк зверёк
серьёзно надёжно
"""
_YO_STEMS = "чёрн жёлт зелён тёмн тёпл тяжёл твёрд весёл мёртв серьёзн надёжн четвёрт"
_ENDINGS = "ый ая ое ые ого ой ому ую ым ом ых ыми"
_YO = {word.replace("ё", "е"): word for word in (
    *_YO_WORDS.split(), *(stem + ending for stem in _YO_STEMS.split() for ending in _ENDINGS.split())) if "ё" in word}
_YO_FORMS = frozenset(_YO.values())
_RUSSIAN_WORD = re.compile("[А-Яа-яЁё]+")
# So many words with «ё», and this many times more than without it, show how the book is written.
_YO_ENOUGH, _YO_MORE = 10, 2


def uniform_yo(texts: list[str], kept: list[str]) -> list[str]:
    """Write «ещё» in the batches that have «еще» when most of the book uses «ё».

    Only words that cannot be mistaken for others are changed, and none of the words in ``kept``.
    """
    own = {word.casefold() for text in kept for word in _RUSSIAN_WORD.findall(text)}
    with_yo = without = 0
    for text in texts:
        for word in _RUSSIAN_WORD.findall(text):
            word = word.casefold()
            with_yo += word in _YO_FORMS
            without += word in _YO
    if not without or with_yo < _YO_ENOUGH or with_yo < without * _YO_MORE:
        return texts

    def written(match: re.Match[str]) -> str:
        word = match[0]
        lowered = word.casefold()
        found = _YO.get(lowered)
        if found is None or lowered in own:
            return word
        return "".join(("Ё" if old.isupper() else "ё") if new == "ё" else old for old, new in zip(word, found))

    return [_RUSSIAN_WORD.sub(written, text) for text in texts]


# A message of a game, 【任务完成】, in the brackets that a translation may choose.
_SIGN = re.compile(r"【([^【】]*)】")
_SIGN_KINDS = (re.compile(r"\[([^\[\]]*)\]"), _SIGN)
_WHOLE_QUOTE = re.compile(r"«([^«»]*)»[.]?")
_SIGNS_ENOUGH, _SIGNS_MORE = 5, 3


def uniform_signs(texts: list[str], sources: list[str]) -> list[str]:
    """«Задание выполнено» and 【Задание выполнено】 in a book whose messages stand in [square] brackets become [Задание выполнено]."""
    signs = {index: len(found) for index, source in enumerate(sources) if (found := _SIGN.findall(source))}
    square, wide = (sum(1 for index in signs if len(kind.findall(texts[index])) == signs[index]) for kind in _SIGN_KINDS)
    most, least = max(square, wide), min(square, wide)
    if most < _SIGNS_ENOUGH or most < least * _SIGNS_MORE:
        return texts
    first, last = ("[", "]") if square > wide else ("【", "】")
    other = _SIGN_KINDS[square > wide]
    changed = list(texts)
    for index, amount in signs.items():
        text = texts[index]
        if len(other.findall(text)) == amount:
            changed[index] = other.sub(lambda match: first + match[1] + last, text)
        elif _SIGN.fullmatch(sources[index].strip()) and (quoted := _WHOLE_QUOTE.fullmatch(text)):
            changed[index] = first + quoted[1].replace("„", "«").replace("“", "»") + last
    return changed


# “走吧。” is speech, “英雄” is a word in quotation marks.
_SPOKEN = re.compile("[“「\"][^”」\"]*[。！？…，、～—.!?,~][”」\"]")
# «Идём». · «Идём!» — позвал он. The words before the dash have no quotation of their own.
_QUOTED_LINE = re.compile(r"«([^«»\n⟦⟧]*(?:[^«»\n⟦⟧\s.,]|\.\.))»([.,]?)(?:( — )([а-яё][^«»\n⟦⟧]*))?")
_THOUGHT = re.compile(r"дума|мысл|про себя|в уме|написа|прочита|гласи", re.IGNORECASE)
# So many lines of dialogue with a dash, and this many times more than in quotation marks, show how the book has them.
_DIALOGUE_ENOUGH, _DIALOGUE_MORE = 10, 3


def uniform_dialogue(texts: list[str], sources: list[str]) -> list[str]:
    """«Идём», — позвал он in a book whose dialogue has dashes becomes — Идём, — позвал он.

    Only a paragraph that is one line of speech in the original too is changed. Thoughts keep their quotation marks.
    """
    spoken = [index for index, source in enumerate(sources) if _SPOKEN.match(source.strip())]
    dashes = sum(1 for index in spoken if texts[index].startswith("— "))
    quoted = [index for index in spoken if texts[index].startswith("«")]
    if not quoted or dashes < _DIALOGUE_ENOUGH or dashes < len(quoted) * _DIALOGUE_MORE:
        return texts
    changed = list(texts)
    for index in quoted:
        match = _QUOTED_LINE.fullmatch(texts[index])
        # «Идём, — сказал он. — Быстрее» has the author inside and stays as it is.
        if match is None or re.search("[,.!?…] — ", match[1]) or match[4] and _THOUGHT.search(match[4]):
            continue
        words, mark, joint, author = match.groups()
        ended = words[-1] in ".!?…"
        if author is None:
            changed[index] = f"— {words}{'' if ended else '.'}"
        elif ended or mark == ",":
            changed[index] = f"— {words}{'' if ended else ','}{joint}{author}"
    return changed
