"""Point out a number in a sentence that the translation seems to have changed: 三十五元 against «53 юаня».

The check never refuses an answer. Prose may round, convert or drop a number for good reasons, so a mismatch is only a
note for proofreading, and it is made only when a number of the original is missing from the translation while the
translation states another one.
"""

import re
from functools import lru_cache

from .clock import clock_or_price, without_clock
from .numerals import DIGITS, MONTH_NAME, MONTH_STEMS, NUMBER, UNITS, _estimate, _integer, _simplified, characters, plain_words

_ENDING = r"(?:[а-яё]*)"
_ORDINAL_ENDING = r"(?:ый|ая|ое|ого|ой|ую|ым|ом|ому|ые|ых|ыми?)"
# Every form of a Russian numeral, from its stem. Longer words come first where one is the start of another.
_WORDS: tuple[tuple[str, int], ...] = (
    (r"одиннадцат" + _ENDING, 11), (r"двенадцат" + _ENDING, 12), (r"тринадцат" + _ENDING, 13),
    (r"четырнадцат" + _ENDING, 14), (r"пятнадцат" + _ENDING, 15), (r"шестнадцат" + _ENDING, 16),
    (r"семнадцат" + _ENDING, 17), (r"восемнадцат" + _ENDING, 18), (r"девятнадцат" + _ENDING, 19),
    (r"двадцат" + _ENDING, 20), (r"тридцат" + _ENDING, 30), (r"сорок(?:а|ов" + _ENDING + ")?", 40),
    (r"(?:пятьдесят|пятидесят)" + _ENDING, 50), (r"(?:шестьдесят|шестидесят)" + _ENDING, 60),
    (r"(?:семьдесят|семидесят)" + _ENDING, 70), (r"(?:восемьдесят|восьмидесят)" + _ENDING, 80),
    (r"девяност" + _ENDING, 90),
    (r"двести|двухсот" + _ENDING + "|двумстам|двумястами", 200), (r"триста|тр[её]хсот" + _ENDING + "|тр[её]мстам", 300),
    (r"четыреста|четыр[её]хсот" + _ENDING, 400), (r"пятьсот|пятисот" + _ENDING, 500),
    (r"шестьсот|шестисот" + _ENDING, 600), (r"семьсот|семисот" + _ENDING, 700),
    (r"восемьсот|восьмисот" + _ENDING, 800), (r"девятьсот|девятисот" + _ENDING, 900),
    (r"сто|ста|сот" + _ORDINAL_ENDING, 100),
    (r"один|одна|одно|одного|одному|одним|одном|одной|одну|перв" + _ORDINAL_ENDING, 1),
    (r"два|две|двух|двум|двумя|двое|двоих|двоим|втор" + _ORDINAL_ENDING, 2),
    (r"три|тр[её]х|тр[её]м|тремя|трое|троих|троим|третий|треть(?:его|ему|им|ем|я|ей|ю|е|и|их)", 3),
    (r"четыре|четыр[её]х|четыр[её]м|четырьмя|четверо|четверых|четверым|четв[её]рт" + _ORDINAL_ENDING, 4),
    (r"пять|пяти|пятью|пятеро|пятерых|пятерым|пят" + _ORDINAL_ENDING, 5), (r"шесть|шести|шестью|шестеро|шестерых|шест" + _ORDINAL_ENDING, 6),
    (r"семь|семи|семью|семеро|семерых|седьм" + _ORDINAL_ENDING, 7), (r"восемь|восьми|восемью|восьмью|восьм" + _ORDINAL_ENDING, 8),
    (r"девять|девяти|девятью|девят" + _ORDINAL_ENDING, 9), (r"десять|десяти|десятью|десят" + _ORDINAL_ENDING, 10),
)
_HALVES = {"полтора": 1.5, "полторы": 1.5, "полутора": 1.5}
_SCALES = ((r"тысяч" + _ENDING + r"|тыс", 1000), (r"миллион" + _ENDING + r"|млн", 10 ** 6),
           (r"миллиард" + _ENDING + r"|млрд", 10 ** 9))
# двадцатипятилетний: a tens stem and a unit stem inside one word.
_TENS_INSIDE = (("двадцати", 20), ("тридцати", 30), ("сорока", 40), ("пятидесяти", 50), ("шестидесяти", 60),
                ("семидесяти", 70), ("восьмидесяти", 80), ("девяносто", 90))
_UNITS_INSIDE = (("одно", 1), ("двух", 2), ("трёх", 3), ("трех", 3), ("четырёх", 4), ("четырех", 4), ("пяти", 5),
                 ("шести", 6), ("семи", 7), ("восьми", 8), ("девяти", 9))
_WORD_VALUES = [(re.compile(pattern), value) for pattern, value in _WORDS]
_SCALE_VALUES = [(re.compile(pattern), value) for pattern, value in _SCALES]
_TOKEN = re.compile(r"[0-9]{1,3}(?:[ \u00a0\u202f][0-9]{3})+(?![0-9])|[0-9]+(?:[.,][0-9]+)?|[А-Яа-яЁё]+")

# After these the original gives a rough amount, or a unit that a translation converts: 三斤 may be «полтора кило».
_LOOSE = re.compile(rf"(?:[几幾数數多余餘近约約半]|(?<=[十百千])[来來]|(?<![早晚])上)(?:{NUMBER})|(?:{NUMBER})(?:[几幾多余餘来來]|个?[半]"
                    r"|(?<![十百千万亿])[两兩]|[斤里尺寸丈亩畝钱錢更成折倍刻周旬代世辰]|个?(?:星期|礼拜|禮拜|时辰|時辰|多|来))")
# Round numbers that prose uses on its own account: «сто раз», «тысяча чертей», «двадцать четыре часа» for 一天一夜.
_FREE_WORDS = frozenset((10, 12, 20, 24, 30, 40, 60, 100, 1000))
_COUNTED = re.compile(r"\s+(?:час(?:а|ов)?|утра|вечера|ночи|дня)(?![а-яё])", re.IGNORECASE)
_DECIMAL_SOURCE = re.compile(rf"([0-9]+)\.([0-9]+)([{''.join(UNITS)}]*)")
# 四十有二 is 四十二 in an old style.
_CLASSICAL = re.compile(r"(?<=[十百])有(?=[一二三四五六七八九](?![一-鿿]))")
_THOUSANDS = re.compile(r"(?<=[0-9])[,，](?=[0-9]{3}(?![0-9]))")
# Someone who is 二十五岁 «живёт двадцать шестой год».
_YEAR_RUNS = re.compile(r"(?:ш[её]л|пошёл|пошел|ид[её]т)(?![а-яё])", re.IGNORECASE)
_AFTER_UNIT = re.compile(rf"({NUMBER})[米块塊元度]([{''.join(DIGITS)}0-9]{{1,2}})(?![{''.join(UNITS)}])")
# 九十分钟 is «полтора часа» and 一天 «двадцать четыре часа».
_CONVERTED = {"个季度": 3, "分钟": 1 / 60, "分鐘": 1 / 60, "秒": 1 / 60, "小时": 60, "个小时": 60, "个钟头": 60, "天": 24, "个月": 1 / 12,
              "年": 12}
