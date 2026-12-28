"""Who acts and on whom: 他救了我 as «я его спас»."""

import re
from collections.abc import Mapping
from functools import cache

from .names import WORDS
from .numerals import plain_words

# The people of the original: how the Russian text names them as the one who acts, and as the one who is acted on.
_PEOPLE = (
    ("我们|咱们", "мы", "нас|нам"), ("你们", "вы", "вас|вам"), ("他们|她们|它们", "они", "их|им"),
    ("我(?!们)", "я", "меня|мне"), ("你(?!们)|您", "ты|вы", "тебя|тебе|вас|вам"), ("他(?!们)", "он", "его|него|ему"), ("她(?!们)", "она", "е[её]|не[её]|ей"),
    ("父亲|爸爸|爹", "отец|папа", "отца|отцу|папу|папе"), ("母亲|妈妈|娘亲", "мама", "маму|маме|матери"), ("儿子", "сын", "сына|сыну"), ("女儿", "дочка", "дочку|дочке|дочери"),
    ("哥哥|弟弟|大哥|二哥", "брат", "брата|брату"), ("姐姐|妹妹|大姐", "сестра", "сестру|сестре"), ("丈夫|老公", "муж", "мужа|мужу"), ("妻子|老婆", "жена", "жену|жене"),
    ("师父|师傅|老师|先生", "учитель|наставник|мастер", "учителя|учителю|наставника|наставнику|мастера|мастеру"), ("徒弟|弟子|学生", "ученик", "ученика|ученику"),
    ("皇帝|皇上|陛下", "император|государь", "императора|императору|государя|государю"), ("老板|主人", "хозяин|начальник|босс", "хозяина|хозяину|начальника|начальнику|босса|боссу"),
    ("将军", "генерал|полководец", "генерала|генералу|полководца|полководцу"), ("国王|大王", "король|царь", "короля|королю|царя|царю"), ("王子", "принц", "принца|принцу"),
    ("公主", "принцесса", "принцессу|принцессе"), ("仆人", "слуга", "слугу|слуге"), ("和尚", "монах", "монаха|монаху"), ("医生|大夫", "врач|доктор|лекарь", "врача|врачу|доктора|доктору|лекаря|лекарю"),
    ("士兵", "солдат", "солдата|солдату"), ("敌人", "враг|враги", "врага|врагу|врагов|врагам"), ("老虎", "тигр", "тигра|тигру"), ("狼", "волк|волки", "волка|волку|волков"),
    ("狗", "п[её]с|собака", "пса|псу|собаку|собаке"), ("猫", "кот|кошка", "кота|коту|кошку|кошке"), ("蛇", "змея", "змею|змее"),
    ("警察", "полицейский|полиция", "полицейского|полицейскому|полицию|полиции"), ("小偷|盗贼", "вор", "вора|вору"), ("强盗|土匪|歹徒", "разбойник|бандит|разбойники|бандиты", "разбойника|разбойнику|бандита|бандиту|разбойников|бандитов"),
    ("猎人", "охотник", "охотника|охотнику"), ("刺客|杀手", "убийца", "убийцу|убийце"), ("侍卫|护卫|守卫", "стражник|страж|телохранитель", "стражника|стражнику|стража|стражу|телохранителя|телохранителю"),
    ("丫鬟|侍女|女仆", "служанка", "служанку|служанке"), ("邻居", "сосед|соседка", "соседа|соседу|соседку|соседке"), ("客人", "гость", "гостя|гостю"), ("司机", "водитель|шофёр|шофер|таксист", "водителя|водителю|шофёра|шофера|таксиста"),
    ("商人", "торговец|купец", "торговца|торговцу|купца|купцу"), ("老人|老头", "старик", "старика|старику"), ("男孩", "мальчик", "мальчика|мальчику"), ("女孩|姑娘", "девочка|девушка", "девочку|девочке|девушку|девушке"),
    ("孩子", "реб[её]нок", "ребёнка|ребенка|ребёнку|ребенку"), ("爷爷", "дед|дедушка", "деда|деду|дедушку|дедушке"), ("奶奶", "бабушка", "бабушку|бабушке"), ("病人", "больной|пациент", "больного|больному|пациента|пациенту"),
    ("熊", "медведь", "медведя|медведю"), ("龙", "дракон", "дракона|дракону"), ("妖怪|妖兽|怪物", "чудовище|демон|монстр|оборотень", "чудовищу|демона|демону|монстра|монстру|оборотня|оборотню"),
)
# What is done, and the beginnings of the words for it.
_DEEDS = (
    ("打败|击败|战胜", "побе[дж]|одол|разб|разгром"), ("打|揍", "удар|бил|би[лт]|бь[её]|побил|избил|поколот|стукн|врезал|вмазал"), ("骂|训斥|批评|责备|责怪", "крит|упрек|упрёк|порица|руг|обруг|выруг|отруг|изруг|обозв|бран|выбран|отчит"),
    ("救", "спас"), ("害死|杀死|打死|咬死|杀", "загрыз|уб[иь]|погуб|зарез|прикон"), ("看见|看到|瞧见|望见", "увид|замет|вид"), ("看着|望着|盯着|看了|瞪", "смотр|посмотр|взглян|гляд|погляд|уставил"),
    ("抱住|抱着|抱", "обня|обним|обхват"), ("推开|推", "толк|оттолк|пихн"), ("拉住|拉", "тян|потян|схват|дёрн|удерж"), ("追", "гна|догн|догон|преслед|погна|гон"), ("咬", "укус|кус|цапн|искус|покус|загры"),
    ("踢", "пнул|пина|лягн|ударил"), ("问", "спрос|спраш"), ("告诉", "сказ|расск|сообщ|говор"), ("表扬|夸奖|称赞|赞美", "хвал|похвал"), ("抢劫|抢了", "огра|обокр|отн"), ("认出", "узна"), ("拜访|看望", "навест|навещ"), ("嘲笑|取笑", "насме|высме|посме|изде"), ("爱|爱上", "люб|полюб|влюб"), ("恨|讨厌", "ненавид|возненав"), ("骗", "обман|надул|обмаш"),
    ("欺负", "обид|обиж|трав"), ("背叛|出卖", "измен|пред"), ("帮助|帮", "помо"), ("找到", "наш|отыск|разыск"), ("等", "жд|подожд|дожд"), ("保护", "защи|обере|охран|прикр"), ("抓住|抓", "схват|пойм|хват|арест"),
    ("吻|亲", "поцел|целов"), ("拒绝", "отказ|отверг"), ("原谅", "прост|прощ"), ("感谢|谢", "благод|поблагод"), ("怀疑", "подоз|запод"), ("相信", "повер|вер"), ("叫醒", "разбуд|буд"),
    ("安慰", "утеш|успок"), ("提醒", "напомн|предуп"), ("威胁", "угро|пригроз|шантаж"), ("邀请|请", "приглас|пригла|угост|поз[вв]"), ("绑架", "похит"), ("羡慕", "завид"), ("佩服", "восхи|уваж"),
    ("递给|交给|送给|还给|借给|卖给|给", "дал|отда|да[её]т|вруч|протя|пода|подар|переда|верн|возвр|одолж|прода|прис"), ("推倒", "повал|свал|толк"), ("绑", "связ|привяз"), ("打伤|刺伤", "ран|порани"), ("扶", "поддерж|подхват|помог"),
)
_HOW = r"(?:[^，。！？；：“”、]{1,4}地|[也又就还都便才却再正在只曾总]|已经|终于|忽然|突然|从来|一直|常常|经常|总是|真的|曾经|一把|一脚|一拳|一剑|不|没有?|偷偷|悄悄|刚才|刚刚|昨天|当时|果然){0,2}"
_AFTER = "(?:了|过|着|到|住|倒|伤|死)?(?:一(?:下|眼|脚|拳|顿|巴掌|声))?"
# 帮我问他: there 我 does not ask.
_ALONE = "(?<![帮替给让叫请使跟向对和与同把被为由的听见看])"
# «Он пострадал от него», «он пошёл к нему»: with a preposition the other person is not the one the deed is done to.
_WITH = "".join(rf"(?<!\b{word} )" for word in ("от", "из-за", "у", "к", "ко", "с", "со", "о", "об", "обо", "про", "за", "на", "в", "для", "без", "из", "при", "до"))
_PASSIVE = re.compile(r"(?<!\w)(?:был[аои]?|быть|стал[аио]?|оказал\w+)\s+(?:\w+\s+){0,2}\w+(?:т|та|ты|н|на|ны|но)(?!\w)|(?<!\w)позвол\w*|(?<!\w)да(?:л|ла|ли)\s+себя", re.IGNORECASE)


