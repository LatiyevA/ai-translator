"""How Russian books write Chinese names: the syllables of the Palladius system and the surnames written with them."""

import re
from difflib import SequenceMatcher

# The syllables by their first letters; «Чен», «Вей» and «Жанг» are not among them.
_TABLE = """
а: _ й нь н о | б: а ай ань ан ао эй энь эн и янь яо е инь ин о у | п: а ай ань ан ао эй энь эн и янь яо е инь ин о оу у
м: а ай ань ан ао о эй энь эн и янь яо е инь ин ю оу у э | ф: а ань ан эй энь эн о оу у
д: а ай ань ан ао э эй эн энь и янь яо е ин ю ун оу у уань уй унь о | т: а ай ань ан ао э эн и янь яо е ин ун оу у уань уй унь о
н: а ай ань ан ао э эй энь эн и янь ян яо е инь ин ю ун оу у уань о юй юэ
л: а ай ань ан ао э эй эн и я янь ян яо е инь ин ю ун оу у уань унь о юй юэ
г: а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй унь о | к: а ай ань ан ао э энь эн ун оу у уа уай уань уан уй унь о
х: а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй уэй ой унь о
цз: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э эй энь эн ун оу у уань уй унь о
ц: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э энь эн ун оу у уань уй унь о
с: и я янь ян яо е инь ин ю юн юй юань юэ юнь ы а ай ань ан ао э энь эн ун оу у уань уй унь о
чж: и а ай ань ан ао э эй энь эн ун оу у уа уай уань уан уй унь о | ч: и а ай ань ан ао э энь эн ун оу у уа уай уань уан уй унь о
ш: и а ай ань ан ао э эй энь эн оу у уа уай уань уан уй унь о | ж: и ань ан ао э энь эн ун оу у уа уань уй унь о
я: _ нь н о | и: _ нь н | ю: _ н й ань э нь | в: а ай ань ан эй энь эн о | э: _ й нь н р | о: _ у | у: _ | е: _
"""
_SYLLABLES = {first + ("" if rest == "_" else rest) for row in re.split(r"[|\n]", _TABLE.strip())
              for first, _, rests in [row.strip().partition(": ")] for rest in rests.split()}
_VALID = re.compile("(?:(?:{})ъ?)+".format("|".join(sorted(_SYLLABLES, key=len, reverse=True))))

_SURNAMES = dict(re.findall(r"([\u4e00-\u9fff])([а-я/]+)", """
王ван 李ли 张чжан 刘лю 陈чэнь 杨ян 黄хуан 赵чжао 吴у 周чжоу 徐сюй 孙сунь 马ма 朱чжу 胡ху 郭го 何хэ 高гао 林линь 罗ло 郑чжэн
梁лян 谢се 宋сун 唐тан 许сюй 韩хань 冯фэн 邓дэн 曹цао 彭пэн 曾цзэн 肖сяо 田тянь 董дун 袁юань 潘пань 于юй 蒋цзян 蔡цай 余юй 杜ду 叶е
程чэн 苏су 魏вэй 吕люй 丁дин 任жэнь 沈шэнь 姚яо 卢лу 姜цзян 崔цуй 钟чжун 谭тань 陆лу 汪ван 范фань 金цзинь 石ши 廖ляо 贾цзя 夏ся 韦вэй
付фу 方фан 白бай 邹цзоу 孟мэн 熊сюн 秦цинь 邱цю 江цзян 尹инь 薛сюэ 闫янь 段дуань 雷лэй 侯хоу 龙лун 史ши 陶тао 黎ли 贺хэ 顾гу 毛мао
郝хао 龚гун 邵шао 万вань 钱цянь 严янь 武у 戴дай 莫мо 孔кун 向сян 汤тан 康кан 施ши 文вэнь 牛ню 樊фань 葛гэ 邢син 安ань 齐ци 易и
乔цяо 伍у 庞пан 颜янь 倪ни 庄чжуан 聂не 章чжан 鲁лу 岳юэ 翟чжай 殷инь 詹чжань 申шэнь 欧оу 耿гэн 关гуань 兰лань 焦цзяо 俞юй 左цзо
柳лю 甘гань 祝чжу 包бао 宁нин 尚шан 符фу 舒шу 阮жуань 柯кэ 纪цзи 梅мэй 童тун 凌лин 毕би 季цзи 裴пэй 霍хо 涂ту 成чэн 苗мяо 谷гу
盛шэн 曲цюй 翁вэн 冉жань 骆ло 蓝лань 路лу 游ю 辛синь 靳цзинь 管гуань 柴чай 蒙мэн 鲍бао 华хуа 祁ци 喻юй 温вэнь 萧сяо 楚чу 云юнь 沐му 墨мо 洛ло
"""))
# What an English spelling of the name turns into: Zhang, Wei, Xiao, Shu.
_REPAIRS = (("нг", "н"), ("дж", "чж"), ("кс", "с"), ("щ", "с"), ("е", "э"), ("э", "е"))
# «Чен» for 陈 is a slip; «Ким» for 金 is a Korean name.
_ALIKE = 0.5


def syllable_counts(word: str) -> frozenset[int]:
    """In how many syllables, that is characters, the word may be written: «Лоян» in two, «сянь» in one or two."""
    counts: list[set[int]] = [{0}, *(set() for _ in word)]
    for stop in range(1, len(word) + 1):
        for start in range(max(0, stop - 6), stop):
            if word[start:stop].removesuffix("ъ") in _SYLLABLES:
                counts[stop].update(count + 1 for count in counts[start])
    return frozenset(counts[-1])


def transcription(word: str) -> str | None:
    """The word if it is written in syllables of the system, or what it becomes when an English spelling is undone."""
    if _VALID.fullmatch(word):
        return word
    for wrong, right in _REPAIRS:
        if wrong in word:
            changed = word.replace(wrong, right)
            if _VALID.fullmatch(changed):
                return changed
            if right != "е":
                word = changed
    return None


def surname_spelling(surname: str) -> str | None:
    """How Russian writes a surname of one character: 王 is «Ван»."""
    return _SURNAMES[surname].capitalize() if surname in _SURNAMES else None


def usual_spelling(surname: str, name: str) -> str | None:
    """The name of a person as the system writes it, if ``name`` differs: 陈 and «Чен Вей» give «Чэнь Вэй».

    ``surname`` is the first character in Simplified script. Names that are no transcription, such as «Брюс Ли», give None.
    """
    family, _, given = name.partition(" ")
    lowered = family.casefold().replace("ё", "е")
    expected = _SURNAMES.get(surname, lowered)
    if lowered != expected:
        # 欧阳锋 «Оуян Фэн» has a surname of two characters, and 白虎 «Белый Тигр» is translated.
        if lowered.startswith(expected) and _VALID.fullmatch(lowered[len(expected):]) or transcription(lowered) is None \
                or SequenceMatcher(None, lowered, expected, autojunk=False).ratio() < _ALIKE:
            return None
    parts = [transcription(part) for part in given.casefold().split("-")]
    if None in parts:
        # The given name is a word, «Чен Молодой», or a transcription of another kind.
        written = given
    else:
        written = "-".join(new if new != old else given_part for new, old, given_part in
                           zip(filter(None, parts), given.casefold().split("-"), given.split("-")))
        written = written[:1].upper() + written[1:]
    usual = f"{family if lowered == expected else expected.capitalize()} {written}"
    return None if usual == name else usual
