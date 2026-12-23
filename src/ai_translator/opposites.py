"""A word that became its opposite: 左 as «справа», 哥哥 as «младший брат», 昨天 as «завтра»."""

import re

from .numerals import _simplified

_LEFT = r"лев(?:ый|ая|ое|ые|ого|ой|ую|ым|ом|ому|ых|ыми?|ее|ша)|слева|влево|налево|по\s+левую"
# «Правый» is also «just», so only the hand, the side and the adverbs are certain.
_RIGHT = (r"справа|вправо|направо|по\s+правую|прав(?:ая|ой|ую|ой|ый|ого|ом|ым|ые|ых|ыми?|ее)\s+"
          r"(?:рук\w*|ладон\w*|ног\w*|глаз\w*|плеч\w*|сторон\w*|щек\w*|колен\w*|бок\w*|ух\w*|кула\w*|рукав\w*|берег\w*|двер\w*|створк\w*)")


def _words(pattern: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{pattern})(?!\w)", re.IGNORECASE)


# The original has only the first, the translation only the opposite.
_PAIRS = [(re.compile(here), re.compile(there), _words(right), _words(wrong)) for here, there, right, wrong in (
    ("左[手边邊侧側面脚腳腿眼肩臂掌耳脸臉拳]", "右", _LEFT, _RIGHT),
    ("右[手边邊侧側面脚腳腿眼肩臂掌耳脸臉拳]", "左", _RIGHT + r"|прав\w*", _LEFT),
    ("(?<!房)[东東][边邊方面侧側南北]", "西", r"\w*восто[кч]\w*", r"\w*запад\w*"),
    ("西[边邊方面侧側南北](?!人|式|医|醫)", "[东東]", r"\w*запад\w*", r"\w*восто[кч]\w*"),
    ("南[边邊方面侧側]", "北", r"\w*(?:юг|юж)\w*", r"(?:север|северн|на\s*север)\w*"),
    ("北[边邊方面侧側]", "南", r"\w*север\w*", r"(?:юг|южн)\w*"),
    ("哥哥|兄长|大哥|二哥", "弟", r"старш\w*", r"младш\w*\s+брат\w*|братиш\w*"),
    ("弟弟", "哥|兄|姐", r"младш\w*|братиш\w*", r"старш\w*\s+брат\w*"),
    ("姐姐|大姐|二姐", "妹", r"старш\w*", r"младш\w*\s+сест\w*|сестр[её]нк\w*"),
    ("妹妹", "姐|哥|兄", r"младш\w*|сестр[её]нк\w*", r"старш\w*\s+сест\w*"),
    ("昨[天日晚夜]", "明[天日晚]", r"вчера\w*|накануне|прошл\w*|минувш\w*", r"завтра\w*"),
    ("明[天日晚]", "昨[天日晚夜]", r"завтра\w*|следующ\w*|назавтра", r"вчера\w*"),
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
