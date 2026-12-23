"""A word that became its opposite: 左 as «справа», 哥哥 as «младший брат», 昨天 as «завтра»."""

import re

from .numerals import _simplified

# Each part of the body with its Russian names: «правую створку» near 左手 is another thing.
_PARTS = (("[手掌臂拳](?![边邊])", r"(?:рук|ладон|кула[кч]|запяст)\w*"), ("[脚腳腿]", r"(?:ног|нож|ступн|колен)\w*"), ("眼", r"глаз\w*"), ("肩", r"плеч\w*"),
          ("耳", r"(?:ух|уш)\w*"), ("[脸臉]", r"щ[её]к\w*"))
_SIDE = "手?[边邊侧側]|面"
_LEFT_WORD, _RIGHT_WORD = r"лев(?:ый|ая|ое|ые|ого|ой|ую|ым|ом|ых|ыми?)", r"прав(?:ый|ая|ое|ые|ого|ой|ую|ым|ом|ых|ыми?)"
# What 白衣, 白马 and 白发 speak of; other things in the scene have colours of their own.
_WORN = r"(?:одежд|одеян|плать|плащ|халат|рубаш|рубах|юбк|кон|лошад|скакун|волос)\w*"
_TO_LEFT, _TO_RIGHT = r"слева|влево|налево", r"справа|вправо|направо"
_ANY_LEFT, _ANY_RIGHT = rf"{_TO_LEFT}|лев\w*", rf"{_TO_RIGHT}|прав\w*"


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


# The original has only the first, the translation only the opposite.
_PAIRS = [(re.compile(here), re.compile(there), _words(right), _words(wrong)) for here, there, right, wrong in (
    *((f"左{part}", "右", _ANY_LEFT, rf"{_RIGHT_WORD}\s+{noun}") for part, noun in _PARTS),
    *((f"右{part}", "左", _ANY_RIGHT, rf"{_LEFT_WORD}\s+{noun}") for part, noun in _PARTS),
    (f"左(?:{_SIDE})", "右", _ANY_LEFT, rf"{_TO_RIGHT}|{_RIGHT_WORD}\s+сторон\w*"),
    (f"右(?:{_SIDE})", "左", _ANY_RIGHT, rf"{_TO_LEFT}|{_LEFT_WORD}\s+сторон\w*"),
    ("(?<!房)[东東][边邊方面侧側南北]", "西", r"\w*восто[кч]\w*", r"\w*запад\w*"),
    ("西[边邊方面侧側南北](?!人|式|医|醫)", "[东東]", r"\w*запад\w*", r"\w*восто[кч]\w*"),
    ("南[边邊方面侧側]", "北", r"\w*(?:юг|юж)\w*", r"(?:север|северн|на\s*север)\w*"),
    ("北[边邊方面侧側]", "南", r"\w*север\w*", r"(?:юг|южн)\w*"),
    ("哥哥|兄长|大哥|二哥", "弟", r"старш\w*", r"младш\w*\s+брат\w*"),
    ("弟弟", "哥|兄|姐", r"младш\w*|братиш\w*", r"старш\w*\s+брат\w*"),
    ("姐姐|大姐|二姐", "妹", r"старш\w*", r"младш\w*\s+сест\w*"),
    ("妹妹", "姐|哥|兄", r"младш\w*|сестр[её]нк\w*", r"старш\w*\s+сест\w*"),
    ("昨[天日晚夜]", "明[天日晚]|[说說道讲講]", r"вчера\w*|накануне|прошл\w*|минувш\w*", r"завтра\w*"),
    ("点头|點頭|颔首", "摇|搖", r"кив\w*|согла\w*|склон\w*|наклон\w*", r"(?:по)?(?:кача|мота)\w*\s+головой|головой\s+(?:по)?(?:кача|мота)\w*"),
    ("[摇搖][了着著]?[摇搖]?[头頭]", "点|點", r"(?:по)?(?:кач|мот)\w*|покрут\w*|отриц\w*|несоглас\w*|отказ\w*", r"кивнул\w*|кивал\w*|кивает|кивая"),
    ("上[了]?[楼樓](?!梯)", "下", r"(?:под|взо|взб|вз|за)\w*|наверх\w*|вверх", r"(?:с|по)?спуст\w*|спуска\w*|вниз"),
    ("下[了]?[楼樓](?!梯|房)", "上", r"(?:спус|со|сбе)\w*|вниз\w*|внизу", r"поднял\w*\s+(?:наверх|на\s+\w+\s+этаж|по\s+лестнице)|наверх|вверх"),
    ("(?<![养養])儿子|(?<![养養])兒子", "女", r"сын\w*|мальчи\w*|реб[её]н\w*|дет\w*", r"доч\w*"),
    ("女儿(?!红)|女兒(?!紅)", "儿子|兒子|男", r"доч\w*|девоч\w*|реб[её]н\w*|дет\w*", r"сын(?:а|у|ом|е|ок|очек|ишк\w*)?"),
    ("父亲|父親|爸爸", "[母妈媽娘]", r"от(?:ец|ц)\w*|пап\w*|бат\w*|родител\w*", r"мать|матер\w*|мам(?:а|ы|е|у|ой)"),
    ("母亲|母親|妈妈|媽媽", "[父爸爹]", r"мат\w*|мам\w*|родител\w*", r"от(?:ец|ц(?:а|у|ом|е))|пап(?:а|ы|е|у|ой)"),
    ("白[衣裙袍衫马馬发髮]", "黑", r"бел\w*|сед\w*|светл\w*|серебр\w*", rf"ч[её]рн\w*\s+{_WORN}|(?:весь|вся|одет\w*)\s+в\s+ч[её]рн\w+"),
    ("黑[衣裙袍衫马馬发髮]", "白", r"ч[её]рн\w*|т[её]мн\w*|ворон\w*", rf"бел\w*\s+{_WORN}|(?:весь|вся|одет\w*)\s+в\s+белом"),
    ("冬[天日季]", "夏", r"зим\w*|мороз\w*|холод\w*", r"летом|лет(?:о|ний|ним|ней|ние|него)"),
    ("夏[天日季]", "冬", r"лет\w*|жар\w*", r"зим\w*"),
    ("春[天日季]", "秋", r"весн\w*|весен\w*", r"осен\w*"),
    ("秋[天日季]", "春", r"осен\w*", r"весн\w*|весен\w*"),
    ("明[天日晚](?!黄花|黃花)", "昨[天日晚夜]", r"завтра\w*|следующ\w*|назавтра", r"вчера\w*"),
)]


