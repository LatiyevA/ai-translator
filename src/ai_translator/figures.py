"""The same figures in another order, and a figure that lost its sign: 力量：18，敏捷：22 as «Сила: 22, Ловкость: 18», 从三百涨到五百 as «с пятисот до трёхсот»."""

import re
import unicodedata

from .numerals import NUMBER, _integer
from .sentence_numbers import russian_numbers

_FIGURE = r"[0-9]+(?:[.,][0-9]+)?"
# 生命值：300/500 and 力量：18, a window of a game or a table.
_LABELLED = re.compile(rf"[^\W\d_]\s*[：:]\s*[+＋-]?({_FIGURE})(?![0-9]*\s*[：:/])")
_PART = re.compile(rf"(?<![0-9/.])({_FIGURE})\s*/\s*({_FIGURE})(?![0-9/])")
_CLOCK = re.compile(r"(?<![0-9])(?<![0-9][:：])([0-9]{1,2})\s*[:：]\s*([0-9]{2})(?:\s*[:：]\s*([0-9]{2}))?(?![0-9:：])")
_PERCENT = re.compile(rf"(?<![0-9.,])({_FIGURE})\s*[%％]")
_SIGNED = re.compile(rf"([+＋−–—-])\s?({_FIGURE})")
_DATES = re.compile("[年月日号]|分之")
_FROM_TO = re.compile(rf"(?:从|由)[^，。！？；,;!?]{{0,6}}?({NUMBER})[^，。！？；,;!?0-9一二两三四五六七八九十百千万]{{0,8}}(?:到|至|涨到|升到|降到|跌到|减到|增加到|变成|变为)[^，。！？；,;!?0-9一二两三四五六七八九十百千万]{{0,3}}({NUMBER})")
_FROM_TO_SAID = re.compile(r"(?<!\w)(?:с|со|от|из)\s+((?:[а-яё0-9]+[\s\u00a0]+){1,6}?)(?:до|к|по|на)\s+((?:[а-яё0-9]+[\s\u00a0,.]*){1,4})", re.IGNORECASE)
_SCORE = re.compile(rf"(?<![分百])({NUMBER})\s*(?:比|[：:])\s*({NUMBER})(?![0-9：:例])")
_SCORE_SAID = re.compile(r"(?<![\w:])([а-яё]+|[0-9]+)\s*(?:[—–:-]|\s(?:на|против)\s)\s*([а-яё]+|[0-9]+)(?![\w:])", re.IGNORECASE)
_MATCH = re.compile("比分|战平|领先|落后|大胜|险胜|比赛|进球|赔率")
# What is measured, and how Russian names it before or after the number.
_SIZES = (("长(?:度|约|达)?", "длин|дли"), ("宽(?:度|约|达)?", "ширин|шире"), ("高(?:度|约|达)?", "высот|вышин|рост"), ("深(?:度|约|达)?", "глубин"), ("厚(?:度|约|达)?", "толщин"))
_SIZE_OF = {name: re.compile(rf"(?:{name})({NUMBER})[米尺丈寸厘公里]") for name, _ in _SIZES}
# What was spent and what came back.
_DEALS = ((re.compile(rf"(?:花|投|用|买进|买来|本钱)(?:了|入了?|去)?({NUMBER})"), "потрат|истрат|влож|купил|заплат|отда|затрат"),
          (re.compile(rf"(?:赚|挣|卖|收)(?:了|回了?|到|出了?)?({NUMBER})"), "зараб|выруч|прода|получ|прибыл|верну"))
# 他排第五，我排第三: each person has a number of their own.
_PERSONS = ((re.compile("我(?!们)"), "я|меня|мне|мой|моя|мо[её]"), (re.compile("你(?!们)"), "ты|тебя|тебе|твой|твоя|тво[её]"), (re.compile("他(?!们)"), "он|его|ему|него|нему"), (re.compile("她(?!们)"), "она|е[её]|ей|не[её]|ней"),
            (re.compile("哥哥|姐姐|大哥"), r"старш\w+"), (re.compile("弟弟|妹妹"), r"младш\w+"), (re.compile("丈夫"), r"муж\w{0,3}"), (re.compile("妻子"), r"жен[аыеу]"))