# 五公里 is «пять тысяч метров» only with the metres: «пять тысяч километров» is a mistake.
_RESCALED = [(units, factor, re.compile(rf"(?<!\w)(?:{written})(?!\w)", re.IGNORECASE)) for units, factor, written in (
    (("公里", "千米"), 1000, r"метр\w*|м"), (("公斤", "千克"), 1000, r"грамм\w*|г"), (("吨", "噸"), 1000, r"кило\w*|кг"),
    (("米",), 100, r"сантиметр\w*|см"), (("米",), 1 / 1000, r"километр\w*|км"), (("克",), 1 / 1000, r"кило\w*|кг"),
    (("厘米", "公分"), 1 / 100, r"метр\w*|м"), (("厘米", "公分"), 10, r"миллиметр\w*|мм"), (("毫升",), 1 / 1000, r"литр\w*|л"), (("升",), 1000, r"миллилитр\w*|мл"))]
_MINUTES = re.compile(rf"[点时:]钟?(?:差|过)?(?:半|{NUMBER})")
_REPUBLIC = re.compile(rf"民[国國]({NUMBER})年")


def _inside(word: str) -> int | None:
    for stem, tens in _TENS_INSIDE:
        if word.startswith(stem):
            for unit, value in _UNITS_INSIDE:
                if word.startswith(unit, len(stem)):
                    return tens + value
    return None


# «Трёхсоттысячная армия», «двадцатипятитысячный поход».
_ONE_WORD = re.compile(r"([а-яё]+?)(тысяч|миллион|миллиард)н(?:ый|ая|ое|ого|ой|ую|ым|ом|ому|ые|ых|ыми?)")
_STEMS_INSIDE = (("девятисот", 900), ("восьмисот", 800), ("семисот", 700), ("шестисот", 600), ("пятисот", 500), ("четырёхсот", 400), ("четырехсот", 400), ("трёхсот", 300), ("трехсот", 300), ("двухсот", 200), ("полуторасот", 150), ("сто", 100),
                 ("десяти", 10), ("одиннадцати", 11), ("двенадцати", 12), ("тринадцати", 13), ("четырнадцати", 14), ("пятнадцати", 15), *_TENS_INSIDE, *_UNITS_INSIDE, ("полутора", 1.5))


def _many_thousands(word: str) -> int | None:
    if (parts := _ONE_WORD.fullmatch(word)) is None:
        return None
    rest, value = parts[1], 0.0
    while rest:
        if (stem := max((stem for stem in _STEMS_INSIDE if rest.startswith(stem[0])), key=lambda stem: len(stem[0]), default=None)) is None:
            return None
        rest, value = rest[len(stem[0]):], value + stem[1]
    return int(value * {"тысяч": 1000, "миллион": 10 ** 6, "миллиард": 10 ** 9}[parts[2]])


# A book repeats its words, and every word is held against each numeral.
@lru_cache(maxsize=65536)
def _word(word: str) -> int | None:
    if (value := _many_thousands(word) or _inside(word)) is not None:
        return value
    return next((value for pattern, value in _WORD_VALUES if pattern.fullmatch(word)), None)


@lru_cache(maxsize=65536)
def _scale(word: str) -> int | None:
    return next((value for pattern, value in _SCALE_VALUES if pattern.fullmatch(word)), None)


def russian_numbers(text: str) -> list[tuple[float, bool]]:
    """The numbers of a Russian text, each with whether it states a count for certain: it is written in digits,
    or it is a small number of hours or days."""
    found: list[tuple[float, bool]] = []
    total = group = 0.0
    last = 0.0
    digits = open_number = False

    def close() -> None:
        nonlocal total, group, last, digits, open_number
        if open_number:
            value = total + group
            found.append((value, digits or value < 10 and _COUNTED.match(text, stop) is not None))
        total = group = last = 0.0
        digits = open_number = False

    end = stop = 0
    for token in _TOKEN.finditer(text):
        gap, end = text[end:token.start()], token.end()
        # A number written in several words has only spaces inside it.
        if gap.strip(" \u00a0\u202f"):
            close()
        word = token[0].casefold()
        if word[0].isdecimal():
            close()
            value = float(re.sub(r"[ \u00a0\u202f]", "", word).replace(",", ".")) if len(word) <= 15 else 0.0
            group, last, digits, open_number, stop = value, value, True, True, end
            continue
        scale = _scale(word)
        if scale is not None:
            if open_number:
                total, group, last = total + (group or 1) * scale, 0.0, float(scale)
            else:
                total, group, last, open_number = float(scale), 0.0, float(scale), True
            stop = end
            continue
        if word in _HALVES:
            close()
            group, last, open_number, stop = _HALVES[word], 1.0, True, end
            continue
        number = _word(word)
        if number is None:
            close()
            continue
        # 20 is followed by 5 and 100 by 20; «два, пять» and «пять десять» are two numbers.
        rank = 1 if number < 10 else 10 if number < 20 else 20 if number < 100 else 100
        fits = open_number and not digits and (group == 0 or last >= 100 > number or last >= 20 and last < 100 and rank == 1)
        if not fits:
            close()
        group, last, open_number, stop = group + number, float(number), True, end
    close()
    return found


def _readings(numeral: str) -> set[float]:
    """Everything the numeral and its parts may stand for: 七七四十九 holds 49, and 一万五 is 15 000 as well."""
    values: set[float] = set()
    for start in range(len(numeral)):
        for stop in range(start + 1, len(numeral) + 1):
            # 一百二 is only ever 120: 102 would be written 一百零二.
            values.add(_integer(numeral[start:stop], shorthand=True))
    if (between := re.fullmatch("(.*[十百千万])[一二两三四五六七八]([二三四五六七八九])", numeral)) is not None:
        # 十二三 is twelve or thirteen.
        values.add(_integer(between[1] + between[2], shorthand=True))
    return values


def _whole(match: re.Match[str]) -> str:
    """3.5万 as 35000; a decimal without a unit stays as it is."""
    if not match[3]:
        return match[0]
    value = round(float(f"{match[1]}.{match[2]}") * _integer("1" + match[3]), 6)
    return str(int(value)) if value == int(value) else match[0]


def _said_short(value: float) -> float:
    """«Миллион двести» is a million and two hundred thousand."""
    rest = value % 10 ** 6
    return value + rest * 999 if value > 10 ** 6 and rest < 1000 and rest % 50 == 0 else value


# 今年七十有三 says no 岁.
_AGE_TOLD = re.compile("(?:今年|年方|年已|年近|年届|芳龄|高寿|年纪|虚度|享年)(?:都|也|已经|已|刚|整|才|是)*$")