_WEEKDAY = re.compile("(?:星期|礼拜|禮拜|[周週](?=[一二三四五六日末]))([一二三四五六日天])(?![个個年次回遍])")
_DAYS = {"一": "понедельник", "二": "вторник", "三": "сред", "四": "четверг", "五": "пятниц", "六": "суббот", "日": "воскресень", "天": "воскресень"}
_DAY = re.compile(r"(?<!\w)(?:понедельник(?:а|у|ом|е|и|ов|ам)?|вторник(?:а|у|ом|е|и|ов|ам)?|сред(?=[ауы](?!\w)|ам(?!\w))|четверг(?:а|у|ом|е|и|ов|ам)?"
                  r"|пятниц|суббот|воскресень)", re.IGNORECASE)


def _changed_weekday(source: str, translation: str) -> str | None:
    days = list(_WEEKDAY.finditer(source))
    written = _DAY.findall(translation)
    # With several days in one place it is not known which is which.
    if len(days) != 1 or len(written) != 1 or written[0].lower().startswith(_DAYS[days[0][1]]):
        return None
    full = {"сред": "среда", "пятниц": "пятница", "суббот": "суббота", "воскресень": "воскресенье"}
    return f"В оригинале {days[0][0]}, а в переводе «{full.get(written[0].lower(), written[0].lower())}»."


def opposite_doubt(source: str, translation: str) -> str | None:
    """Why a word should be compared with the original: the translation has its opposite."""
    if (day := _changed_weekday(source, translation)) is not None:
        return day
    source = _simplified(source)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    for here, there, right, wrong in _PAIRS:
        if (found := here.search(source)) and not there.search(source) and not right.search(translation) \
                and (written := wrong.search(translation)):
            return f"В оригинале {found[0]}, а в переводе «{written[0].lower()}»."
    return None
