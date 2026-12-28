"""More or less than a number: 三十多岁 as «нет и тридцати», 十岁以下 as «старше десяти»."""

import re

from .numerals import NUMBER, _integer
from .sentence_numbers import russian_numbers

_UNIT = "(?:[个個米岁歲年里斤尺丈寸元块塊点點天人]|公里|公斤|分钟|小时|个月)?"
# The original says that there is more, less or exactly so much.
_OVER = (re.compile(rf"(?<![第几{NUMBER[1:-2]}])({NUMBER}){_UNIT}(?:多(?!少|半)|出头|开外|有余)"), re.compile(rf"(?:不止|不只|超过|多于|高于|大于)(?:了)?({NUMBER})(?!分)"), re.compile(rf"({NUMBER}){_UNIT}(?:以上|之上)"))
_UNDER = (re.compile(rf"(?:不到|将近|接近|未满|不满|少于|低于|小于)(?:了)?({NUMBER})(?!分)"), re.compile(rf"({NUMBER}){_UNIT}(?:以下|之下|以内|之内)"), re.compile(rf"快({NUMBER})(?=岁)"))
_EXACT = (re.compile(rf"(?:正好|刚好|恰好|整整|不多不少)({NUMBER})"),)
# The words before the number that say the same in Russian, and those behind it.
_MORE = r"не\s+(?:меньше|менее|моложе|младше|ниже|дешевле)|свыше|(?<!\bне )(?:больше|более|старше|выше|дороже|тяжелее|длиннее|дольше)"
_LESS = r"не\s+(?:больше|более|старше|выше|дороже|дольше)|(?<!\bне )(?:меньше|менее|моложе|младше|ниже|дешевле)|почти|без\s+малого|нет\s+и"
_WORDS = re.compile(rf"(?<!\w)(?:(?P<more>{_MORE})|(?P<less>{_LESS}))\s+(?:чем\s+)?(?:(?:на|в|до|за|из)\s+)?(?P<number>[\w,.]+(?:[ \u00a0][\w,.]+){{0,3}})", re.IGNORECASE)
_BEYOND = re.compile(r"(?<!\w)за\s+(?P<number>двадцать|тридцать|сорок|пятьдесят|шестьдесят|семьдесят|восемьдесят|девяносто)(?!\s+(?:лет|год|дн|сут|мин|сек|час|шаг|юан|рубл|\w+ь\s)|\w)", re.IGNORECASE)
_NEGLIGIBLE = re.compile(r"(?<!\w)(?:примерно|около|приблизительно|порядка|где-то|с\s+(?:лишним|небольшим|хвостиком|чем-то)|от\s)(?!\w)?", re.IGNORECASE)


def _said(translation: str, value: int) -> set[tuple[str, str]]:
    """How the translation limits this number: («more» or «less», the words)."""
    found: set[tuple[str, str]] = set()
    for match in _WORDS.finditer(translation):
        words = match["number"].split()
        # The longest run of words that is one number: «больше ста двадцати человек».
        for amount in range(len(words), 0, -1):
            numbers = russian_numbers(" ".join(words[:amount]))
            if len(numbers) == 1 and russian_numbers(words[0]):
                if numbers[0][0] == value:
                    found.add(("more" if match["more"] else "less", " ".join(match[0].split()[:len(match[0].split()) - len(words) + amount])))
                break
    return found


def changed_limit(source: str, translation: str) -> tuple[str, str] | None:
    """The limit of the simplified ``source`` and the contrary words of the translation."""
    limits = [(kind, match) for kind, patterns in (("more", _OVER), ("less", _UNDER), ("exact", _EXACT)) for pattern in patterns for match in pattern.finditer(source)]
    if len(limits) != 1 or _NEGLIGIBLE.search(translation):
        return None
    kind, match = limits[0]
    if (value := _integer(match[1])) < 3 or source.count(match[1]) != 1:
        return None
    said = _said(translation, value)
    if "岁" in source and value % 10 == 0 and (beyond := _BEYOND.search(translation)) is not None and russian_numbers(beyond["number"])[0][0] == value:
        said.add(("more", beyond[0]))
    if len({side for side, _ in said}) != 1 or (written := next(iter(said)))[0] == kind:
        return None
    # «Больше десяти» is as good as 至少十, and «не меньше» leaves the number itself in.
    unit = re.match("[个個米岁歲年里斤尺元块人天]?", source[match.end():])
    return match[0] + (unit[0] if unit else ""), written[1].lower().strip(" .,")