def changed_number(source: str, translation: str, small_too: bool = False) -> tuple[str, str] | None:
    """The numeral of the original that is missing and the number written instead, or None when all looks right.

    With ``small_too`` the numbers from three to nine count as well, which come with any noun.
    """
    # 1,000人 is a thousand people.
    source = _DECIMAL_SOURCE.sub(_whole, _THOUSANDS.sub("", _CLASSICAL.sub("", _simplified(source))))
    if len(source) > 4000 or len(translation) > 12000 or _LOOSE.search(source):
        return None
    translation, told = without_clock(translation)
    originals: list[tuple[str, set[float]]] = []
    for match in re.finditer(NUMBER, source):
        numeral = match[0]
        if len(numeral) > 12:
            return None
        values = _readings(numeral)
        following = source[match.end():match.end() + 1]
        if following in ("点", "时", ":"):
            # 下午三点半 is 15:30, «половина четвёртого» and «три часа» alike; minutes may count down to the next hour.
            shifts = (1, 12, 13) if _MINUTES.match(source, match.end()) else (12,)
            values |= {value + shift for value in values for shift in shifts if value <= 24}
        elif source[match.start() - 1:match.start()] in ("点", "时", ":") and match.start():
            values |= {60 - value for value in values if value < 60}
        elif (following in ("岁", "歲") or _AGE_TOLD.search(source[:match.start()])) and _YEAR_RUNS.search(translation):
            values |= {value + 1 for value in values}
        elif following == "年" and len(numeral) <= 2:
            values |= {value + century for value in values for century in (1900, 2000)}
        for unit, factor in _CONVERTED.items():
            if source.startswith(unit, match.end()):
                values |= {round(value * factor, 6) for value in values}
        for units, factor, written in _RESCALED:
            if source.startswith(units, match.end()) and written.search(translation):
                values |= {round(value * factor, 6) for value in values}
        originals.append((numeral, values))
    for match in _REPUBLIC.finditer(source):
        originals.append((match[1], {_integer(match[1]) + 1911, _integer(match[1])}))
    for match in _AFTER_UNIT.finditer(source):
        # 一米八 is «метр восемьдесят» or 180 см, and 三块五 is 3,50.
        whole, rest = _integer(match[1]), _integer(match[2])
        rest = rest * 10 if len(match[2]) == 1 else rest
        originals.append((match[0], {rest, whole * 100 + rest}))
    if not originals:
        return None
    stated = [(_said_short(value), in_digits) for value, in_digits in russian_numbers(translation)]
    values_written = {value for value, _ in stated} | told
    known: set[float] = set().union(*(values for _, values in originals))
    known |= {hour % 12 for hour in known if 12 < hour <= 24}
    if "后天" in source or "大前天" in source:
        # «Через 3 дня».
        known |= {2.0, 3.0}
    missing = next((numeral for numeral, values in originals if not values & values_written), None)
    if missing is None:
        return None
    aged = [values for (_, values), match in zip(originals, re.finditer(NUMBER, source), strict=False) if source[match.end():match.end() + 1] in ("岁", "歲")]
    if len(originals) == len(aged) == 1 and len(stated) == 1 and 10 < stated[0][0] < 100:
        # 三十岁 as «ему сорок»: an age is never a round number of the translator's own.
        return missing, f"{stated[0][0]:g}"
    for value, in_digits in stated:
        # «Один», «два» and the like come with any noun, so a small number counts only when it certainly states a count.
        if value not in known and (in_digits or value >= 10 and value not in _FREE_WORDS) and not _decimal_of(value, known):
            return missing, f"{value:g}" if value < 1e6 else f"{value:.0f}"
    # 三岁 as «в четыре года»: a small number that nothing in the original gives stands where a small one is lost.
    small = None if not small_too else next((numeral for numeral, values in originals if numeral in _SMALL and not values & values_written), None)
    if small is not None and not _NO_NUMBER.search(source):
        for cardinal in _CARDINAL.finditer(translation):
            if (stands_for := cardinal.lastindex) is not None and stands_for not in known:
                return small, f"{stands_for}"
    return None


# 八竿子打不着 is «до седьмого колена», and 怀孕三个月 «на четвёртом месяце».
_NO_NUMBER = re.compile("竿子|怀孕|身孕|周岁|虚岁|三番|再三|三五|三三两两|四处|五花|七上|七嘴|乱七|四面|三思|十之")
_CARDINAL = re.compile(r"(?<![\w-])(?:()()(три|тр[её]х|тр[её]м|тремя)|(четыре|четыр[её]х|четыр[её]м|четырьмя)|(пять|пяти|пятью)|(шесть|шести|шестью)|(семь|семи)|(восемь|восьми|восемью)|(девять|девяти|девятью))(?![\w-])", re.IGNORECASE)
_SMALL = frozenset("三四五六七八九")


def _decimal_of(value: float, known: set[float]) -> bool:
    """3,5 for 三点五 or 三块五: both parts of the decimal are in the original."""
    if value == int(value):
        return False
    whole, _, fraction = f"{value:.6f}".rstrip("0").partition(".")
    return int(whole) in known and int(fraction) in known


# The hour with its part of the day: 下午三点 is «три часа дня», not «три часа утра».
_PERIOD_HOUR = re.compile(rf"(凌晨|半夜|夜里|深夜|早上|早晨|清晨|上午|中午|下午|傍晚|晚上)({NUMBER})[点时:]")
_DAY_PARTS = {"凌晨": "ночи утра", "半夜": "ночи утра", "夜里": "ночи утра вечера", "深夜": "ночи утра вечера", "早上": "утра",
              "早晨": "утра", "清晨": "утра", "上午": "утра дня", "中午": "дня", "下午": "дня вечера", "傍晚": "вечера дня",
              "晚上": "вечера ночи"}
_RUSSIAN_HOUR = re.compile(r"([0-9]{1,2}(?::[0-9]{2})?|[а-яё]+)(?:\s+час(?:а|ов|у)?)?\s+(утра|дня|вечера|ночи)(?![а-яё])",
                           re.IGNORECASE)
_MONTH = re.compile(rf"(?<![个個])({NUMBER})月(?!初)")
_MONTH_OF_OLD = re.compile(rf"(?<![个個{''.join((*DIGITS, *UNITS))}])({NUMBER})月(?:初[{''.join(DIGITS)}十]|十五)")
_LUNAR = re.compile("八月十五(?![日号])|中秋|端午|重阳|重陽|初|正月|腊月|臘月|[农農阴陰][历曆歷]")
_BELOW_ZERO = re.compile(rf"零下({NUMBER})")
_COLD = re.compile(r"[-−–—] ?[0-9]|минус|мороз|ниже нуля|холод|стуж", re.IGNORECASE)


def _changed_day_part(source: str, translation: str) -> tuple[str, str] | None:
    hours = _PERIOD_HOUR.findall(source)
    written = _RUSSIAN_HOUR.findall(translation)
    # With several times in one sentence it is not known which is which.
    if len(hours) != 1 or len(written) != 1:
        return None
    (period, numeral), (hour, part) = hours[0], written[0]
    value = int(hour.partition(":")[0]) if hour[0].isdecimal() else 1 if hour.casefold() == "час" else _word(hour.casefold())
    if value is None or value % 12 != _integer(numeral) % 12 or part.casefold() in _DAY_PARTS[period].split():
        # «Два дня» for 两天 beside another hour is a count of days, not a time.
        return None
    return f"{period}{numeral}点", f"{hour} {part}"


