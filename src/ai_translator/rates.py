"""How often, and which number belongs to what: 一天三次 as «раз в три дня», 五天读完三本书 as «за три дня прочёл пять книг»."""

import re

from .numerals import NUMBER, _integer
from .sentence_numbers import _russian_count, russian_numbers

_LOOSE = "几幾数數多余餘来來近约約半"
_HOURS = (("(?:个)?(?:小时|小時|钟头|鐘頭)", "час", 1.0), ("(?:天|日)", "д[её]?н|сут", 24.0), ("(?:周|週|个?星期|个?礼拜|個?星期)", "недел", 168.0),
          ("(?:个|個)月", "месяц", 730.0), ("年", "год|лет", 8766.0), ("分(?:钟|鐘)", "минут", 1 / 60))
_PERIOD = "|".join(period for period, _, _ in _HOURS)
_TIMES = "(?:次|回|遍|趟|顿|頓|片|粒|颗)"
# 一天三次, 每两个小时换一次岗, 一周来两次; 三天后来过一次 is no rate.
_RATE = re.compile(rf"(?P<every>每)?(?:隔)?(?P<span>{NUMBER})?(?P<period>{_PERIOD})(?![后後前里內内以之])(?:都|只|要|得|能|才)?[^，。！？、；：0-9一二两三四五六七八九十百]{{0,4}}?(?P<count>{NUMBER}){_TIMES}(?!比)")
_PERIODS = [(re.compile(period), hours) for period, _, hours in _HOURS]
_WRITTEN = "|".join(f"(?P<p{place}>(?:{stems})\\w*)" for place, (_, stems, _) in enumerate(_HOURS))
_NUMBER_WORDS = r"(?:[0-9]+|[а-яё]+(?:\s+(?:пять|шесть|семь|восемь|девять|один|одну|два|две|три|четыре))?)"
_OFTEN = re.compile(rf"(?<!\w)(?:(?P<count>{_NUMBER_WORDS})\s+раза?|(?P<once>раз)|(?P<adverb>дважды|трижды|четырежды))\s+(?:в|за|на|кажд\w+)\s+(?:кажд\w+\s+)?(?:(?P<span>{_NUMBER_WORDS})\s+)?(?:{_WRITTEN})(?!\w)", re.IGNORECASE)
# «Пару раз в неделю» and «сколько раз в день».
_VAGUE = re.compile(r"(?<!\w)(?:пар[уы]|нескольк\w*|скольк\w*|мног\w*|стольк\w*|не|десятк\w*|полтор\w*)$", re.IGNORECASE)
_ADVERBS = {"дважды": 2, "трижды": 3, "четырежды": 4}


def _source_rate(source: str) -> tuple[str, float] | None:
    found = list(_RATE.finditer(source))
    if len(found) != 1 or any(sign in found[0][0] for sign in "几幾数數多余餘近约約半"):
        return None
    match = found[0]
    # 去年来过一次 and 三年来过一次: only «one» or 每 makes a rate of a year.
    if not match["every"] and match["span"] is None:
        return None
    if "过" in match[0] or "了" in match[0] or "第" in source[max(0, match.start() - 1):match.start()]:
        return None
    span, count = _integer(match["span"]) if match["span"] else 1, _integer(match["count"])
    hours = next(hours for period, hours in _PERIODS if period.fullmatch(match["period"]))
    return (match[0], count / (span * hours)) if span and count else None


def _value(words: str | None) -> float | None:
    if words is None:
        return 1.0
    numbers = russian_numbers(words)
    return numbers[0][0] if len(numbers) == 1 else None


def _written_rate(translation: str) -> tuple[str, float] | None:
    found = list(_OFTEN.finditer(translation))
    if len(found) != 1:
        return None
    match = found[0]
    count = _ADVERBS[match["adverb"].lower()] if match["adverb"] else 1.0 if match["once"] else _value(match["count"])
    # «по три раза» and «только раз»: the word before «раз» may be no number.
    words = match[0]
    if count is None and _VAGUE.search(match["count"]):
        return None
    if count is None:
        count, words = 1.0, words[re.search(r"\sраза?\s", words).start() + 1:]  # type: ignore[union-attr]
    span = _value(match["span"])
    if span is None or not span:
        return None
    hours = next(hours for place, (_, _, hours) in enumerate(_HOURS) if match[f"p{place}"])
    return words, count / (span * hours)


