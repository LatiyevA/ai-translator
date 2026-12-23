"""Places and people that Russian books have always called in one way: 北京 is Пекин, not «Бэйцзин»."""

import re
from collections.abc import Container

# The original, its traditional spelling if there is one, the usual name, and what models write instead.
_TABLE = """
北京 | Пекин | Бейцзин Бэйцзин Бейджин Бэйджин Бейжин
南京 | Нанкин | Наньцзин Нанцзин Нанджин
香港 | Гонконг | Сянган Сянгган
澳门 澳門 | Макао | Аомэн Аомен Аомынь
西藏 | Тибет | Сицзан Ксицзан
哈尔滨 哈爾濱 | Харбин | Хаэрбинь Хаербинь Хаэрбин
陕西 陝西 | Шэньси | Шаньси Шанси
山西 | Шаньси | Шэньси Шеньси Шанси
四川 | Сычуань | Сичуань Сечуань Чычуань
重庆 重慶 | Чунцин | Чжунцин Чунгцин Чонгцин Чонцин Чунгкинг
成都 | Чэнду | Ченду Ченгду Чэнгду
深圳 | Шэньчжэнь | Шеньчжень Шэньжэнь Шеньжень Шенжень Шэньчжен
天津 | Тяньцзинь | Тяньцзин Тяньжин Тяньжинь Тянжин Тяньчжинь Тианжин
西安 | Сиань | Ксиан Сиан
青岛 青島 | Циндао | Чиндао Кингдао Цингдао
新疆 | Синьцзян | Синьзян Синцзян Шинджан Ксинджанг
内蒙古 內蒙古 | Внутренняя Монголия | Нэймэнгу Нэймэнггу Нэй-Мэнгу Неймэнгу
乌鲁木齐 烏魯木齊 | Урумчи | Улумуци Улумучи
拉萨 拉薩 | Лхаса | Ласа
吐鲁番 吐魯番 | Турфан | Тулуфань
长江 長江 | Янцзы | Чанцзян Чангцзян Чанцзыцзян
喜马拉雅 喜馬拉雅 | Гималаи | Сималая Симала
首尔 首爾 | Сеул | Шоуэр Шоуер
平壤 | Пхеньян | Пинжан Пинжань
孔子 | Конфуций | Кунцзы Кун-цзы Конгзи Кунзи
成吉思汗 | Чингисхан | Чэнцзисы Чэнгисы Чэнцзи Ченцзисы
忽必烈 | Хубилай | Хубиле Хубилэ
努尔哈赤 努爾哈赤 | Нурхаци | Нуэрхачи Нуэрхачжи Нурхачи
蒋介石 蔣介石 | Чан Кайши | Цзян Цзеши Цзян\u00a0Цзеши Цзян Джеши
孙中山 孫中山 | Сунь Ятсен | Сунь Чжуншан Сун Чжуншан
释迦牟尼 釋迦牟尼 | Шакьямуни | Шицзямоуни Шицзямуни
"""


def _forms(word: str, usual: str) -> str:
    """The word in every case: Бэйцзин, Бэйцзина; Сичуань, Сичуани."""
    if word[-1] in "ьй":
        return re.escape(word[:-1]) + f"(?:{word[-1]}|[яюие]|[её]м)"
    if word[-1] in "аеёиоуыэюя":
        return re.escape(word)
    # «В Тяньцзине» is right: it comes from «Тяньцзинь» as well.
    return re.escape(word) + ("(?:а|у|ом)?" if usual == f"{word}ь" else "(?:а|у|ом|е)?")


def _rows():
    for line in _TABLE.strip().splitlines():
        originals, usual, others = (part.strip() for part in line.split("|"))
        # A name of two words holds the space inside it.
        words = others.split(" ") if " " not in usual or usual == "Внутренняя Монголия" else re.findall(r"\S+[ \u00a0]\S+", others)
        yield originals.split(), usual, words


_KNOWN = [(original, originals, usual, re.compile(rf"(?<!\w)(?:{'|'.join(_forms(word, usual) for word in others)})(?!\w)"))
          for originals, usual, others in _rows() for original in originals]


def known_name_doubt(source: str, translation: str, approved: Container[str] = ()) -> str | None:
    """Why a name should be looked at: the translation spells out what has a Russian name of its own.

    A name that the reader's glossary has, ``approved``, is right as it stands there.
    """
    for original, originals, usual, others in _KNOWN:
        if original in source and not any(term in approved for term in originals) and (written := others.search(translation)):
            # 山西 and 陕西 in one paragraph hold both names.
            if any(other in source and usual_other[:5] == written[0][:5] for other, _, usual_other, _ in _KNOWN if other != original):
                continue
            return f"{original} по-русски «{usual}», а в переводе «{written[0]}»."
    return None