def _changed_month(source: str, translation: str) -> tuple[str, str] | None:
    if _LUNAR.search(source):
        # 八月十五 of the old calendar is the middle of autumn and never «пятнадцатое августа».
        own = [match for match in _MONTH_OF_OLD.finditer(source)]
        written = [match[0] for match in MONTH_NAME.finditer(translation)]
        if len(own) == len(written) == 1 and MONTH_STEMS.index(stem if (stem := written[0].casefold()) in MONTH_STEMS else "ма") + 1 == _integer(own[0][1]):
            return own[0][0], written[0].casefold() + "…"
        return None
    months = {_integer(numeral) for numeral in _MONTH.findall(source)}
    if not months or not all(1 <= month <= 12 for month in months):
        return None
    named = [match[0] for match in MONTH_NAME.finditer(translation)]
    for name in named:
        stem = name.casefold()
        if (MONTH_STEMS.index(stem if stem in MONTH_STEMS else "ма") + 1) not in months:
            return f"{sorted(months)[0]}月", name.casefold() + "…" if stem in MONTH_STEMS else name
    return None


# What is counted in the same way in both languages. A count beside such a word needs no other proof: 三个儿子 is not
# «два сына», though «два» alone may stand with any noun.
_COUNTS = (
    ("[条條只個个块塊张張](?=[，。！；了]|$)", r"штук\w*"), ("[国國](?![庆慶志籍人语語产產画畫])", r"(?:стран|государств|держав)\w*"),
    ("岁|歲|年(?![级級代纪紀])", r"лет|год(?:а|ов|у|ом|ами|ах|ам)?"), ("天", r"д(?:ень|ня|ней|нями|ням|нях)|сут(?:ки|ок|кам|ками)"),
    ("个月|個月", r"месяц(?:а|ев|ем|ам|ами|ах)?"), ("个?小时|個?小時|个?钟头|個?鐘頭|点|點|时(?![候辰])|時(?![候辰])", r"час(?:а|ов|ам|ами|у)?"),
    ("[个個]?时辰", r"час(?:а|ов|ам|ами)?"), ("分钟|分鐘", r"минут(?:а|ы|у|ам|ами)?"), ("[个個名位]?人", r"человек(?:а|у|ом)?|люд(?:и|ей|ям|ьми)"),
    ("[个個]?儿子|[个個]?兒子", r"сын(?:а|овей|овья|овьям|овьями)?"), ("[个個]?女儿|[个個]?女兒", r"доч(?:ь|ери|ерей|ерям|ерьми|ка|ки|ек|кам)"),
    ("[个個]?孩子", r"дет(?:и|ей|ям|ьми)|реб[её]нка|ребят(?:а|ишек)?"), ("[次回遍趟下](?![雨雪来去面午个車车])", r"раз(?:а|у)?"), ("步", r"шаг(?:а|ов|и|ам|ами)?"),
    # Things with a count word of their own: 三杯酒 as «две рюмки».
    ("杯", r"(?:рюм[ок]|чаш[ек]|чашеч[ек]|бокал|чар[ок]|чароч[ек]|стакан|круж[ек]|пиал|стоп[ок])\w*"), ("碗", r"(?:мис[ок]|чаш[ек]?|пиал|тарел[ок]|плош[ек]|порци)\w*"),
    ("壶|壺|瓶|坛|壇|罐", r"(?:чайник|кувшин|бутыл[ок]|флакон|склян[ок]|жбан|банк|банок|горш)\w*"), ("本书?|本書|册|冊", r"(?:книг|книж[ек]|том|тетрад|альбом)(?!ител)\w*"),
    ("[个個位名]?客人", r"гост(?:я|ей|и|ям|ями)"), ("件衣[服裳]|套衣[服裳]", r"(?:плать|наряд|костюм|одея)\w*"), ("[辆輛]", r"(?:машин|повоз[ок]|карет|телег|экипаж|автомобил|автобус|грузовик|велосипед)\w*"),
    ("棵|株", r"(?:дерев|сос[ен]|ив|тополе?|куст|саженц|берёз|берез|слив|персик)\w*"), ("[个個记記]?(?:巴掌|耳光)", r"(?:пощ[её]чин|оплеух|затрещин)\w*"),
    ("把(?:刀|剑|劍|匕首|枪|槍|椅|伞|傘|钥匙|鑰匙|锁|鎖)", r"(?:нож|меч|сабл|кинжал|пистолет|ружь|ружей|стул|зонт|ключ|зам[ок])\w*"), ("[颗顆]", r"(?:звезд|зв[её]зд|жемчуж|зуб|пул|бусин|конфет|гвозд|пилюл|зерн|зёр)\w*"),
    ("[层層](?!次)", r"этаж(?:а|ей|и|ах|ам|ами)|слой|слоя|сло[её]в|ярус\w*"), ("封", r"пис(?:ьм|ем)\w*"), ("[双雙对對](?![方面])", r"пар(?:ы|у|ами|ах)?"), ("枚", r"(?:кол(?:ьц|ец)|перст|монет|печат|медал|яиц|яйц|снаряд)\w*"),
    ("句(?:话|話|诗|詩)?", r"(?:фраз|строк|строч[ек]|слов|реплик|предложени)\w*"), ("[张張]", r"(?:лист|билет|стол|стул|карт|кроват|снимк|фотографи|талисман|банкнот|купюр)\w*"),
    ("[间間]", r"(?:комнат|палат|лав[ок]|зал|камер|помещени)\w*"), ("扇", r"(?:двер|окн|окон|створ[ок]|ворот)\w*"), ("座", r"(?:гор|город|дом|баш[ен]|мост|храм|могил|остров|дворц|пик|вершин)\w*"),
    ("艘", r"(?:корабл|лодок|лодк|суд|катер|джон[ок])\w*"), ("[种種]", r"(?:вид|сорт|способ|вариант|рода?)\w*"), ("[个個]?(?:纸|紙|木|铁|鐵)?箱", r"(?:ящик|сундук|короб[ок]|чемодан)\w*"), ("滴", r"кап(?:л|ель)\w*"),
    ("[支枝]", r"(?:стрел|кист|сигарет|ручк|ручек|карандаш|роз|свеч|цвет)\w*"), ("[只隻条條](?:狗|小狗)", r"(?:собак|пс|щен)\w*"), ("[只隻](?:猫|貓)", r"(?:кош[ек]|кот)\w*"), ("匹", r"(?:кон|лошад|скакун)\w*"),
    ("公里|千米", r"километр(?:а|ов|ам|ами)?|км"), ("平米|平方米|平方", r"квадратн\w*\s+метр\w*|кв\.?\s?м|квадрат(?:а|ов)"), ("米(?![饭粥粒线粉缸汤一二三四五六七八九0-9])", r"метр(?:а|ов|ам|ами|е|ах)?"),
    ("公斤|千克", r"кило(?:грамм\w*)?|кг"), ("吨|噸", r"тонн(?:а|ы|у|ами)?"), ("厘米|公分", r"сантиметр(?:а|ов|ам|ами|ах)?|см"), ("度(?![假过])", r"градус(?:а|ов|ам|ами)?"),
    ("局(?!长)", r"парт(?:ия|ии|ий|ию|иями)|раунд(?:а|ов|ы)?"), ("夜(?![里晚])", r"ноч(?:ь|и|ей|ам|ами|ах)"), ("页|頁", r"страниц(?:а|ы|у|ам|ами)?"), ("集(?!团|市|合)", r"сери(?:я|и|й|ю|ям)"),
    ("[声聲](?![音调響响势息望誉])", r"(?:раз(?:а|у)?|удар\w*|выстрел\w*|гудк\w*|крик\w*|хлопк\w*)"), ("[头頭](?=[，。！？；了]|$|[^发發顶頂上里目脑绪]{0,2}(?:骆驼|駱駝|牛|猪|豬|羊|狮|獅|象|驴|驢|狼|熊|鹿))", r"(?:верблюд|бык|быч|коров|вол|свин|ов[ец]|баран|слон|льв|лев|осл|волк|медвед|олен|голов|кабан)\w*"),
    ("[根個个](?:手指|指头|手指头)", r"пал(?:ец|ьц|ьч)\w*"), ("[个個枚]?(?:硬币|硬幣|铜钱|銅錢|铜板|銅板)", r"(?:монет|медяк|грош)\w*"), ("招(?![数式呼待牌手聘惹])", r"(?:при[её]м|удар|выпад)\w*"), ("圈", r"круг(?:а|ов|и)?|кр[её]г"), ("朵", r"цвет(?:ка|ков|ок|ов|ы)"), ("分(?![钟鐘之一二三四五六七八九十0-9])", r"балл(?:а|ов|ы)?|очк(?:о|а|ов)|очков"), ("级台阶|個台阶|个台阶", r"ступен(?:ь|и|ек|ей|ьки)"),
    ("[只隻](?:鸟|鳥|鸡|雞)", r"(?:птиц|птах|кур|петух)\w*"), ("[条條]鱼|[条條]魚|尾", r"(?:рыб)\w*"), ("[个個](?:男孩|少年)", r"(?:мальчи|юнош|парн)\w*"), ("[个個](?:女孩|少女|姑娘)", r"(?:девоч|девуш|девиц)\w*"),
    ("[个個]喷嚏|[个個]噴嚏", r"раз(?:а)?"), ("[变變](?![成得作化])", r"раз(?:а)?"), ("道(?:车辙|車轍|痕迹|伤疤|傷疤|伤口|傷口|疤|血痕|皱纹|皺紋|口子|沟|溝|光)", r"(?:коле|след|шрам|рубц|ран|полос|царапин|морщин|бороз|луч|порез)\w*"),
    ("袋(?!子)", r"(?:меш[оке]|пакет|сум[ок])\w*"), ("桶", r"(?:вед[её]?р|вёд[ер]|боч[ек])\w*"), ("[筐篮籃篓](?!子|球)", r"(?:корзин|лукош)\w*"), ("幅(?!度)", r"(?:картин|свит[ок]|полот)\w*"),
    ("[节節][课課]", r"урок\w*"), ("首(?![都领領先次要相饰飾])", r"(?:пес[ен]|стих)\w*"), ("部(?:电影|電影|片)", r"(?:фильм|картин)\w*"), ("[盏盞]", r"(?:ламп|фонар|светильник|огон|огн)\w*"), ("堆(?!积)", r"куч\w*"),
    ("排(?![队列斥除练骨])", r"ряд(?:а|ов|ы|ами)?"), ("道菜", r"блюд\w*"), ("道[题題]", r"(?:задач|вопрос|пример)\w*"), ("[户戶](?:人家|人)", r"(?:сем[ье]|двор|дом)\w*"), ("代(?=人|单传|同堂|，|。|$)", r"поколени\w*"),
    ("拳", r"удар\w*|раз(?:а)?"), ("[枪槍](?=[，。！]|$|打|都)", r"(?:выстрел|пул)\w*"), ("口人", r"человек(?:а|ами)?|душ(?:и)?|рт(?:а|ов)"), ("斤", r"(?:цзин|фунт)\w*"), ("[块塊][钱錢]|元(?![旦帅素首婴宵气])", r"юан\w*"),
    ("[块塊颗枚个]?(?:下品|中品|上品|极品)?灵石", r"(?:камн|камен|кристалл)\w*"), ("床(?=被|棉)", r"одея[лт]\w*"), ("菜(?=[一二两]汤)", r"(?:блюд|закус)\w*"), ("秒[钟鐘]?", r"секунд\w*"), ("颗(?:丹药|丹|药丸)|枚(?:丹药|丹)|粒(?:丹药|丹|药丸|药)", r"(?:пилюл|таблет)\w*"),
    ("[个個名位]?小?(?:道士|和尚)", r"(?:монах|монаш|послушн|даос)\w*"), ("[个個名位]?长老", r"старейшин\w*"), ("[个個名位]?(?:刺客|杀手)", r"убий[цщ]\w*"), ("[个個名位]?(?:护卫|侍卫|守卫)", r"(?:страж|охран|телохран)\w*"), ("[个個名位]?(?:丫鬟|侍女|宫女)", r"(?:служан|девуш)\w*"),
    ("[匹]马?", r"(?:лошад|кон[ьяею]|скакун)\w*"), ("[盘盤][棋]", r"парт\w*"), ("[座](?=山峰|山头)", r"(?:вершин|гор|пик)\w*"), ("[把](?=飞剑|长剑|剑)", r"меч\w*"), ("[具](?=尸)", r"(?:тел|труп)\w*"), ("[串](?=糖葫芦|葡萄|烤串|肉串)", r"(?:палоч|гроз|шашл|шампур)\w*"),
    ("[封](?=信)", r"пис(?:ьм|ем)\w*"), ("[顿頓](?=饭|，|。)", r"раз(?:а)?"), ("[阶階](?=[法丹灵妖功符])", r"(?:ранг|ступен|уровн)\w*"), ("[层層](?=功|心法|境)", r"(?:ступен|уровн|слой|слоя)\w*"),
    # Fruit and bread, animals, people of one kind, the li of a road.
    ("[个個]?(?:苹果|蘋果)", r"ябло[кч]\w*"), ("[个個]?梨(?!花|树)", r"груш\w*"), ("[个個]?桃子?(?!花|树|园)", r"персик\w*"), ("[个個]?[鸡雞]?蛋(?!糕)", r"яиц|яйц\w*"), ("[个個]?[馒饅][头頭]", r"(?:пампуш|маньтоу|булоч|паров)\w*"),
    ("[个個]?包子", r"(?:пирож|баоцз|булоч)\w*"), ("[个個]?[饺餃]子", r"пельмен\w*"), ("里(?:路|地(?!区)|外|[远遠]|之外|(?=[，。]))", "ли"), ("[头頭](?:牛|老牛|黄牛)", r"(?:бык|быч|коров|вол)\w*"), ("[只隻头頭](?:羊|山羊|绵羊)", r"(?:ов|баран|коз)\w*"),
    ("[个個名]?士兵|[名个個]兵", r"(?:солдат|бойц|воин)\w*"), ("[个個名位]?弟子", r"учени[кц]\w*"), ("[个個名位]?[学學]生", r"(?:учени[кц]|студент|школьни)\w*"), ("[个個名]?[敌敵]人", r"(?:враг|противник)\w*"), ("[个個]字(?!眼)", r"(?:иероглиф|знак|букв)\w*"),
    ("[场場](?:比赛|比賽|球|雨|仗|战斗)", r"(?:матч|игр|дожд|сражени|битв|бо[её])\w*"), ("根", r"(?:пал[ок]|нит|волос|верёв|верев|прут|свеч|сигарет|столб|кост)\w*"), ("[块塊](?:石[头頭]|砖|磚|玉|糖|肉|骨[头頭])", r"(?:кам[ен]|кирпич|кус|нефрит|конфет|кост)\w*"),
)
_TWICE = {"дважды": "два раза", "трижды": "три раза", "четырежды": "четыре раза"}
_ADVERBS = re.compile(r"(?<!\w)(?:дважды|трижды|четырежды)(?!\w)", re.IGNORECASE)
_COUNTED_SOURCE = [(characters(unit), re.compile(rf"(?<![第{''.join(DIGITS)}{''.join(UNITS)}0-9.])({NUMBER})(?:[大整满滿]|小(?![时時]))?({unit})"),
                    re.compile(rf"(?<![а-яё])(?:{noun})(?![а-яё])", re.IGNORECASE)) for unit, noun in _COUNTS]