def changed_rate(source: str, translation: str) -> tuple[str, str] | None:
    """How often something happens in the simplified original and, otherwise, in the translation."""
    if (ours := _source_rate(source)) is None or (theirs := _written_rate(translation)) is None:
        return None
    # 一个月一次 is «раз в четыре недели», and 一天两次 «раз в двенадцать часов».
    return (ours[0], theirs[0]) if not 0.85 < ours[1] / theirs[1] < 1.18 else None


# What two numbers of one sentence may count; the words of each are never the words of another.
_COUNTED = (
    ("天(?![上下空气亮黑])", r"дн(?:я|ей)|день|суток"), ("(?:个小时|小时|个钟头)", r"час(?:а|ов)?"), ("分钟", r"минут[аыу]?"), ("个月", r"месяц(?:а|ев)?"), ("年(?!前|代|级|轻)", r"год(?:а|ов)?|лет"), ("本书|本", r"книг[аиу]?"),
    ("个女儿", r"доч\w*"), ("个儿子", r"сын\w*"), ("个孩子", r"дет\w*|реб[её]н\w*"), ("斤", r"цзин(?:я|ей|ь)?"), ("(?:块钱|元|块(?![砖石布肉糖]))", r"юан(?:ь|я|ей)"), ("个(?:男人|男的)", r"мужчин\w*"), ("个(?:女人|女的)", r"женщин\w*"),
    ("匹马|匹", r"лошад\w*|кон(?:ь|я|ей)"), ("头牛", r"коров\w*|бык\w*"), ("只羊|头羊", r"ов\w*|баран\w*|коз\w*"), ("只鸡", r"кур\w*"), ("只鸭子?", r"ут\w+"), ("把椅子", r"стул\w*"), ("张桌子", r"стол\w*"), ("间房间?|个房间", r"комнат\w*"),
    ("碗", r"(?:чаш|мис|пиал)\w+"), ("杯", r"(?:чаш|бокал|стакан|рюм)\w*"), ("瓶", r"бутыл\w+"), ("个苹果", r"яблок\w*"), ("个人|人(?![们家])", r"человек\w*|люд\w+"), ("里(?:路|地)?(?![面边头屋])", r"ли"), ("岁", r"год(?:а|ов)?|лет"),
)
_COUNTS = [(re.compile(rf"(?<![第一二两三四五六七八九十百千万0-9.{_LOOSE}])({NUMBER})(?:{unit})"), re.compile(rf"(?<!\w)(?:{noun})(?!\w)", re.IGNORECASE)) for unit, noun in _COUNTED]


def exchanged_numbers(source: str, translation: str) -> tuple[str, str] | None:
    """Two numbers of a sentence that changed the things they count."""
    ours: list[tuple[str, int]] = []
    theirs: list[tuple[str, float]] = []
    for counted, noun in _COUNTS:
        if len(found := list(counted.finditer(source))) != 1 or not (value := _integer(found[0][1])):
            continue
        written = [(stated, match[0]) for match in noun.finditer(translation)
                   if (stated := _russian_count(translation[max(0, match.start() - 60):match.start()])) is not None]
        if len(written) == 1 and not any(found[0][0] == other for other, _ in ours):
            ours.append((found[0][0], value))
            theirs.append((f"{written[0][0][1]} {written[0][1]}", written[0][0][0]))
    if len(ours) == 2 and ours[0][1] != ours[1][1] and [value for _, value in theirs] == [ours[1][1], ours[0][1]]:
        return " и ".join(text for text, _ in ours), " и ".join(text for text, _ in theirs)
    return None


def rate_doubt(source: str, translation: str) -> str | None:
    """The remark on a sentence of the simplified original."""
    if (changed := changed_rate(source, translation) or exchanged_numbers(source, translation)) is None:
        return None
    return f"В оригинале «{changed[0]}», а в переводе «{changed[1]}». Сверьте с оригиналом."