_ONE_NUMBER = re.compile(rf"(?<![一二三四五六七八九十0-9])第?({NUMBER})")
_DAY = re.compile(r"([0-9]{1,2})月([0-9]{1,2})[日号]?")
_MONTHS = "январ|феврал|март|апрел|ма[яй]|июн|июл|август|сентябр|октябр|ноябр|декабр"
_DAY_SAID = re.compile(rf"([0-9]{{1,2}})\s+({_MONTHS})", re.IGNORECASE)
_VOLUME = re.compile(rf"第({NUMBER})[卷部][^第]{{0,12}}第({NUMBER})[章回节]")
_VOLUME_SAID = re.compile(r"(?<!\w)(?:том|книга|часть)\s+№?\s*(\w+)[^0-9]{0,40}?глава\s+№?\s*(\w+)", re.IGNORECASE)


def _one(text: str) -> float | None:
    numbers = russian_numbers(text)
    return numbers[0][0] if len(numbers) == 1 else None


def _turned(ours: tuple[float | None, float | None], theirs: tuple[float | None, float | None]) -> bool:
    return None not in ours and ours[0] != ours[1] and theirs == (ours[1], ours[0])


def _size(text: str, stems: str) -> float | None:
    """The number beside the name of a size: «длина три метра» and «три метра в длину»."""
    for clause in re.split(r"[,;.]| и | а ", text):
        if re.search(rf"(?<!\w)(?:{stems})", clause, re.IGNORECASE):
            return _one(clause)
    return None


def figures_doubt(source: str, translation: str) -> str | None:
    """What of the figures of the simplified original stands otherwise in the translation."""
    plain, written = unicodedata.normalize("NFKC", source), unicodedata.normalize("NFKC", translation)
    if (changed := _figures(plain, written) or _words(plain, written)) is None:
        return None
    return f"В оригинале «{changed[0]}», а в переводе «{changed[1]}». Сверьте с оригиналом."


def _figures(source: str, translation: str) -> tuple[str, str] | None:
    if not re.search("[0-9]", source):
        return None
    ours, theirs = _LABELLED.findall(source), _LABELLED.findall(translation)
    if len(ours) == len(theirs) > 1 and ours != theirs and sorted(ours) == sorted(theirs) and not _DATES.search(source):
        place = next(number for number, pair in enumerate(zip(ours, theirs)) if pair[0] != pair[1])
        first, second = list(_LABELLED.finditer(source))[place], list(_LABELLED.finditer(translation))[place]
        return _label(source, first), _label(translation, second)
    parts, said = _PART.findall(source), _PART.findall(translation)
    if len(parts) == len(said) == 1 and parts[0][0] != parts[0][1] and said[0] == parts[0][::-1]:
        return "/".join(parts[0]), "/".join(said[0])
    clocks, told = _CLOCK.findall(source), _CLOCK.findall(translation)
    if len(clocks) == len(told) == 1 and clocks[0][1:] != told[0][1:] and not re.search("[点晚早比]|[上下]午|时(?![间长])", source):
        return ":".join(filter(None, clocks[0])), ":".join(filter(None, told[0]))
    shares, given = _PERCENT.findall(source), _PERCENT.findall(translation)
    if len(shares) == len(given) == 1 and float(shares[0].replace(",", ".")) != float(given[0].replace(",", ".")) and "折" not in source:
        return f"{shares[0]}%", f"{given[0]}%"
    signs, signed = _SIGNED.findall(source), _SIGNED.findall(translation)
    if len(signs) == len(signed) == 1 and signs[0][1] == signed[0][1] and (signs[0][0] == "+") != (signed[0][0] == "+") and "+" in (signs[0][0], signed[0][0]) \
            and re.search(rf"[+-]\s?{re.escape(signs[0][1])}", source):
        return "".join(signs[0]), "".join(signed[0])
    return None


