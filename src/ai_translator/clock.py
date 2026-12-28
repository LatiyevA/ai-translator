"""Clock times, discounts and limits, which each language counts in its own way: 八点半 is «половина девятого»."""

import re

from .numerals import NUMBER, _integer

_HOURS = ("перв", "втор", "треть", "четв[её]рт", "пят", "шест", "седьм", "восьм", "девят", "десят", "одиннадцат", "двенадцат")
_NAMES = ("час", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять", "десять", "одиннадцать", "двенадцать")
_PAST = {"пять": 5, "десять": 10, "двадцать": 20, "двадцать пять": 25}
_BEFORE = {"четверти": 15, "пяти": 5, "десяти": 10, "двадцати": 20, "двадцати пяти": 25}

_CHINESE = re.compile(rf"(?:差({NUMBER}分|一刻)(?:钟)?(?:到|就)?({NUMBER})点(?!半|{NUMBER}|一刻|三刻)|({NUMBER})点(?:钟)?(半|[一三]刻|{NUMBER}分)|({NUMBER})点(?:钟)?差({NUMBER}分|一刻))")
_NTH = "|".join(f"({stem})(?:ого|его)" for stem in _HOURS)
_HALF = re.compile(rf"(?<!\w)(?:пол|половин[ауе]\s+)(?:{_NTH})(?!\w)", re.IGNORECASE)
_QUARTER = re.compile(rf"(?<!\w)четверть\s+(?:{_NTH})(?!\w)", re.IGNORECASE)
_MINUTES = re.compile(rf"(?<!\w)(двадцать\s+пять|{'|'.join(_PAST)})\s+минут\s+(?:{_NTH})(?!\w)", re.IGNORECASE)
_WITHOUT = re.compile(rf"(?<!\w)без\s+(двадцати\s+пяти|{'|'.join(_BEFORE)})(?:\s+минут)?\s+({'|'.join(_NAMES)})(?!\w)", re.IGNORECASE)


def _stated(text: str) -> list[tuple[int, str]]:
    """The times that the words tell, in minutes of half a day."""
    times = []
    for pattern, minutes in ((_HALF, 30), (_QUARTER, 15)):
        times += [(((match.lastindex or 1) - 1) * 60 + minutes, match[0]) for match in pattern.finditer(text)]
    times += [(((match.lastindex or 2) - 2) * 60 + _PAST[" ".join(match[1].lower().split())], match[0]) for match in _MINUTES.finditer(text)]
    times += [(_NAMES.index(match[2].lower()) * 60 + 60 - _BEFORE[" ".join(match[1].lower().split())], match[0]) for match in _WITHOUT.finditer(text)]
    return [(time % 720, words.lower()) for time, words in times]


def without_clock(translation: str) -> tuple[str, set[float]]:
    """The text without «без двадцати восемь», which adds up to 28, and the numbers that the original may name for it."""
    known: set[float] = set()

    def named(match: re.Match[str]) -> str:
        hour, before = _NAMES.index(match[2].lower()) + 1, _BEFORE[" ".join(match[1].lower().split())]
        known.update((hour, before, hour - 1 or 12, 60 - before))
        return " "
    return _WITHOUT.sub(named, translation), known


def _changed_time(source: str, translation: str) -> tuple[str, str] | None:
    printed, stated = list(_CHINESE.finditer(source)), _stated(translation)
    if len(printed) != 1 or len(stated) != 1:
        return None
    found = printed[0]
    early, whole, hour, past, other, less = found.groups()

    def minutes(text: str) -> int:
        return {"半": 30, "一刻": 15, "三刻": 45}.get(text) or _integer(text.rstrip("分"))
    time = (_integer(whole or hour or other) * 60 + (minutes(past) if past else -minutes(early or less))) % 720
    # A minute or two is rounded by anyone.
    if min(abs(time - stated[0][0]), 720 - abs(time - stated[0][0])) <= 5:
        return None
    return found[0], stated[0][1]


_DISCOUNT = re.compile("(?<![一二两三四五六七八九])([一二三四五六七八九])折(?![磨断断扣腾返])")
_TENS = ("десят", "двадцат", "тридцат", "сорок", "пят(?:ь|и)десят", "шест(?:ь|и)десят", "сем(?:ь|и)десят", "восем(?:ь|и)десят|восьмидесят", "девяност")


def _changed_discount(source: str, translation: str) -> tuple[str, str] | None:
    """八折 leaves eight tenths of the price: the discount is twenty per cent and not eighty."""
    if len(found := list(_DISCOUNT.finditer(source))) != 1 or not re.search("[打价價便买買卖賣元块]|优惠|衣|商", source):
        return None
    left = "一二三四五六七八九".index(found[0][1]) + 1
    written = re.search(rf"скидк\w*\s+(?:в|на|до)?\s*(?:({left}0)\s*%|(?:{_TENS[left - 1]})\w*\s+процент\w*|({left}|{('один', 'дв', 'тр', 'четыр', 'пят', 'шест', 'сем', 'вос', 'девят')[left - 1]}\w*)\s+процент\w*)", translation, re.IGNORECASE)
    return (found[0][0], " ".join(written[0].lower().split())) if written is not None and left != 5 or written is not None and written[2] else None


def clock_or_price(source: str, translation: str) -> tuple[str, str] | None:
    return _changed_time(source, translation) or _changed_discount(source, translation)
