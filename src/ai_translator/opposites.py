"""A word that became its opposite: 左 as «справа», 哥哥 as «младший брат», 昨天 as «завтра»."""

import re

from .numerals import _simplified

# Each part of the body with its Russian names: «правую створку» near 左手 is another thing.
_PARTS = (("[手掌臂拳](?![边邊])", r"(?:рук|ладон|кула[кч]|запяст)\w*"), ("[脚腳腿]", r"(?:ног|нож|ступн|колен)\w*"), ("眼", r"глаз\w*"), ("肩", r"плеч\w*"),
          ("耳", r"(?:ух|уш)\w*"), ("[脸臉]", r"щ[её]к\w*"))
_SIDE = "手?[边邊侧側]|面"
_LEFT_WORD, _RIGHT_WORD = r"лев(?:ый|ая|ое|ые|ого|ой|ую|ым|ом|ых|ыми?)", r"прав(?:ый|ая|ое|ые|ого|ой|ую|ым|ом|ых|ыми?)"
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
    ("明[天日晚](?!黄花|黃花)", "昨[天日晚夜]", r"завтра\w*|следующ\w*|назавтра", r"вчера\w*"),
)]


def opposite_doubt(source: str, translation: str) -> str | None:
    """Why a word should be compared with the original: the translation has its opposite."""
    source = _simplified(source)
    if len(source) > 4000 or len(translation) > 12000:
        return None
    for here, there, right, wrong in _PAIRS:
        if (found := here.search(source)) and not there.search(source) and not right.search(translation) \
                and (written := wrong.search(translation)):
            return f"В оригинале {found[0]}, а в переводе «{written[0].lower()}»."
    return None