# «три его сына», «двух маленьких детей»; not «три часа дня».
_BETWEEN = re.compile(r"(?:^|\s)(?:его|её|ее|их|мои|твои|наши|ваши|свои|[а-яё]+(?:ых|их|ые|ие))\s*$", re.IGNORECASE)
_COUNT_WORDS = re.compile(r"(?:[а-яё]+|[0-9]+)(?:[ \u00a0](?:[а-яё]+|[0-9]+)){0,5}[ \u00a0]*$", re.IGNORECASE)
_ORDER = re.compile(r"(?:перв|втор|трет|четв[её]рт|пят|шест|седьм|восьм|девят|десят|дцат|сот)(?:ый|ий|ой|ая|ое|ого|ому|ую|ым|ом|ые|ых|ыми|ье|ья|ьего|ью|ьей)$", re.IGNORECASE)
# Someone's age by the old count is a year or two more, and 三天两头 is «то и дело».
_NO_COUNT = re.compile("虚岁|虛歲|(?:三天|隔三差五).{0,2}[两兩][头頭]|[两兩][头頭](?=[跑受为為不落都儿兒忙])")


def _russian_count(text: str) -> tuple[float, str] | None:
    """The count that ends the text, and its words: «двадцать пять» at the end of «ему исполнилось двадцать пять»."""
    if (between := _BETWEEN.search(text)) is not None and not russian_numbers(between[0]):
        text = text[:between.start()]
    if (tail := _COUNT_WORDS.search(text.rstrip())) is None:
        return None
    words = tail[0].split()
    if _ORDER.search(words[-1]) and not words[-1].casefold().endswith("ью"):
        return None
    for start in range(len(words)):
        numbers = russian_numbers(" ".join(words[start:]))
        if len(numbers) == 1 and all(russian_numbers(word) for word in words[start:]):
            return numbers[0][0], " ".join(words[start:])
    return None


