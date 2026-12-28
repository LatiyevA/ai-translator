"""A Chinese measure that became a modern one with the same number: 十里 is five kilometres, not ten."""

import re

from .numerals import DIGITS, NUMBER, UNITS, _integer, _simplified
from .sentence_numbers import russian_numbers

# The Chinese unit → how much one is, the name of the modern unit and its forms in Russian.
_UNITS = {
    "里": (0.5, "км", r"километр\w*|км"),
    "斤": (0.5, "кг", r"килограмм\w*|кило|кг"),
    "丈": (10 / 3, "м", r"метр(?:а|ов|ах|ам|ами)?|м"),
    "尺": (1 / 3, "м", r"метр(?:а|ов|ах|ам|ами)?|м"),
    "寸": (10 / 3, "см", r"сантиметр\w*|см"),
    "亩": (1 / 15, "га", r"гектар\w*|га"),
    "时辰": (2, "ч", r"час(?:а|ов|ам|ами|ах)?"),
}
_WRITTEN = {unit: re.compile(rf"(?<!\w)(?:{forms})(?!\w)", re.IGNORECASE) for unit, (_, _, forms) in _UNITS.items()}
# 三里屯 and 九里香 are names, 公里 has its own character before the unit, 里面 is «inside».
_MEASURED = re.compile(rf"(?<!第)({NUMBER})(?:个|個)?({'|'.join(sorted(_UNITS, key=len, reverse=True))})(?![屯香面头邊边铺堡坡河桥村镇])")
_HALF_WATCH = re.compile("半(?:个|個)?时辰")
_HALF_HOUR = re.compile(r"(?<!\w)получас\w*|(?<!\w)полчаса(?!\w)", re.IGNORECASE)
_ONE_HOUR = re.compile(r"(?<!\w)(?:один|целый|через|за|около|спустя|прош[её]л|больше|примерно|почти|течение|где-то)\s+час[а]?(?!\w)", re.IGNORECASE)
# «За тысячу километров» for 千里之外 says «far away», not how far.
_FAR = frozenset((100, 1000, 10_000, 100_000, 108_000, 90_000))
_WORDS_BEFORE = re.compile(r"[\w.,]+(?:[ \u00a0\u202f-][\w.,]+)*[ \u00a0\u202f]*$")
_LONGEST_NUMBER = 5


# The same units under their own names, 三十斤 as «триста цзиней».
_OWN = {"里": r"ли", "斤": r"цзин(?:ь|я|ей|ю|ям|ями|ях|ем)?", "丈": r"чжан\w{0,3}", "尺": r"чи", "寸": r"цун\w{0,3}|вершк\w*", "亩": r"му", "两": r"лян\w{0,3}|унци\w", "时辰": r"шичэн\w{0,3}"}
_NAMED = {unit: re.compile(rf"(?<!\w)(?:{forms})(?!\w)", re.IGNORECASE) for unit, forms in _OWN.items()}
# 两三斤 is «two or three», 几十斤 has no number, and 三斤半 is more than three.
_EXACT = re.compile(rf"(?<![第几數数.0-9零〇一二两三四五六七八九十百千万])({NUMBER})(?:个|個)?({'|'.join(sorted(_OWN, key=len, reverse=True))})(?![屯香面头邊边铺堡坡河桥村镇半多来余餘把几来一二两三四五六七八九十个人天口步句件只次])")
_TWO_IN_ONE = re.compile("[二两三四五六七八九][二两三四五六七八九](?![百千万])|[多余来几]")


def _number_before(text: str) -> tuple[float, str] | None:
    """The number that ends right at the end of the text, with its words."""
    match = _WORDS_BEFORE.search(text)
    if match is None:
        return None
    found = None
    words = match[0].split()
    for amount in range(1, min(len(words), _LONGEST_NUMBER) + 1):
        if not russian_numbers(words[-amount]):
            break
        phrase = " ".join(words[-amount:])
        if len(numbers := russian_numbers(phrase)) != 1:
            break
        found = numbers[0][0], phrase
    return found


def _amount(value: float) -> str:
    return f"{round(value, 1 if value < 10 else None):g}".replace(".", ",")


def measure_doubt(source: str, translation: str) -> str | None:
    """Why a measure should be compared with the original, or None when all looks right."""
    source = _simplified(source)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    for match in _MEASURED.finditer(source):
        value, unit = _integer(match[1]), match[2]
        if value in _FAR or value <= 0:
            continue
        size, name, _ = _UNITS[unit]
        # The same number with a clock or a modern unit elsewhere in the paragraph may be what the text renders.
        if re.search(rf"{match[1]}(?:个)?(?:点|小时|钟头|公里|公斤|千克|米|厘米|公顷)", source):
            continue
        written = None
        for place in _WRITTEN[unit].finditer(translation):
            number = _number_before(translation[:place.start()])
            if number is not None and number[0] == value:
                written = f"{number[1]} {place[0]}"
        if written is None and unit == "时辰" and value == 1 and not _HALF_WATCH.search(source) \
                and (hour := _ONE_HOUR.search(translation)) is not None:
            written = hour[0].lower()
        if written is not None:
            return f"В оригинале {match[0]}, это около {_amount(value * size)} {name}, а в переводе «{written}»."
    if _HALF_WATCH.search(source) and (half := _HALF_HOUR.search(translation)) is not None and "半小时" not in source \
            and "半个小时" not in source:
        return f"В оригинале 半个时辰, это около часа, а в переводе «{half[0].lower()}»."
    return None


