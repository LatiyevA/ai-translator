"""Slips in the names of a collected glossary, which the model gathers batch by batch without seeing the whole."""

from collections import Counter, defaultdict
from collections.abc import Container, Mapping
from dataclasses import dataclass
from difflib import SequenceMatcher

from .numerals import _simplified

# The most common surnames, in Simplified characters; two thirds of all Chinese names begin with one of them.
SURNAMES = frozenset(
    "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈姚卢姜崔钟谭"
    "陆汪范金石廖贾夏韦付方白邹孟熊秦邱江尹薛闫段雷侯龙史陶黎贺顾毛郝龚邵万钱严覃武戴莫孔向汤温康施文牛樊葛邢安齐易乔伍"
    "庞颜倪庄聂章鲁岳翟殷詹申欧耿关兰焦俞左柳甘祝包宁尚符舒阮柯纪梅童凌毕单季裴霍涂成苗谷盛曲翁冉骆蓝路游辛靳管柴蒙鲍华喻祁"
    "萧楚云沐墨洛苍独百"
)
_TRADITIONAL = str.maketrans("張劉陳楊黃趙吳孫馬鄭謝許韓馮鄧蕭葉蘇呂盧鍾譚陸賈韋鄒閻龍賀顧龔錢嚴萬喬龐顏莊聶魯歐關蘭寧單畢駱藍靳華雲蒼齊閆譚湯孔羅",
                             "张刘陈杨黄赵吴孙马郑谢许韩冯邓萧叶苏吕卢钟谭陆贾韦邹阎龙贺顾龚钱严万乔庞颜庄聂鲁欧关兰宁单毕骆蓝靳华云苍齐闫谭汤孔罗")
# «Чжан» and «Чжань» are one surname heard twice; «Чжан» and «Старик» are a name and a word.
_ALIKE = 0.6


@dataclass(frozen=True)
class NameDoubt:
    """Two entries of the glossary: one surname written in two ways, or two people under one Russian name."""

    same_name: bool
    first: tuple[str, str]
    second: tuple[str, str]

    def __str__(self) -> str:
        (term, ru), (other, other_ru) = self.first, self.second
        return (f"{term} и {other} — оба «{ru}»" if self.same_name else f"{term} «{ru}», но {other} «{other_ru}»")


def _person(term: str, ru: str) -> tuple[str, str] | None:
    """The surname in Chinese and in Russian of 张伟 «Чжан Вэй»; a title such as 张大人 «господин Чжан» gives none."""
    words = ru.split()
    if not (2 <= len(term) <= 3 and term[0] in SURNAMES and len(words) == 2 and all(word[:1].isupper() for word in words)):
        return None
    return term[0], words[0].casefold()


def name_doubts(glossary: Mapping[str, str], approved: Container[str] = ()) -> list[NameDoubt]:
    """The doubtful pairs, the usual spelling of a surname first in each. A pair that the user ``approved`` is right."""
    surnames: dict[str, dict[str, list[tuple[str, str]]]] = defaultdict(lambda: defaultdict(list))
    people: dict[str, tuple[str, str]] = {}
    doubts = []
    for term, ru in glossary.items():
        plain = _simplified(term).translate(_TRADITIONAL)
        person = _person(plain, ru)
        if person is None:
            continue
        surnames[person[0]][person[1]].append((term, ru))
        earlier = people.setdefault(ru.casefold(), (term, ru))
        if _simplified(earlier[0]).translate(_TRADITIONAL) != plain:
            doubts.append(NameDoubt(True, earlier, (term, ru)))
    for spellings in surnames.values():
        usual, *others = [word for word, _ in Counter({word: len(entries) for word, entries in spellings.items()}).most_common()]
        for word in others:
            if SequenceMatcher(None, usual, word, autojunk=False).ratio() >= _ALIKE:
                doubts.extend(NameDoubt(False, spellings[usual][0], entry) for entry in spellings[word])
    return [doubt for doubt in doubts if doubt.first[0] not in approved or doubt.second[0] not in approved]