def _changed_among(source: str, translation: str, originals: list[re.Match[str]], noun: re.Pattern[str]) -> tuple[str, str] | None:
    """三岁能背诗，五岁能写字 as «в четыре года, в пять лет»: one of the counts of a kind is not among the translation's."""
    if any(_LOOSE.search(source[max(0, found.start() - 1):found.end() + 1]) or _estimate(found[1]) or len(found[1]) > 6 or len(found[1]) > 1 and all(character in DIGITS for character in found[1]) for found in originals):
        return None
    counts = [_integer(found[1], shorthand=True) for found in originals]
    if min(counts) < 2 or max(counts) >= 100 or len(set(counts)) != len(counts):
        return None
    written = [(stated, found[0]) for found in noun.finditer(translation) if (stated := _russian_count(translation[max(0, found.start() - 120):found.start()])) is not None]
    # Every count has to stand in the translation, or it may be told in another way.
    if len(written) != len(counts) or len({stated[0] for stated, _ in written}) != len(written):
        return None
    strange = [(words, name) for (value, words), name in written if value not in counts]
    lost = [found for found, count in zip(originals, counts) if count not in {stated[0] for stated, _ in written}]
    known = {value for other in re.finditer(NUMBER, source) if len(other[0]) <= 12 for value in _readings(other[0])}
    if len(strange) != 1 or len(lost) != 1 or any(value in known for (value, _), _ in written if value not in counts):
        return None
    return lost[0][0], f"{strange[0][0]} {strange[0][1]}"


# 二少爷 as «третий молодой господин», 数到三 as «считаю до пяти».
_BY_BIRTH = re.compile("(?<![一二两三四五六七八九十第])([二三四五六七八九])(?:少爷|公子|小姐|姑娘|皇子|王爷|殿下|师兄|师弟|师姐|师妹|叔(?!公)|舅|姨|姑|婶|嫂|夫人|娘(?!娘)|长老|当家)")
_COUNT_TO = re.compile("[数數](?:到|至)([二三四五六七八九十])")
_UP_TO = re.compile(r"(?<!\w)до\s+(двух|тр[её]х|четыр[её]х|пяти|шести|семи|восьми|девяти|десяти)(?!\w)", re.IGNORECASE)


def _changed_rank(source: str, translation: str) -> tuple[str, str] | None:
    if len(born := {found[1]: found[0] for found in _BY_BIRTH.finditer(source)}) == 1:
        (sign, words), = born.items()
        told = [found for found in _ORDINAL.finditer(translation)]
        # Who is told by a name, «дядюшка Сань», has no number here, and a first or a further ordinal is of something else.
        if len({found[0].lower()[:3] for found in told}) == 1 and "第" not in source and (value := next(place for place, stem in enumerate(told[0].groups(), 1) if stem)) > 1 and value != _integer(sign) and not re.search(rf"(?<!{words[1:]}){sign}[^{words[1]}]", source.replace(words, "")):
            return words, told[0][0]
    if (up := _COUNT_TO.search(source)) and len(_COUNT_TO.findall(source)) == 1 and len(written := _UP_TO.findall(translation)) == 1 and russian_numbers(written[0])[0][0] != _integer(up[1]):
        return up[0], f"до {written[0]}"
    return None


def _changed_count(source: str, translation: str) -> tuple[str, str] | None:
    if _NO_COUNT.search(source):
        return None
    translation = _ADVERBS.sub(lambda match: _TWICE[match[0].lower()], without_clock(translation)[0])
    signs = frozenset(source)
    for needed, counted, noun in _COUNTED_SOURCE:
        if needed.isdisjoint(signs):
            continue
        # With several counts of one kind it is not known which is which, and 两三天 is any number of days.
        if len(originals := list(counted.finditer(source))) in (2, 3) and (mixed := _changed_among(source, translation, originals, noun)) is not None:
            return mixed
        if len(originals) != 1 or _LOOSE.search(source[max(0, originals[0].start() - 1):originals[0].end() + 1].replace("时辰", "天")):
            continue
        written = [(stated, found[0]) for found in noun.finditer(translation)
                   if (stated := _russian_count(translation[max(0, found.start() - 120):found.start()])) is not None]
        if len(written) != 1:
            continue
        numeral, ((value, words), name) = originals[0][1], written[0]
        if len(numeral) > 12 or _estimate(numeral) or len(numeral) > 1 and all(character in DIGITS for character in numeral):
            # 三四天 is rough, and 九八年 is a year.
            continue
        count = _integer(numeral, shorthand=True)
        unit = originals[0][2]
        if (unit in ("点", "时") and value % 12 == count % 12 or unit == "分钟" and count >= 60
                or unit == "年" and (value >= 1000 or len(numeral) > 1 and numeral.isdecimal())):
            # 乾隆三十年 is «1765 год», 85年 «1985 год» and 七十分钟 «час десять минут».
            continue
        if count >= 100 and unit in "次回遍趟下":
            # 一万遍 as «тысячу раз»: a great many either way.
            continue
        if any(value in _readings(other[0]) for other in re.finditer(NUMBER, source) if len(other[0]) <= 12 and other.start() != originals[0].start(1)) \
                and sum(stated == value for stated, _ in russian_numbers(translation)) < 2:
            # 寿元五百，另一个有千年: the noun may go with the other number.
            continue
        if unit.endswith("时辰"):
            # Two of our hours, though many write «час».
            if value > 2 and value not in (count, 2 * count) and value == int(value):
                return originals[0][0], f"{words} {name}"
            continue
        if count > 1 and value > 1 and value != count and value == int(value):
            return originals[0][0], f"{words} {name}"
    return None