_NUMERALS = "".join((*DIGITS, *UNITS))
# Units of one kind: how the original and the translation write each.
_KINDS = [[(re.compile(rf"(?<![第0-9.{_NUMERALS}])({NUMBER})多?(?:{unit})"), re.compile(unit), re.compile(rf"(?<!\w)(?:{forms})(?!\w)", re.IGNORECASE)) for unit, forms in kind] for kind in (
    (("秒钟?", r"секунд\w*|сек|миг\w*|мгновен\w*"), ("分钟", r"минут\w*|мин"), ("个?小时|个?钟头", r"час\w*|\w*часов\w*"),
     ("天(?![上下空地才堂宫王神外])", r"день|дн\w+|сут\w+|\w*дневн\w*"), ("个?星期(?![一二三四五六日天])|个?礼拜(?![一二三四五六日天])|周(?![一二三四五六日年岁])", r"недел\w*|\w*недельн\w*"),
     ("个月", r"месяц\w*|\w*месячн\w*"), ("年(?![级代轮纪底初月])", r"год\w*|лет|\w*лети\w*|\w*летн\w*|зим\w*|весен|весн\w*")),
    (("元(?![宝素月旦年帅首婴气神老朝代])|块钱", r"юан\w*|куа[йе]\w*"), ("美元|美金|美刀", r"доллар\w*|бакс\w*"), ("日元", r"[ий]ен\w*"), ("欧元", r"евро"),
     ("英镑", r"фунт\w*"), ("韩元", r"вон\w?"), ("卢布", r"рубл\w*")),
    (("公里|千米", r"километр\w*|км"), ("米(?![饭粒粥色黄白面线糠])", r"метр\w*|м"), ("厘米|公分", r"сантиметр\w*|см"), ("毫米", r"миллиметр\w*|мм")),
    (("公斤|千克", r"кило\w*|кг"), ("克(?![拉制服隆己星里莱莫])", r"грамм\w*|г|гр"), ("吨", r"тонн\w*|т")),
)]
_SINGLE = re.compile(r"(?<!\w)(?:на|через|за|спустя|цел(?:ую|ый)|вс[юе]|весь|около)\s+(секунду|минуту|час|часа|день|неделю|месяц|год|года)(?!\w)", re.IGNORECASE)
# 第三章 as «Том 3».
_DIVISION = re.compile(rf"^\s*第{NUMBER}([章卷])")
_DIVISIONS = {"章": ("глав", r"том|книга|часть"), "卷": ("том|книг|част|свит|цзюан|раздел", r"глава")}


def changed_measure(source: str, translation: str) -> str | None:
    """三十斤 as «триста цзиней», and 十里 as «двадцать километров»: the unit is right, or a modern one, and the number is another."""
    source = _simplified(source)
    if len(source) > 400 or len(translation) > 2000 or len(found := list(_EXACT.finditer(source))) != 1 or _TWO_IN_ONE.search(found[0][1]):
        return None
    match, unit = found[0], found[0][2]
    value = _integer(match[1])
    # 里里外外, 两两: the character has to be a unit once and nothing else.
    if value in _FAR or value <= 0 or source.count(unit) != 1:
        return None
    named = [number for place in _NAMED[unit].finditer(translation) if (number := _number_before(translation[:place.start()])) is not None]
    if len(named) == 1 and named[0][0] != value and len(_NAMED[unit].findall(translation)) == 1:
        return f"В оригинале {match[0]}, а в переводе «{named[0][1]} {next(_NAMED[unit].finditer(translation))[0]}»."
    if unit not in _UNITS or _NAMED[unit].search(translation) or unit == "时辰" or len(places := list(_WRITTEN[unit].finditer(translation))) != 1 \
            or re.search("公里|千米|公斤|千克|米|公顷", source) or (number := _number_before(translation[:places[0].start()])) is None:
        return None
    right = value * _UNITS[unit][0]
    if not right / 1.7 <= number[0] <= right * 1.7:
        return f"В оригинале {match[0]}, это около {_amount(right)} {_UNITS[unit][1]}, а в переводе «{number[1]} {places[0][0]}»."
    return None


def unit_doubt(source: str, translation: str) -> str | None:
    """三天 as «три недели», 三十元 as «тридцать долларов»: the number stayed and the unit is another one."""
    source = _simplified(source)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    if (division := _DIVISION.search(source)) is not None and source.count("第") == 1:
        right, wrong = _DIVISIONS[division[1]]
        if not re.search(rf"(?<!\w)(?:{right})", translation, re.IGNORECASE) \
                and (named := re.search(rf"^\W*(?:\w+\s+)?({wrong})(?!\w)", translation, re.IGNORECASE)) is not None:
            return f"В оригинале {division[0].strip()}, а в переводе «{named[1].lower()}»."
    for kind in _KINDS:
        for measured, unit, own in kind:
            if (match := measured.search(source)) is None or (value := _integer(match[1])) <= 0 or own.search(translation):
                continue
            for _, other, written in kind:
                if other is unit or other.search(source[:match.start()] + source[match.end():]):
                    continue
                for place in written.finditer(translation):
                    number = _number_before(translation[:place.start()])
                    if number is not None and number[0] == value:
                        return f"В оригинале {match[0]}, а в переводе «{number[1]} {place[0]}»."
            # «Опоздал на минуту»: one of anything needs no number.
            if match[1] == "一" and "有一" not in source and (single := _SINGLE.search(translation)) is not None and not own.search(translation) \
                    and any(other is not unit and written.fullmatch(single[1]) and not other.search(source) for _, other, written in kind):
                return f"В оригинале {match[0]}, а в переводе «{single[0].lower()}»."
    return None
