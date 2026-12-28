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
# 晚上八点 as «восемь утра». The parts of the day that a Russian may name for each.
_CLOCK = re.compile(rf"(上午|早上|早晨|清晨|凌晨|中午|下午|傍晚|晚上|夜里|深夜|半夜)(?:的|将近|大约|大概)?{NUMBER}点")
_PARTS_OF_DAY = {"上午": "утра дня", "早上": "утра", "早晨": "утра", "清晨": "утра", "凌晨": "ночи утра", "中午": "дня утра", "下午": "дня вечера",
                 "傍晚": "вечера дня", "晚上": "вечера ночи", "夜里": "ночи вечера утра", "深夜": "ночи вечера утра", "半夜": "ночи утра вечера"}
_HOUR_OF = re.compile(r"(?<!\w)([\w:.]+(?:\s+час(?:а|ов|ам|ах)?)?(?:\s+[\w-]+\s+минут\w*)?)\s+(утра|дня|вечера|ночи)(?!\w)", re.IGNORECASE)

# 第三章 as «Том 3».
_DIVISION = re.compile(rf"^\s*第{NUMBER}([章卷])")
_DIVISIONS = {"章": ("глав", r"том|книга|часть"), "卷": ("том|книг|част|свит|цзюан|раздел", r"глава")}


def unit_doubt(source: str, translation: str) -> str | None:
    """三天 as «три недели», 三十元 as «тридцать долларов»: the number stayed and the unit is another one."""
    source = _simplified(source)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    clocks, hours = _CLOCK.findall(source), _HOUR_OF.findall(translation)
    if len(clocks) == 1 and len(hours) == 1 and (russian_numbers(hours[0][0]) or "час" in hours[0][0].lower()) \
            and hours[0][1].lower() not in _PARTS_OF_DAY[clocks[0]].split():
        return f"В оригинале {clocks[0]}, а в переводе «{hours[0][0]} {hours[0][1]}»."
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
    return None
