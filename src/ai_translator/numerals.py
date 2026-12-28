"""Recognize standalone Chinese numbers, list markers, ordinals, percentages, ranges, dates and times."""

import re
import unicodedata
from collections.abc import Iterable, Iterator
from functools import lru_cache
from typing import Generic, TypeVar

DIGITS = {
    **{character: str(index) for index, character in enumerate("零一二三四五六七八九")},
    **{character: str(index) for index, character in enumerate("〇壹贰叁肆伍陆柒捌玖")},
    "两": "2",
}
UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000,
         "万": 10000, "亿": 100000000}
# 廿 · 卅 · 卌: old single characters for twenty, thirty and forty, still common in dates such as 廿五日.
TENS = {"廿": "二十", "卅": "三十", "卌": "四十"}
TRAILING_PUNCTUATION = "。.!?"
NUMBER = rf"[0-9{''.join(DIGITS)}{''.join(UNITS)}{''.join(TENS)}]+"
PERIODS = {"凌晨": "night", "半夜": "late", "夜里": "late", "早上": "", "早晨": "", "清晨": "", "上午": "",
           "中午": "noon", "下午": "pm", "傍晚": "pm", "晚上": "evening"}
DATE_TIME = re.compile(
    rf"(?:(?P<year>{NUMBER})年)?(?:(?P<month>{NUMBER})月)?(?:(?P<day>{NUMBER})[日号])?"
    rf"(?:(?P<period>{'|'.join(PERIODS)})?(?P<hour>{NUMBER})(?:点钟?|时)"
    rf"(?:(?P<quarter>[一二三1-3])刻|(?P<minute>{NUMBER})分?|(?P<half>半)|整)?(?:(?P<second>{NUMBER})秒)?)?"
)
# 第三章 · 第二回 · 第一: an ordinal stands alone as its number.
ORDINAL = re.compile(rf"第(?P<number>{NUMBER})[章节回卷部集篇页课幕场条名次天个]?")
# 一、 · （二） · (3) · 4. — list and heading markers.
MARKER = re.compile(rf"(?:(?P<number>{NUMBER})[、:：]|[（(](?P<bracketed>{NUMBER})[）)]|(?P<plain>[0-9]+)[、)])")
PERCENT = re.compile(rf"百分之(?P<whole>{NUMBER})(?:点(?P<fraction>[0-9{''.join(DIGITS)}]+))?")
RANGE = re.compile(rf"(?P<first>{NUMBER})(?:到|至|~|-|—|–)(?P<last>{NUMBER})")
ENUMERATION = re.compile(rf"{NUMBER}(?:[、,，和与及]{NUMBER})+")
# 三十五点六 is 35,6. The same text also reads as a time (35 past), which the date check still accepts.
DECIMAL = re.compile(rf"(?P<whole>{NUMBER})点(?P<fraction>[0-9{''.join(DIGITS)}]+)")
# 三十八度五 is 38,5 and 一米七五 is 1,75: the digits after the unit are its fraction.
MEASURE = re.compile(rf"(?P<whole>{NUMBER})[米块塊元度](?P<fraction>[0-9{''.join(DIGITS)}]{{1,2}})")
# 三分之一 is 1/3: the denominator comes first.
FRACTION = re.compile(rf"(?P<denominator>{NUMBER})分之(?P<numerator>{NUMBER})")
# Han characters a numeric block may contain. A block with other Han words needs words in translation.
NUMERIC_HAN = set(DIGITS) | set(UNITS) | set(TENS) | set("年月日号点时分秒半刻钟第章节回卷部集篇页课幕场条名次天个百之到至和与及") | {
    character for period in PERIODS for character in period}