# The order of things, their parts and groups of people: 第三 as «второй», 三分之一 as «четверть», 他们三个 as «двое».
_ORDINALS = ("перв", "втор", "трет", "четв[её]рт", "пят", "шест", "седьм", "восьм", "девят", "десят", "одиннадцат", "двенадцат", "тринадцат", "четырнадцат",
             "пятнадцат", "шестнадцат", "семнадцат", "восемнадцат", "девятнадцат", "двадцат")
_ORDINAL = re.compile(rf"(?<![\w-])(?:{'|'.join(f'({stem})' for stem in _ORDINALS)})(?:ый|ая|ое|ой|ого|ому|ом|ую|ые|ых|ым|ыми|ий|ья|ье|ьего|ьему|ьей|ьем|ью|ьи|ьих|ьим)(?![\w-])", re.IGNORECASE)
_ORDER_PHRASES = re.compile(r"перв\w+\s+(?:делом|время|очередь|взгляд\w*|попавш\w*|встречн\w*|встреч\w*)|(?:раз|один)\s+за\s+\w+|втор\w+\s+(?:половин\w*|рук\w*)", re.IGNORECASE)
# «На второй год» may be said of 第三年.
_ORDERED = re.compile(rf"第({NUMBER})(?![{''.join((*DIGITS, *UNITS))}年])|({NUMBER})(?:层?楼(?![梯房])|世纪|年级)")
_PARTS = ((re.compile("三分之一"), "трет|33", "четверт(?:ь|и|ью)|половин"), (re.compile("四分之一"), "четверт|25", "трет(?:ь|и|ью)|половин"),
          (re.compile("三分之二"), "трет|66|67", "четверт(?:ь|и|ью)|половин"), (re.compile("五分之一"), "пят|20", "четверт(?:ь|и|ью)|трет(?:ь|и|ью)|половин"), (re.compile("十分之一"), "десят|10", "четверт(?:ь|и|ью)|трет(?:ь|и|ью)|половин|пят(?:ая|ой|ую)"),
          (re.compile("(?<![一两三四五六七八九])一半|半数"), "пол|50|пят\\w*\\s+на", "трет(?:ь|и|ью)|четверт(?:ь|и|ью)"),
          (re.compile("(?<![了出])两倍"), "вдвое|дв|удв", "втрое|вчетверо|впятеро|тройн|утро"), (re.compile("(?<![了出])三倍"), "втрое|тр|утр", "вдвое|вчетверо|впятеро|двойн|удво"),
          (re.compile("翻了?一番|翻了?一倍"), "вдвое|дв|удв", "втрое|вчетверо|утро|пол"),
          (re.compile("几十(?![万亿])|数十(?![万亿])"), "десят|дцат|пол", "сотн|тысяч"), (re.compile("几百(?![万亿])|数百(?![万亿])|上百"), "сот|сто|ст[аоу]", "десятк|тысяч"),
          (re.compile("几千(?![万亿])|数千(?![万亿])|上千|成千"), "тысяч", "десятк|сотн"))
_PART_WORDS = [(here, re.compile(rf"(?<!\w)(?:{own})", re.IGNORECASE), re.compile(rf"(?<!\w)(?:{other})\w*", re.IGNORECASE)) for here, own, other in _PARTS]
_GROUP = re.compile("(?<![第一二两三四五六七八九十百千万几多])([两三四五六七])(?:个人|人(?![称民])|兄弟|姐妹|姐弟|兄妹)|[我你他她它]们([两三四五六七])个?")
_TOGETHER = {"двое": 2, "двоих": 2, "двоим": 2, "вдвоём": 2, "вдвоем": 2, "оба": 2, "обе": 2, "трое": 3, "троих": 3, "троим": 3, "втроём": 3, "втроем": 3, "четверо": 4,
             "четверых": 4, "вчетвером": 4, "пятеро": 5, "пятерых": 5, "впятером": 5, "шестеро": 6, "шестерых": 6, "вшестером": 6, "семеро": 7, "семерых": 7, "всемером": 7}
_KINSHIP = re.compile(r"(?<!\w)(два|две|двух|три|тр[её]х|четыре|четыр[её]х|пять|пяти)\s+(?:брат|сест[её]?р)\w*", re.IGNORECASE)
_KIN = {"два": 2, "две": 2, "двух": 2, "три": 3, "трех": 3, "трёх": 3, "четыре": 4, "четырех": 4, "четырёх": 4, "пять": 5, "пяти": 5}
_PAST_TENS = re.compile("([二三四五六七八九])十(?:多|来|几|出头)岁?")
_PAST = {"двадцать": 2, "тридцать": 3, "сорок": 4, "пятьдесят": 5, "шестьдесят": 6, "семьдесят": 7, "восемьдесят": 8, "девяносто": 9}
_PAST_WORDS = re.compile(rf"(?<!\w)(?:за|под|лет)\s+({'|'.join(_PAST)})(?!\w)", re.IGNORECASE)

_TENS_OVER = re.compile("(?<![一二两三四五六七八九百千万第])([二三四五六七八九])十(?:多|几|余|来)(?!年代|岁|里|斤|尺|丈|亩|两)")
_TENS = re.compile(r"(?<!\w)(?!\w+(?:надцат))(?:(десят(?:и|ью|ь))|(двадцат\w*)|(тридцат\w*)|(сорок[а]?)|(пятьдесят|пятидесят\w*|полсотни)|(шестьдесят|шестидесят\w*)|"
                   r"(семьдесят|семидесят\w*)|(восемьдесят|восьмидесят\w*)|(девяност\w*))(?!\w)", re.IGNORECASE)
_JUST_OVER = re.compile("([二三四五六七八九])十(?:多岁|出头|开外)")
_NOT_YET = re.compile("(?:快|年近|将近|不到|未满)([二三四五六七八九])十(?=岁|了|的人|[，。！])")


# The slip that 万 brings most often: ten of them are not «десять тысяч». 十万火急 and 十万大山 count nothing.
_TEN_WAN = re.compile("(?<![一二两三四五六七八九十百千万几数第])十万(?![火个大八万亿]|[一二三四五六七八九])")
_TEN_THOUSAND = re.compile(r"(?<!\w)(?:десят(?:ь|и|ью)\s+тысяч\w*|10\s?000)(?!\w)", re.IGNORECASE)