def _label(text: str, found: re.Match[str]) -> str:
    start = found.start()
    while start and (text[start - 1].isalnum() or text[start - 1] == " " and found.start() - start < 20 and text[start - 2:start - 1].isalpha()):
        start -= 1
    return text[start:found.end()].strip()


def _by_person(source: str, translation: str) -> tuple[str, str] | None:
    clauses = [part for part in re.split("[，。；！？,;!?]", source) if part.strip()]
    for first, second in zip(clauses, clauses[1:], strict=False):
        who = [[(found[0], ru) for here, ru in _PERSONS if (found := here.search(clause))] for clause in (first, second)]
        numbers = [_ONE_NUMBER.findall(clause) for clause in (first, second)]
        if any(len(one) != 1 for one in (*who, *numbers)) or who[0] == who[1]:
            continue
        said = []
        for (_, ru), in who:
            parts = [part for part in re.split(r"[,;.!?]|(?<!\w)(?:а|и|но)(?!\w)", translation) if re.search(rf"(?<!\w)(?:{ru})(?!\w)", part, re.IGNORECASE)]
            said.append(_one(parts[0]) if len(parts) == 1 else None)
        if _turned((_integer(numbers[0][0]), _integer(numbers[1][0])), (said[0], said[1])):
            return f"{first}，{second}", translation.strip()[:60]
    return None


def _words(source: str, translation: str) -> tuple[str, str] | None:
    if len(spans := list(_FROM_TO.finditer(source))) == 1 and len(said := list(_FROM_TO_SAID.finditer(translation))) == 1:
        if _turned((_integer(spans[0][1]), _integer(spans[0][2])), (_one(said[0][1]), _one(said[0][2]))):
            return spans[0][0], said[0][0].strip(" ,.")
    if _MATCH.search(source) and len(scores := list(_SCORE.finditer(source))) == 1 and len(told := list(_SCORE_SAID.finditer(translation))) == 1:
        if _turned((_integer(scores[0][1]), _integer(scores[0][2])), (_one(told[0][1]), _one(told[0][2]))):
            return scores[0][0], told[0][0]
    if (persons := _by_person(source, translation)) is not None:
        return persons
    days, said_days = _DAY.findall(source), [(str(1 + next(number for number, stem in enumerate(_MONTHS.split("|")) if re.match(stem, month, re.IGNORECASE))), day) for day, month in _DAY_SAID.findall(translation)]
    if len(days) == len(said_days) == 2 and days[0] != days[1] and [(month.lstrip("0"), day.lstrip("0")) for month, day in days[::-1]] == [(month, day.lstrip("0")) for month, day in said_days] and re.search("[到至—~-]", source):
        return "—".join(".".join(day) for day in days), "—".join(".".join(day) for day in said_days)
    if (volume := _VOLUME.search(source)) and (named := _VOLUME_SAID.search(translation)) and _turned((_integer(volume[1]), _integer(volume[2])), (_one(named[1]), _one(named[2]))):
        return volume[0], named[0]
    sizes = [(found[0], _integer(found[1]), stems) for name, stems in _SIZES if (found := _SIZE_OF[name].search(source))]
    if len(sizes) == 2 and _turned((sizes[0][1], sizes[1][1]), (_size(translation, sizes[0][2]), _size(translation, sizes[1][2]))):
        return f"{sizes[0][0]}…{sizes[1][0]}", translation.strip()[:60]
    deals = [(found[0], _integer(found[1]), stems) for here, stems in _DEALS if (found := here.search(source))]
    if len(deals) == 2 and _turned((deals[0][1], deals[1][1]), (_size(translation, deals[0][2]), _size(translation, deals[1][2]))):
        return f"{deals[0][0]}…{deals[1][0]}", translation.strip()[:60]
    return None