def _integer(text: str, *, shorthand: bool = False) -> int:
    text = "".join(TENS.get(character, character) for character in text)
    if len(text) > 1 and text[-1] == "两" and text[-2] in UNITS:
        # After a unit, 两 is the tael, not a digit: 五百两 is «500 лянов» and 十两 «10 лянов».
        text = text[:-1]
    if not any(character in UNITS for character in text):
        return int("".join(DIGITS.get(character, character) for character in text))
    result = group = 0
    digit = None
    for character in text:
        if character not in UNITS:
            number = int(DIGITS.get(character, character))
            digit = (digit or 0) * 10 + number
            continue
        unit = UNITS[character]
        if unit < 10000:
            group += (1 if digit is None else digit) * unit
        elif unit == 10000:
            group = (group + (digit or 0) or 1) * unit
        else:
            result += (group + (digit or 0) or 1) * unit
            group = 0
        digit = None
    if (shorthand and digit is not None and len(text) > 1 and text[-1] in DIGITS and text[-1] not in "零〇"
            and UNITS.get(text[-2], 0) >= 100):
        # Spoken shorthand: 一百二 is 120 and 两万五 is 25 000.
        digit *= UNITS[text[-2]] // 10
    return result + group + (digit or 0)


# Books in Traditional characters write the same numerals and markers: 兩點 is 两点, 夜裡十一點 is 夜里十一点.
TRADITIONAL = str.maketrans({
    "點": "点", "時": "时", "號": "号", "鐘": "钟", "兩": "两", "貳": "贰", "參": "叁", "陸": "陆", "萬": "万",
    "億": "亿", "節": "节", "裡": "里", "個": "个", "頁": "页", "課": "课", "場": "场", "條": "条", "與": "与", "週": "周",
    # A circle printed for zero in years such as 二○二○年, and common variant forms.
    "○": "〇", "◯": "〇", "淩": "凌", "叄": "叁",
})


