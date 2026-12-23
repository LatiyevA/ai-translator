"""A Chinese measure that became a modern one with the same number: 十里 is five kilometres, not ten."""

import re

from .numerals import NUMBER, _integer, _simplified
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