_ANNIVERSARY = re.compile(f"({NUMBER})周年")
_SILVER = re.compile(rf"(?<![{''.join((*DIGITS, *UNITS))}第几数0-9])({NUMBER})两(?:银|白银|黄金|纹银|金子)")
_LIANGS = re.compile(r"(?<!\w)лян(?:а|ов|ы)?(?!\w)", re.IGNORECASE)
# «Ему исполнилось восемь» names no years, so the number has nothing beside it to be paired by.
_AGE = re.compile(f"({NUMBER})岁")
_REACHED = re.compile(r"(?<!\w)(?:исполнил[оа]сь|стукнуло|минуло|сравнялось)\s+((?:\w+\s?){1,2})", re.IGNORECASE)


# These have a numeral and count nothing.
_SET_PHRASES = re.compile("一(?:口气|眼|下|直|起|样|定|会|路|时|边|些|点|切|般|旦)")


def _changed_order(source: str, translation: str) -> tuple[str, str] | None:
    if (many := _TEN_WAN.search(source)) and (few := _TEN_THOUSAND.search(translation)) and not re.search(r"(?<!\w)(?:ст[оа]|сот\w*|100)(?!\w)", translation, re.IGNORECASE) \
            and not re.search("(?<!十)万", source):
        return many[0], few[0]
    if len(told := _ANNIVERSARY.findall(source)) == 1 and re.search(r"(?<!\w)(?:годовщин|юбиле|\w+лети)", translation, re.IGNORECASE) \
            and len(years_written := russian_numbers(translation)) == 1 and years_written[0][0] != _integer(told[0]) and len(re.findall(NUMBER, source)) == 1:
        return f"{told[0]}周年", f"{years_written[0][0]:g}"
    if len(told := _SILVER.findall(source)) == 1 and len(liangs := list(_LIANGS.finditer(translation))) == 1 and len(re.findall("两(?=银|白银|黄金|纹银|金子)", source)) == 1 \
            and (paid := _russian_count(translation[max(0, liangs[0].start() - 120):liangs[0].start()])) is not None and paid[0] != _integer(told[0]):
        return f"{told[0]}两", f"{paid[1]} {liangs[0][0]}"
    ages, reached = _AGE.findall(source), _REACHED.findall(translation)
    if len(ages) == len(reached) == 1 and not _estimate(ages[0]) and (stated := russian_numbers(reached[0])) and stated[0][0] == int(stated[0][0]) \
            and (years := _integer(ages[0])) and stated[0][0] not in (years, years - 1) and len(re.findall(NUMBER, source)) == 1:
        return f"{ages[0]}岁", reached[0].strip()
    plain = _ORDER_PHRASES.sub(" ", translation)
    if re.search("[天日年月]之?后", source):
        # 三天后 is also «на четвёртый день».
        plain = re.sub(r"(?<!\w)на\s+\w+\s+(?:день|сутки|год|месяц)(?!\w)", " ", plain, flags=re.IGNORECASE)
    ordered, ordinals = list(_ORDERED.finditer(source)), list(_ORDINAL.finditer(plain))
    if len(ordered) == len(ordinals) == 1:
        value = _integer(ordered[0][1] or ordered[0][2])
        # 二十岁那年 is «двадцатый год» beside 第一次, which Russian says in many ways without a number.
        others = {_integer(numeral) for numeral in re.findall(NUMBER, _SET_PHRASES.sub(" ", source.replace(ordered[0][0], " ", 1)))}
        if 0 < value <= 20 and ordinals[0].lastindex != value and ordinals[0].lastindex not in others and value not in {number for number, _ in russian_numbers(plain)}:
            return ordered[0][0], ordinals[0][0]
    for here, own, other in _PART_WORDS:
        if (found := here.search(source)) and not own.search(translation) and (written := other.search(translation)):
            return found[0], written[0]
    groups = list(_GROUP.finditer(source))
    together = [(match[0], _TOGETHER[match[0].lower()]) for match in re.finditer(r"[^\W\d_]+(?!\s+сут)", translation) if match[0].lower() in _TOGETHER]
    together += [(match[0], _KIN[match[1].lower()]) for match in _KINSHIP.finditer(translation)]
    if len(groups) == len(together) == 1:
        value = _integer(groups[0][1] or groups[0][2])
        if together[0][1] != value and value not in {number for number, _ in russian_numbers(translation)}:
            return groups[0][0], together[0][0]
    if (over := _TENS_OVER.search(source)) and (tens := [match for match in _TENS.finditer(translation)]) and not re.search(r"[0-9]|десятк|десяток|дюжин", translation, re.IGNORECASE):
        # 二十多个人 as «сорок с лишним человек»; «почти тридцать» is twenty-something as well.
        said = {next(place for place, stem in enumerate(match.groups(), start=1) if stem) for match in tens}
        near = _integer(over[1]) + 1 in said
        if _integer(over[1]) not in said and not near and not re.search("[二两三四五六七八九]十", source.replace(over[0], " ", 1)):
            return over[0], tens[0][0]
    if (age := _PAST_TENS.search(source)) and (past := _PAST_WORDS.search(translation)) and _PAST[past[1].lower()] != _integer(age[1]):
        # «Под сорок» is thirty-something as well.
        if not (past[0].lower().startswith("под") and _PAST[past[1].lower()] == _integer(age[1]) + 1):
            return age[0], past[0]
    # 四十出头 as «под сорок» and 年近六十 as «за шестьдесят».
    for here, wrong in ((_JUST_OVER, r"под|почти"), (_NOT_YET, r"за|давно\s+за|больше|старше")):
        if (age := here.search(source)) and (past := re.search(rf"(?<!\w)(?:{wrong})\s+({'|'.join(_PAST)})(?!\w)", translation, re.IGNORECASE)) \
                and _PAST[past[1].lower()] == _integer(age[1]):
            return age[0], past[0]
    return None


def number_doubt(source: str, translation: str) -> str | None:
    """Why a sentence's number, time or date should be compared with the original, or None when all looks right."""
    if changed := changed_number(source, translation):
        return (f"Число «{changed[0]}» из оригинала не найдено в переводе, зато есть {changed[1]}. "
                "Сверьте с оригиналом.")
    printed = _THOUSANDS.sub("", _simplified(source))
    # One character stands for one, so a place found in the plain text is the same place in the book.
    source = plain_words(printed)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    if changed := _changed_day_part(source, translation) or _changed_month(source, translation) \
            or _changed_count(source, translation) or _changed_rank(source, translation) or _changed_order(source, translation) or clock_or_price(source, translation):
        start = source.find(changed[0])
        original = printed[start:start + len(changed[0])] if start >= 0 else changed[0]
        return f"В оригинале «{original}», а в переводе «{changed[1]}». Сверьте с оригиналом."
    if small := changed_number(source, translation, small_too=True):
        return f"Число «{small[0]}» из оригинала не найдено в переводе, зато есть {small[1]}. Сверьте с оригиналом."
    if (cold := _BELOW_ZERO.search(source)) and not _COLD.search(translation):
        return f"В оригинале температура ниже нуля («{cold[0]}»), а в переводе этого не видно. Сверьте с оригиналом."
    return None