@lru_cache(maxsize=256)
def _simplified(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(TRADITIONAL)


# The words that proofreading compares, in Traditional characters. One character stands for one, so places in the text stay.
_WORDS = str.maketrans("寢聾腫腸褲語豎連厲墊奪燭風東話講後養氣婦爺陽開關閉鎖閤車門來見聽說愛認識曉得懂應殺傷離會還沒別頭樓兒親媽發馬騎從費卻誰麼嗎幾過這當樣願畏懼難論絕雖無給沖衝歡僅則豈長遠"
                       "隻雞貓鷹劍槍彎張師飛機鐵蘋國邊銀錢記護羣獅豬熱窮貧進結軍壞惡傘陰醫藥銅寶櫻廣滬韓鮮羅電腦報臺聖儲宮歲學嬸單廂壺買賣驢鴨鵝葉橋樹雲裏訴請讓戰敗勝輸贏漲價燈滅著動黃紅藍綠舊亞閨僕"
                       "寬淺輕醜麗懶勞奮個鋒鈍淨髒聰雜靜貴賤軟緩強虛異膽嗇經漸舉雙聲壓頰蒼慘興樂憤惱對務須謊實騙櫃艦飯湯燙滾問們週優險駙變闊狹剛裝擠擺滿準確殼煙僱緒嚇勵顏辦盡賽減遲龍亂極"
                       "側傳區噸塊壽夠夢嬰寧屜層帥帳彈復換揮搖數於歐歷涼淚為爛現盧睜禮稱簡籠紀約級終綿緊線練脫腳臉臘臟蕩藝虧覺許調購輩輪農運鄉鋪鑰間陣靈頓顆飲飽餓餘駕驚體鬧複喪銳賺窩內寫暈爾獨畫總趕響冊壇將書碼種詩輛頂魚鳥",
                       "寝聋肿肠裤语竖连厉垫夺烛风东话讲后养气妇爷阳开关闭锁合车门来见听说爱认识晓得懂应杀伤离会还没别头楼儿亲妈发马骑从费却谁么吗几过这当样愿畏惧难论绝虽无给冲冲欢仅则岂长远"
                       "只鸡猫鹰剑枪弯张师飞机铁苹国边银钱记护群狮猪热穷贫进结军坏恶伞阴医药铜宝樱广沪韩鲜罗电脑报台圣储宫岁学婶单厢壶买卖驴鸭鹅叶桥树云里诉请让战败胜输赢涨价灯灭着动黄红蓝绿旧亚闺仆"
                       "宽浅轻丑丽懒劳奋个锋钝净脏聪杂静贵贱软缓强虚异胆啬经渐举双声压颊苍惨兴乐愤恼对务须谎实骗柜舰饭汤烫滚问们周优险驸变阔狭刚装挤摆满准确壳烟雇绪吓励颜办尽赛减迟龙乱极"
                       "侧传区吨块寿够梦婴宁屉层帅帐弹复换挥摇数于欧历凉泪为烂现卢睁礼称简笼纪约级终绵紧线练脱脚脸腊脏荡艺亏觉许调购辈轮农运乡铺钥间阵灵顿颗饮饱饿余驾惊体闹复丧锐赚窝内写晕尔独画总赶响册坛将书码种诗辆顶鱼鸟")


Row = TypeVar("Row")
# The most frequent characters of a novel, the first of them the most: nearly every paragraph has some.
_FREQUENT = {character: 1 / place for place, character in enumerate(
    "的了是不他我一在她你这人有个上来着到们说那就去大中下子里也好出看得天小过时没地要还自能会可以后对么之面心手头只家身道为什把想然前样见老多起开又无真都很没已从再两三", 1)}
_PARTS = re.compile(r"\(\?<?[=!]|\((?:\?:)?|\)|\||\[(?:\\.|[^\]\\])*\]|\\.|\{[0-9,]+\}|[?*+]|.", re.DOTALL)


def characters(pattern: str) -> frozenset[str]:
    """The rarest Chinese characters without which a regular expression cannot match: a text is searched for them far sooner than for the whole.

    坐了?下(?!的)|站着 needs 坐 or 站, and says nothing of 了, which may be absent, nor of 的, which only stands beside the match.
    """
    parts = _PARTS.findall(pattern)
    place = 0

    def alternatives() -> frozenset[str] | None:
        nonlocal place
        found: list[frozenset[str] | None] = []
        best: frozenset[str] | None = None
        while place < len(parts):
            part = parts[place]
            place += 1
            if part == ")":
                break
            if part == "|":
                found.append(best)
                best = None
                continue
            needed: frozenset[str] | None = None
            if part.startswith("("):
                inside = alternatives()
                needed = inside if part in ("(", "(?:") else None
            elif part.startswith("["):
                # A sign such as ， in a class can stand there without any character.
                needed = frozenset(part[1:-1]) if part[1] != "^" and all("\u3400" <= sign <= "\u9fff" for sign in part[1:-1]) else None
            elif "\u3400" <= part <= "\u9fff":
                needed = frozenset(part)
            if place < len(parts) and (parts[place] in ("?", "*") or parts[place].startswith("{0")):
                needed = None
            if needed is not None and (best is None or weight(needed) < weight(best)):
                best = needed
        found.append(best)
        together: set[str] = set()
        for some in found:
            if some is None:
                return None
            together |= some
        return frozenset(together)

    def weight(signs: frozenset[str]) -> float:
        return sum(_FREQUENT.get(sign, 0.001) for sign in signs)

    needed = alternatives()
    if needed is None:
        raise ValueError(f"Выражение находит текст и без иероглифов: {pattern}")
    return needed


class Rows(Generic[Row]):
    """A table of regular expressions by the characters that each of them needs: of nine hundred rows a paragraph is searched for a dozen."""

    def __init__(self, rows: Iterable[tuple[str, Row]]):
        self.rows: list[Row] = []
        self._places: dict[str, list[int]] = {}
        for place, (pattern, row) in enumerate(rows):
            self.rows.append(row)
            for character in characters(pattern):
                self._places.setdefault(character, []).append(place)

    def of(self, text: str) -> Iterator[Row]:
        """The rows that this text may match, in the order of the table."""
        for place in sorted({place for character in set(text) for place in self._places.get(character, ())}):
            yield self.rows[place]


# ``_simplified`` makes the full-width signs ASCII, and the rules about words name them as a Chinese book prints them.
_PUNCTUATION = str.maketrans(",!?;:", "，！？；：")


@lru_cache(maxsize=256)
def plain_words(text: str) -> str:
    return text.translate(_WORDS).translate(_PUNCTUATION)


def _normalize(text: str) -> str:
    # NFKC already turns full-width ！？． into ASCII, … into three dots and a no-break space into a space.
    return _simplified(text).strip().rstrip(TRAILING_PUNCTUATION).strip()


def _plain_number(target: str) -> int | None:
    # Decimal commas and incorrectly grouped digits change the meaning in Russian.
    if re.fullmatch(r"[0-9]{1,3}(?: [0-9]{3})+", target):
        target = target.replace(" ", "")
    return int(target) if target.isdecimal() else None


# A number in digits, possibly with Russian thousands spaces: 10 000.
GROUPED = r"[0-9]{1,3}(?: [0-9]{3})+|[0-9]+"


def _grouped(text: str) -> int | None:
    return int(text.replace(" ", "")) if re.fullmatch(GROUPED, text) else None


def _numbers(target: str) -> list[int]:
    return [int(value) for value in re.findall(r"[0-9]+", target)]


def _clock(parts: dict[str, str | None]) -> list[int]:
    """Hour, minute and, when given, second of a parsed DATE_TIME, on the 24-hour clock; empty without a time."""
    if not parts["hour"]:
        return []
    hour = _integer(parts["hour"])
    period = PERIODS.get(parts["period"] or "", "")
    if hour == 12 and period in ("night", "late", "evening"):
        hour = 0
    elif period == "late" and 6 <= hour < 12:
        # 夜里十一点 is 23:00, while 半夜两点 stays 02:00.
        hour += 12
    elif period in ("pm", "evening") and hour < 12:
        hour += 12
    elif period == "noon" and hour < 6:
        hour += 12
    if parts["quarter"]:
        minute = 15 * int(DIGITS.get(parts["quarter"], parts["quarter"]))
    else:
        minute = 30 if parts["half"] else _integer(parts["minute"] or "0")
    time = [hour, minute]
    if parts["second"]:
        time.append(_integer(parts["second"]))
    return time


def _years(text: str) -> list[int]:
    """九八年 and 〇八年 are spoken short for 1998 and 2008, so the full year is a reading of them too."""
    value = _integer(text)
    if len(text) <= 2 and all(character in DIGITS for character in text):
        return [value, 1900 + value, 2000 + value]
    return [value]


def _date_time(source: str, target: str) -> bool | None:
    match = DATE_TIME.fullmatch(source)
    if not match or not source:
        return None
    parts = match.groupdict()
    date_patterns = {
        ("year", "month", "day"): (("day.month.year", r"\."), ("year-month-day", "-")),
        ("month", "day"): (("day.month", r"\."),),
        ("year", "month"): (("month.year", r"\."), ("year-month", "-")),
        ("year",): (("year", r"\."),),
        ("month",): (("month", r"\."),),
        ("day",): (("day", r"\."),),
        (): (("", r"\."),),
    }
    if parts["hour"] and _estimate(parts["hour"]):
        # 下午三四点 is "at three or four": the rough hour is left to proofreading.
        return None
    fields = tuple(key for key in ("year", "month", "day") if parts[key])
    if fields == ("day",) and not parts["hour"] and (number := re.fullmatch(r"(?:№|No\.?) ?([0-9]+)", target)):
        # 一号 may be a number as well as a day: «№ 1».
        return int(number[1]) == _integer(parts["day"])
    date_formats = date_patterns.get(fields, ())
    time = _clock(parts)
    times: list[list[int]] = [time] if time else [[]]
    if time and time[0] == 0:
        # Midnight may be written 24:00 as well as 0:00.
        times.append([24, *time[1:]])
    for date_format, separator in date_formats:
        ordering = re.findall(r"[a-z]+", date_format)
        dates: list[list[int]] = [[]]
        for key in ordering:
            readings = _years(parts[key]) if key == "year" else [_integer(parts[key])]
            dates = [date + [reading] for date in dates for reading in readings]
        date = dates[0]
        date_pattern = separator.join(r"[0-9]{1,4}" if key == "year" else r"[0-9]{1,2}" for key in ordering)
        for time in times:
            if len(time) == 3:
                time_pattern = r"[0-9]{1,2}:[0-9]{2}:[0-9]{2}"
            elif time:
                # 10.15 is a Russian way to write 10:15 too.
                time_pattern = r"[0-9]{1,2}(?:[:.][0-9]{2})?" if time[1] == 0 else r"[0-9]{1,2}[:.][0-9]{2}"
            else:
                time_pattern = ""
            pattern = date_pattern + (r"(?:,? +|T)" if date and time else "") + time_pattern
            if not pattern or not re.fullmatch(pattern, target):
                continue
            numbers = _numbers(target)
            if any(numbers == reading + time or (len(time) == 2 and time[1] == 0 and numbers == reading + time[:1])
                   for reading in dates):
                return True
    return False


ROUGH_DIGIT = "[" + "".join(character for character in DIGITS if character not in "零〇") + "]"
ROUGH_AMOUNT = re.compile(rf"(?:(?P<lead>{ROUGH_DIGIT})?(?P<base>[十拾百佰千仟]))?(?P<first>{ROUGH_DIGIT})"
                          rf"(?P<second>{ROUGH_DIGIT})(?P<unit>[十拾百佰千仟万亿]?)(?P<large>[万亿]?)")


def _estimate(source: str) -> tuple[int, int] | None:
    """一两 · 三四 · 三五: two neighbouring digits name a rough amount, "one or two", not the number 12.

    A unit after them scales both ends (七八十 is 70–80, 两三百 is 200–300), and a round number before them
    is the base they count from (十七八 is 17–18, 二十七八 is 27–28, 一百七八 is 170–180).
    """
    match = ROUGH_AMOUNT.fullmatch(source)
    if match is None or match["large"] and not match["unit"] or match["unit"] in ("万", "亿") and match["large"]:
        return None
    first, second = int(DIGITS[match["first"]]), int(DIGITS[match["second"]])
    if not (second == first + 1 or (first, second) == (3, 5)):
        return None
    large = UNITS.get(match["large"], 1)
    if match["base"]:
        unit = UNITS[match["base"]]
        base = (int(DIGITS[match["lead"]]) if match["lead"] else 1) * unit
        # 一百二三十 is 120–130: a smaller unit after the digits says what they count; without one, the next
        # place down does (一百七八 is 170–180, 一千五六 is 1500–1600).
        step = UNITS[match["unit"]] if match["unit"] else unit // 10
        if step >= unit:
            return None
        return (base + first * step) * large, (base + second * step) * large
    scale = UNITS.get(match["unit"], 1) * large
    return first * scale, second * scale


def _compare(source: str, target: str) -> bool | None:
    """True or False when the source is a recognized numeric form, None when it is not."""
    if estimate := _estimate(source):
        found = re.fullmatch(rf"({GROUPED})(?: ?(?:-|–|—|или) ?|, ?)({GROUPED})", target)
        if found and (_grouped(found[1]), _grouped(found[2])) == estimate:
            return True
        # "Пара", "несколько" or a slip such as 12 are left to proofreading.
        return None
    if re.fullmatch(NUMBER, source):
        value = _plain_number(target)
        if value is not None and value == _integer(source, shorthand=True):
            return True
        if len(source) > 1 and all(character in DIGITS or character.isdecimal() for character in source):
            # 一二三 read out digit by digit may be rendered as a list: 1, 2, 3.
            digits = [int(DIGITS.get(character, character)) for character in source]
            return bool(re.fullmatch(r"[0-9]+(?:(?:, ?| |-)[0-9]+)+", target)) and _numbers(target) == digits
        return False
    if match := ORDINAL.fullmatch(source):
        return _plain_number(target.rstrip(".")) == _integer(match["number"], shorthand=True)
    if match := MARKER.fullmatch(source):
        number = match["number"] or match["bracketed"] or match["plain"]
        found = re.fullmatch(r"\(?([0-9]+)[.):]?", target)
        return found is not None and int(found[1]) == _integer(number, shorthand=True)
    if match := PERCENT.fullmatch(source):
        found = re.fullmatch(r"([0-9]+)(?:[.,]([0-9]+))? ?%", target)
        if not found:
            return False
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"] or "")
        return int(found[1]) == _integer(match["whole"], shorthand=True) and (found[2] or "") == fraction
    if match := RANGE.fullmatch(source):
        found = re.fullmatch(rf"({GROUPED}) ?(?:-|–|—|\.\.\.|…) ?({GROUPED})", target)
        expected = [_integer(match["first"], shorthand=True), _integer(match["last"], shorthand=True)]
        return found is not None and [_grouped(found[1]), _grouped(found[2])] == expected
    if ENUMERATION.fullmatch(source):
        expected = [_integer(item, shorthand=True) for item in re.findall(NUMBER, source)]
        if not re.fullmatch(r"[0-9]+(?:(?:, ?|; ?| )[0-9]+)+", target):
            return False
        # A space both separates list items and groups thousands (1 000, 2 000), so either reading may match.
        return _numbers(target) == expected or [_grouped(item) for item in re.split(r"[,;] ?", target)] == expected
    if match := DECIMAL.fullmatch(source):
        found = re.fullmatch(r"([0-9]{1,3}(?: [0-9]{3})+|[0-9]+)[,.]([0-9]+)", target)
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"])
        if (found and _plain_number(found[1]) == _integer(match["whole"], shorthand=True)
                and found[2] == fraction):
            return True
    if match := MEASURE.fullmatch(source):
        found = re.fullmatch(r"([0-9]+)[,.]([0-9]{1,2}) ?[°₽¥]?", target)
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"])
        if found:
            # 三块五 is 3,5 and 3,50 alike.
            return (int(found[1]), found[2].rstrip("0")) == (_integer(match["whole"], shorthand=True), fraction.rstrip("0"))
        # «175» for 一米七五 is the same height in centimetres; other renderings are left to proofreading.
        return True if target == str(_integer(match["whole"], shorthand=True) * 100 + int(fraction.ljust(2, "0"))) else None
    if match := FRACTION.fullmatch(source):
        found = re.fullmatch(r"([0-9]+) ?/ ?([0-9]+)", target)
        if found:
            # 三分之二 is 2/3: written in digits, the numerator comes first and 3/2 is another value.
            return [int(found[1]), int(found[2])] == [_integer(match["numerator"]), _integer(match["denominator"])]
        # Other renderings, such as "одна треть", are left to proofreading.
        return None
    return _date_time(source, target)


def numeric_verdict(source: str, translation: str) -> bool | None:
    """Whether a standalone numeric block keeps its number.

    True: the translation states the same value. False: the original is a recognized form and the translation
    differs from it. None: the original is not a form this module can read, so the value cannot be checked.
    """
    source, target = _normalize(source), _normalize(translation)
    if not source or len(source) > 120 or len(target) > 120:
        return None
    return _compare(source, target)


def equivalent_numeric(source: str, translation: str) -> bool:
    return numeric_verdict(source, translation) is True


def numeric_source(text: str) -> bool:
    """The original holds only numerals and numeric markers, with no Han words that need translation."""
    normalized = _simplified(text)
    han = [character for character in normalized if unicodedata.category(character) == "Lo"]
    return (any(character in DIGITS or character in UNITS or character.isdecimal() for character in normalized)
            and all(character in NUMERIC_HAN for character in han))


def looks_numeric(text: str) -> bool:
    normalized = unicodedata.normalize("NFKC", text).strip()
    return bool(re.fullmatch(r"[0-9 .,:/–—+\-]+(?:[Tt][0-9 :.+\-]+[Zz]?)?", normalized)
                and any(character.isdecimal() for character in normalized))


# A Russian word that scales the number written before it, as in 10 тысяч or 1,5 млн.
SCALED_NUMBER = re.compile(r"[0-9] ?(?:тыс|сот|млн|миллион|млрд|миллиард|трлн|триллион|десят)", re.IGNORECASE)
STATED_DECIMAL = re.compile(r"([0-9]+)[,.]([0-9]+)")
# 第十二章 风起: a numbered heading followed by its title.
# 第二节课 and 第三集电视剧 are a lesson and an episode in a sentence: after 节, 回, 部 or 集 a heading needs a space
# or a colon before its title.
NUMBERED_HEADING = re.compile(rf"第(?P<number>{NUMBER})(?:[章卷篇幕]\s*|[节回部集](?:\s+|[:：·]\s*))"
                              rf"(?P<title>[^。！？；…!?;]{{1,30}})")
STATED_NUMBER = re.compile(r"[0-9]{1,3}(?: [0-9]{3})+|[0-9]+")


def _stated(text: str) -> list[int]:
    return [int(value.replace(" ", "")) for value in STATED_NUMBER.findall(text)]


def _values(source: str) -> set[int] | None:
    """The values a recognized numeric form may show in digits, or None when the form is not recognized."""
    if _estimate(source):
        return None
    if re.fullmatch(NUMBER, source):
        # 一百二 is only ever 120: 102 would be written 一百零二.
        values = {_integer(source, shorthand=True)}
        if all(character in DIGITS or character.isdecimal() for character in source):
            values.update(int(DIGITS.get(character, character)) for character in source)
        return values
    if match := ORDINAL.fullmatch(source):
        return {_integer(match["number"], shorthand=True)}
    if match := MARKER.fullmatch(source):
        return {_integer(match["number"] or match["bracketed"] or match["plain"], shorthand=True)}
    if match := PERCENT.fullmatch(source):
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"] or "")
        return {_integer(match["whole"], shorthand=True), *([int(fraction)] if fraction else [])}
    if FRACTION.fullmatch(source):
        return None
    if RANGE.fullmatch(source) or ENUMERATION.fullmatch(source):
        return {_integer(item, shorthand=True) for item in re.findall(NUMBER, source)}
    if match := DECIMAL.fullmatch(source):
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"])
        values = {_integer(match["whole"], shorthand=True), int(fraction)}
    else:
        values = set()
    if match := DATE_TIME.fullmatch(source):
        parts = match.groupdict()
        if parts["hour"] and (rough := _estimate(parts["hour"])):
            # 下午三四点: either hour, on either clock.
            hours = set(range(rough[0], rough[1] + 1))
            values.update(hours | {hour + 12 for hour in hours if hour < 12})
            return values
        values.update(_integer(parts[key]) for key in ("month", "day") if parts[key])
        if parts["year"]:
            values.update(_years(parts["year"]))
        if time := _clock(parts):
            # 下午三点 may be written 15:00 or "3 часа дня".
            values.update(time)
            values.add(time[0] % 12 or 12)
    return values or None


# The stems of the Russian month names, in calendar order.
MONTH_NAME = re.compile(r"(?<![а-яё])(январ|феврал|март|апрел|ма[йяе](?![а-яё])|июн|июл|август|сентябр|октябр|ноябр|декабр)",
                        re.IGNORECASE)
MONTH_STEMS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")


def _month_contradiction(source: str, target: str) -> bool:
    """三月十五日 written as "15 апреля": the month named in words is another one than in the original."""
    # In a sentence too: 三月十五日那天，下着雨 is not «15 апреля шёл дождь». A month needs its day or year
    # beside it, so that 三月 read alone as a count is not taken for a date.
    months = {_integer(match["month"]) for match in DATE_TIME.finditer(source)
              if match["month"] and (match["day"] or match["year"] or match[0] == source)}
    if not months:
        return False
    named = {MONTH_STEMS.index(word if word in MONTH_STEMS else "ма") + 1
             for word in (found.lower() for found in MONTH_NAME.findall(target))}
    return bool(named) and not named <= months


def _date_name(source: str, target: str, stated: list[int]) -> bool | None:
    """九一八 is «18 сентября», a day known by the digits of its date, the month first.

    None when the original is not such a form or the translation does not name a single date.
    """
    if not re.fullmatch(rf"[{''.join(DIGITS)}0-9]{{2,4}}", source) or _estimate(source) or len(stated) != 1:
        return None
    named = [MONTH_STEMS.index(word if word in MONTH_STEMS else "ма") + 1
             for word in (found.lower() for found in MONTH_NAME.findall(target))]
    if len(named) != 1:
        return None
    digits = "".join(DIGITS.get(character, character) for character in source)
    return any((int(digits[:cut]), int(digits[cut:])) == (named[0], stated[0])
               for cut in (1, 2) if cut < len(digits))


def numeric_contradiction(source: str, translation: str) -> bool:
    """The digits in a worded translation state another value than the numeric original.

    A heading such as 第十二章 风起 must keep its number first. Numbers scaled by a word (10 тысяч) are not judged.
    A date may name its month in words, and that month must be the original's.
    """
    source, target = _normalize(source), _normalize(translation)
    # The length check comes first: int() refuses a run of more than 4300 digits, which a looping answer can hold.
    if len(source) > 120 or len(target) > 120:
        return False
    if _month_contradiction(source, target):
        return True
    if SCALED_NUMBER.search(target):
        return False
    if not (stated := _stated(target)):
        return False
    if (same_day := _date_name(source, target, stated)) is not None:
        return not same_day
    if (match := NUMBERED_HEADING.fullmatch(source)) and match["title"]:
        # The title may hold numbers of its own (第一卷 第三章, 风起（一）, 一九四五年) that come before or instead of
        # a chapter number written in words.
        allowed = {_integer(match["number"], shorthand=True)}
        for item in re.findall(NUMBER, match["title"]):
            allowed |= _values(item) or set()
            if (len(item) > 2 and item[0] in DIGITS and item[1] in DIGITS and item[2:]
                    and _integer(item[2:]) == int(DIGITS[item[0]]) * int(DIGITS[item[1]])):
                # 七七四十九天 is the multiplication rhyme «семью семь — сорок девять»: the product is the number.
                allowed.add(_integer(item[2:]))
        for moment in DATE_TIME.finditer(match["title"]):
            # 九八年的夏天 may be «лето 1998 года», and 晚上八点 «20:00».
            if moment["year"]:
                allowed.update(_years(moment["year"]))
            allowed.update(_clock(moment.groupdict()))
        return stated[0] not in allowed
    if (match := DECIMAL.fullmatch(source)) and (found := STATED_DECIMAL.search(target)):
        # 三点五 is 3,5: the two parts of a decimal are checked together, so 3,3 is not taken for it.
        fraction = "".join(DIGITS.get(character, character) for character in match["fraction"])
        return (int(found[1]), found[2]) != (_integer(match["whole"], shorthand=True), fraction)
    values = _values(source)
    return values is not None and not set(stated) <= values