@cache
def _patterns() -> tuple[re.Pattern[str], ...]:
    person = "|".join(name for name, *_ in _PEOPLE)
    deed = "|".join(sorted((word for words, _ in _DEEDS for word in words.split("|")), key=len, reverse=True))
    return (re.compile(f"{_ALONE}(?P<one>{person}){_HOW}(?P<deed>{deed}){_AFTER}(?P<two>{person})(?![们的俩自])"),
            re.compile(f"{_ALONE}(?P<two>{person}){_HOW}被(?P<one>{person}){_HOW}(?:给)?(?P<deed>{deed})(?!给)"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}把[^，。！？；：“”、]{{1,8}}?(?P<deed>递给|交给|送给|还给|借给|卖给)了?(?P<two>{person})(?![们的俩])"))


@cache
def _forms(name: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    acts, bears = next((acts, bears) for names, acts, bears in _PEOPLE if re.fullmatch(names, name))
    return re.compile(rf"(?<!\w)(?:{acts})(?!\w)", re.IGNORECASE), re.compile(rf"(?<!\w)(?:{bears})(?!\w)", re.IGNORECASE)


def changed_roles(source: str, translation: str) -> tuple[int, int, str] | None:
    """Where the simplified ``source`` names a deed that the translation gives to the other person, and that person."""
    if len(source) > 80 or len(translation) > 400 or _PASSIVE.search(translation):
        return None
    found = [match for pattern in _patterns() for match in pattern.finditer(source)]
    # With several deeds the people may well change places.
    if len(found) != 1 or found[0]["one"] == found[0]["two"]:
        return None
    match = found[0]
    (one_acts, one_bears), (two_acts, two_bears) = _forms(match["one"]), _forms(match["two"])
    stems = next(stems for words, stems in _DEEDS if match["deed"] in words.split("|"))
    for sentence in re.split(r"[.!?…;:«»“”\n]|(?:^|\s)[—–-]\s", translation):
        if (actor := two_acts.search(sentence)) is None or not re.search(rf"{_WITH}{one_bears.pattern}", sentence, re.IGNORECASE):
            continue
        if one_acts.search(translation) or two_bears.search(translation) or not re.search(rf"(?<!\w)(?:{stems})\w*", sentence, re.IGNORECASE):
            return None
        return match.start(), match.end(), actor[0].lower()
    return None


# «Чжан Вэя» and «Чжан Вэю» bear the deed; «Чжан Вэем» does it: «спасена Чжан Вэем».
_BEARS = {"й": "[яю]", "ь": "[яюи]", "а": "[ыуеи]", "я": "[юеи]"}


@cache
def _deed_between(one: str, two: str) -> tuple[re.Pattern[str], ...]:
    deed = "|".join(sorted((word for words, _ in _DEEDS for word in words.split("|")), key=len, reverse=True))
    one, two = re.escape(one), re.escape(two)
    alone = "(?<![帮替给让叫请使跟向对和与同把被为由的听见看、])"
    return (re.compile(f"{alone}{one}{_HOW}(?P<deed>{deed}){_AFTER}{two}(?![们的俩自和跟与、])"),
            re.compile(f"{alone}{two}{_HOW}被{one}{_HOW}(?:给)?(?P<deed>{deed})(?!给)"))


@cache
def _bearing(name: str) -> str | None:
    """The forms of a Russian name for the one whom the deed is done to; None for a name that never changes or looks the same."""
    last = name[-1]
    if last in _BEARS and len(WORDS.split(name)[-1]) > 2:
        return re.escape(name[:-1]) + _BEARS[last]
    return re.escape(name) + "[ау]" if last in "бвгджзклмнпрстфхцчшщ" else None


def names_changed_roles(source: str, translation: str, names: Mapping[str, str]) -> tuple[str, str] | None:
    """Two characters who have changed places in the translation, 张伟救了李刚 as «Ли Ган спас Чжан Вэя»: the words of the original and who acts now."""
    source, names = plain_words(source), {plain_words(term): ru for term, ru in names.items()}
    here = [term for term in names if term in source]
    # 张 inside 张伟 is the same person.
    here = [term for term in here if not any(term != other and term in other for other in here)]
    if len(here) != 2 or len(source) > 120 or _PASSIVE.search(translation):
        return None
    for one, two in (here, reversed(here)):
        for pattern in _deed_between(one, two):
            if (match := pattern.search(source)) is None:
                continue
            (acts, bears), stems = (names[one], names[two]), next(stems for words, stems in _DEEDS if match["deed"] in words.split("|"))
            if acts == bears or (borne := _bearing(acts)) is None:
                return None
            looked = r"на\s+" if stems.startswith("смотр") else _WITH
            turned = re.compile(rf"(?<!\w){re.escape(bears)}(?!\w)(?:\s+[а-яё]+){{0,3}}?\s+(?:{stems})\w*(?:\s+[а-яё]+){{0,3}}?\s+{looked}{borne}(?!\w)")
            right = re.compile(rf"(?<!\w){re.escape(acts)}(?!\w)")
            for sentence in re.split(r"[.!?…;:«»“”\n]|(?:^|\s)[—–-]\s", translation):
                if turned.search(sentence) and not right.search(sentence):
                    return match[0], bears
            return None
    return None
