"""Who acts and on whom: 他救了我 as «я его спас»."""

import re
from collections.abc import Mapping
from functools import cache

from .names import WORDS
from .numerals import plain_words

# The people of the original: how the Russian text names them as the one who acts, and as the one who is acted on.
_PEOPLE = (
    ("我们|咱们", "мы", "нас|нам"), ("你们", "вы", "вас|вам"), ("他们|她们|它们", "они", "их|им"),
    ("我(?![们军])", "я", "меня|мне|(?<=передо )мной"), ("你(?!们)|您", "ты|вы", "тебя|тебе|вас|вам|(?<=перед )тобой"), ("他(?!们)", "он", "его|него|ему|(?<=перед )ним"), ("她(?!们)", "она", "е[её]|не[её]|ей|(?<=перед )ней"),
    ("父亲|爸爸|爹", "отец|папа", "отца|отцу|папу|папе"), ("母亲|妈妈|娘亲", "мама", "маму|маме|матери"), ("儿子", "сын", "сына|сыну"), ("女儿", "дочка", "дочку|дочке|дочери"),
    ("哥哥|弟弟|大哥|二哥", "брат", "брата|брату"), ("姐姐|妹妹|大姐", "сестра", "сестру|сестре"), ("丈夫|老公", "муж", "мужа|мужу"), ("妻子|老婆", "жена", "жену|жене"),
    ("师父|师傅|老师|先生", "учитель|наставник|мастер", "учителя|учителю|наставника|наставнику|мастера|мастеру"), ("徒弟|弟子|学生", "ученик", "ученика|ученику"),
    ("皇帝|皇上|陛下", "император|государь", "императора|императору|государя|государю"), ("老板|主人", "хозяин|начальник|босс", "хозяина|хозяину|начальника|начальнику|босса|боссу"),
    ("将军", "генерал|полководец", "генерала|генералу|полководца|полководцу"), ("国王|大王", "король|царь", "короля|королю|царя|царю"), ("王子", "принц", "принца|принцу"),
    ("公主", "принцесса", "принцессу|принцессе"), ("仆人", "слуга", "слугу|слуге"), ("和尚", "монах", "монаха|монаху"), ("医生|大夫", "врач|доктор|лекарь", "врача|врачу|доктора|доктору|лекаря|лекарю"),
    ("师兄|师哥", r"старш\w+(?:\s+\w+)?\s+брат|шисюн", r"старшего(?:\s+\w+)?\s+брата|старшему(?:\s+\w+)?\s+брату|шисюна|шисюну"),
    ("师弟", r"младш\w+(?:\s+\w+)?\s+брат|шиди", r"младшего(?:\s+\w+)?\s+брата|младшему(?:\s+\w+)?\s+брату"),
    ("敌军", r"враг|враги|неприятель|противник|вражеск\w+\s+(?:армия|войска?)", r"врага|врагов|неприятеля|противника|вражеск\w+\s+(?:армию|войско)"),
    ("我军", r"мы|наш\w+\s+(?:армия|войска?)", r"нас|наш\w+\s+(?:армию|войско|войска)"),
    ("甲方", r"сторона\s+[АA]|заказчик", r"стороне\s+[АA]|сторону\s+[АA]|заказчик[ау]"), ("乙方", r"сторона\s+[БB]|исполнитель|подрядчик", r"стороне\s+[БB]|сторону\s+[БB]|исполнител[яю]|подрядчик[ау]"),
    ("士兵", "солдат", "солдата|солдату"), ("敌人", "враг|враги", "врага|врагу|врагов|врагам"), ("老虎", "тигр", "тигра|тигру"), ("狼", "волк|волки", "волка|волку|волков"),
    ("狗", "п[её]с|собака", "пса|псу|собаку|собаке"), ("猫", "кот|кошка", "кота|коту|кошку|кошке"), ("蛇", "змея", "змею|змее"),
    ("警察", "полицейский|полиция", "полицейского|полицейскому|полицию|полиции"), ("小偷|盗贼", "вор", "вора|вору"), ("强盗|土匪|歹徒", "разбойник|бандит|разбойники|бандиты", "разбойника|разбойнику|бандита|бандиту|разбойников|бандитов"),
    ("猎人", "охотник", "охотника|охотнику"), ("刺客|杀手", "убийца", "убийцу|убийце"), ("侍卫|护卫|守卫", "стражник|страж|телохранитель", "стражника|стражнику|стража|стражу|телохранителя|телохранителю"),
    ("丫鬟|侍女|女仆", "служанка", "служанку|служанке"), ("邻居", "сосед|соседка", "соседа|соседу|соседку|соседке"), ("客人", "гость", "гостя|гостю"), ("司机", "водитель|шофёр|шофер|таксист", "водителя|водителю|шофёра|шофера|таксиста"),
    ("商人", "торговец|купец", "торговца|торговцу|купца|купцу"), ("老人|老头", "старик", "старика|старику"), ("男孩", "мальчик", "мальчика|мальчику"), ("女孩|姑娘", "девочка|девушка", "девочку|девочке|девушку|девушке"),
    ("孩子", "реб[её]нок", "ребёнка|ребенка|ребёнку|ребенку"), ("爷爷", "дед|дедушка", "деда|деду|дедушку|дедушке"), ("奶奶", "бабушка", "бабушку|бабушке"), ("病人", "больной|пациент", "больного|больному|пациента|пациенту"),
    ("管家", "управляющий|дворецкий|эконом", "управляющего|управляющему|дворецкого|дворецкому|эконома|эконому"), ("房东", "хозяин|хозяйка|домовладелец", "хозяина|хозяину|хозяйку|хозяйке|домовладельца|домовладельцу"),
    ("王爷", "князь|ван", "князя|князю|вана|вану"), ("丞相|宰相", "канцлер|министр", "канцлера|канцлеру|министра|министру"), ("太后", "императрица|государыня", "императрицу|императрице|государыню|государыне"),
    ("经理", "управляющий|менеджер|директор", "управляющего|управляющему|менеджера|менеджеру|директора|директору"), ("秘书", "секретарь|секретарша", "секретаря|секретарю|секретаршу|секретарше"),
    ("队长", "капитан|командир", "капитана|капитану|командира|командиру"), ("记者", "журналист|репорт[её]р|журналистка", "журналиста|журналисту|репортёра|репортера|репортёру|репортеру|журналистку|журналистке"),
    ("律师", "адвокат", "адвоката|адвокату"), ("顾客", "покупатель|клиент", "покупателя|покупателю|клиента|клиенту"), ("掌柜|店主|店家", "хозяин|лавочник|трактирщик", "хозяина|хозяину|лавочника|лавочнику|трактирщика|трактирщику"),
    ("兔子", "заяц|кролик", "зайца|зайцу|кролика|кролику"), ("老鼠", "мышь|крыса|мыши|крысы", "мыши|мышку|крысу|крысе"), ("婆婆", "свекровь", "свекрови"), ("岳父|丈人", "тесть", "тестя|тестю"), ("媳妇|儿媳", "невестка", "невестку|невестке"), ("羊", "овца|баран|коза", "овцу|овце|барана|барану|козу|козе"),
    ("熊", "медведь", "медведя|медведю"), ("龙", "дракон", "дракона|дракону"), ("妖怪|妖兽|怪物", "чудовище|демон|монстр|оборотень", "чудовищу|демона|демону|монстра|монстру|оборотня|оборотню"),
)
# What is done, and the beginnings of the words for it.
_DEEDS = (
    ("打败|击败|战胜", "побе[дж]|одол|разб|разгром"), ("打|揍", "удар|бил|би[лт]|бь[её]|побил|избил|поколот|стукн|врезал|вмазал"), ("骂|训斥|批评|责备|责怪", "крит|упрек|упрёк|порица|руг|обруг|выруг|отруг|изруг|обозв|бран|выбран|отчит"),
    ("救", "спас"), ("害死|杀死|打死|咬死|杀", "загрыз|уб[иь]|погуб|зарез|прикон"), ("看见|看到|瞧见|望见", "увид|замет|вид"), ("看着|望着|盯着|看了|瞪", "смотр|посмотр|взглян|гляд|погляд|уставил"),
    ("抱住|抱着|抱", "обня|обним|обхват"), ("推开|推", "толк|оттолк|пихн"), ("拉住|拉", "тян|потян|схват|дёрн|удерж"), ("挡", "закры|заслон|прикры|загород"), ("出头|撑腰", "заступ|вступ|постоя"), ("求情|说情", "прос|попрос|замолв|заступ|вступ"), ("报仇", "отом|мст"), ("追不上|赶不上|追上|赶上", "дог[оне]|угна|угон|настиг|насти[чж]"), ("包围|围攻|围住", "окруж|осад|осажд"), ("欠", "долж|обяза|задолж"), ("追", "гна|догн|догон|преслед|погна|гон"), ("咬", "укус|кус|цапн|искус|покус|загры"),
    ("踢", "пнул|пина|лягн|ударил"), ("问", "спрос|спраш"), ("告诉", "сказ|расск|сообщ|говор"), ("表扬|夸奖|称赞|赞美", "хвал|похвал"), ("抢劫|抢了", "огра|обокр|отн"), ("认出", "узна"), ("拜访|看望", "навест|навещ"), ("嘲笑|取笑", "насме|высме|посме|изде"), ("爱|爱上", "люб|полюб|влюб"), ("恨|讨厌", "ненавид|возненав"), ("骗", "обман|надул|обмаш"),
    ("欺负", "обид|обиж|трав"), ("背叛|出卖", "измен|пред"), ("帮助|帮", "помо"), ("找到", "наш|отыск|разыск"), ("等", "жд|подожд|дожд"), ("保护", "защи|обере|охран|прикр"), ("抓住|抓", "схват|пойм|хват|арест"),
    ("吻|亲", "поцел|целов"), ("拒绝", "отказ|отверг"), ("原谅", "прост|прощ"), ("感谢|谢", "благод|поблагод"), ("怀疑", "подоз|запод"), ("相信", "повер|вер"), ("叫醒", "разбуд|буд"),
    ("安慰", "утеш|успок"), ("提醒", "напомн|предуп"), ("威胁", "угро|пригроз|шантаж"), ("邀请|请", "приглас|пригла|угост|поз[вв]"), ("绑架", "похит"), ("羡慕", "завид"), ("佩服", "восхи|уваж"),
    ("递给|交给|送给|还给|借给|卖给|给", "дал|отда|да[её]т|вруч|протя|пода|подар|переда|верн|возвр|одолж|прода|прис"), ("推倒", "повал|свал|толк"), ("绑", "связ|привяз"), ("打伤|刺伤", "ран|порани"), ("扶", "поддерж|подхват|помог"),
    ("教", "уч(?!аств)|науч|обуч|препод|выуч"), ("背着|背起|背", "перенес|перенёс|вынес|нес|нёс|тащ|понес|понёс|взвал"), ("输给", "проигр|уступ"), ("赶走|撵走|轰走|赶出", "выгн|прогн|выстав|вышвыр|гна"),
    ("赐给|赏给|赠给|献给|传给|留给|寄给", "дар|подар|пожал|награ|вруч|препод|подн|дал|отда|остав|посл|присл|отправ|перед|завещ"), ("送", "провод|провож|подв[её]з|дов[её]з|отв[её]з|подар|дар|прин"),
    ("嫌弃|瞧不起|看不起|鄙视|嫌", "презир|брезг|пренебр|недолюбл|свысока"), ("宠|惯着|惯", "балов|избалов|лелея"), ("养活|养大|抚养", "корм|вырас|воспит|содерж|раст"), ("开除|解雇|辞退", "увол|выгн|рассчит"),
    ("支付给|支付|付给|付款给|赔偿|赔给", "плат|заплат|выплат|перечис|возме[сщ]|компенс|упла|опла"), ("听", "слуш|послуш|повин|подчин"),
    ("追赶|追上|追", "гна|гон|пресле|догна|догон|нагна|бежал|погна|ловил"), ("咬|吃了|吃掉|吞了", "кус|укус|цапн|съе|сож|слопа|проглот|загрыз"), ("爱上|爱|喜欢|暗恋", "люб|влюб|полюб|обожа"),
    ("赏了|赐了|赏|赐", "дар|подар|пожал|награ|вруч|дал|отда"), ("嫁祸给|诬陷|陷害|冤枉", "свал|подстав|обвин|оклевет|оболга|огов|спихн|подвё|подве|напраслин"),
    ("叫|让|命令|命|吩咐|派|要求|求", "вел|приказ|попрос|прос|сказ|распоряд|застав|посл|потреб|поруч|умол|уговор|позвал"), ("写信|写了一封信|写了封信|写过信|洗澡|洗脸|梳头|喂饭|买了|做了|倒了|治病|看病|包扎", "пис|напис|купа|мы[лтв]|умы|помы|прич[её]с|расч[её]с|корм|накорм|купи|пригот|сдел|нали|леч|вылеч|осм|перевяз|бинт"),
    ("道歉|赔罪|赔礼|认错", "извин|повин|попрос|прос"), ("求婚", "предлож|сдел"), ("求饶", "моли|взмол|прос|попрос"), ("撒谎|说谎", "лга|солга|вра|совра|налг|навр"), ("告白|表白", "призна|объясни"), ("挥手|招手", "мах|помах"), ("鞠躬|行礼|磕头", "кланя|поклон"), ("微笑|笑了笑|笑了一笑", "улыб"),
)
_HOW = r"(?:[^，。！？；：“”、]{1,4}地|[也又就还都便才却再正在只曾总]|已经|终于|忽然|突然|从来|一直|常常|经常|总是|真的|曾经|一把|一脚|一拳|一剑|不|没有?|偷偷|悄悄|刚才|刚刚|昨天|当时|果然){0,2}"
_AFTER = "(?:了|过|着|到|住|倒|伤|死)?(?:一(?:下|眼|脚|拳|顿|巴掌|声))?"
# 帮我问他: there 我 does not ask.
_ALONE = "(?<![帮替给让叫请使跟向对和与同把被为由的听见看])"
# «Он пострадал от него», «он пошёл к нему»: with a preposition the other person is not the one the deed is done to.
_WITH = "".join(rf"(?<!\b{word} )" for word in ("от", "из-за", "у", "к", "ко", "с", "со", "о", "об", "обо", "про", "за", "на", "в", "для", "без", "из", "при", "до"))
# «Он просил за меня»: such a deed is done for somebody.
_FOR_WHOM = ("求情", "说情", "报仇", "出头", "撑腰")
_FOR = _WITH.replace(r"(?<!\bза )", "")
# «Свалил вину на него».
_ON_WHOM = ("嫁祸给",)
_ON = _WITH.replace(r"(?<!\bна )", "")
_PASSIVE = re.compile(r"(?<!\w)(?:был[аои]?|быть|стал[аио]?|оказал\w+)\s+(?:\w+\s+){0,2}\w+(?:т|та|ты|н|на|ны|но)(?!\w)|(?<!\w)позвол\w*|(?<!\w)да(?:л|ла|ли)\s+себя", re.IGNORECASE)


@cache
def _patterns() -> tuple[re.Pattern[str], ...]:
    person = "|".join(name for name, *_ in _PEOPLE)
    deed = "|".join(sorted((word for words, _ in _DEEDS for word in words.split("|")), key=len, reverse=True))
    return (re.compile(f"{_ALONE}(?P<one>{person}){_HOW}(?P<deed>{deed}){_AFTER}(?P<two>{person})(?![们的俩自])"),
            re.compile(f"{_ALONE}(?P<two>{person}){_HOW}被(?P<one>{person}){_HOW}(?:给)?(?P<deed>{deed})(?!给)"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}把[^，。！？；：“”、]{{1,8}}?(?P<deed>递给|交给|送给|还给|借给|卖给|赐给|赏给|赠给|献给|传给|留给|寄给|嫁祸给|给)了?(?P<two>{person})(?![们的俩])"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}把(?P<two>{person})(?![们的俩])(?:给)?(?P<deed>打败|击败|打|揍|骂|救|杀|推倒|推开|推|拉住|抱住|抱|绑架|绑|叫醒|赶走|撵走|轰走|赶出|养大|开除|惯)"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}[替为](?P<two>{person})(?P<deed>挡|出头|求情|说情|报仇|撑腰)(?:了|住)?"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}[向跟对](?P<two>{person}){_HOW}(?P<deed>道歉|赔罪|赔礼|认错|求婚|求饶|撒谎|说谎|告白|表白|挥手|招手|鞠躬|行礼|磕头|微笑|笑了笑|笑了一笑)"),
            # What a person owns or says stands for the person here.
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}(?P<deed>救)(?:了|过)?(?P<two>{person})的?一?命"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}(?P<deed>听)(?P<two>{person})的话"),
            re.compile(f"{_ALONE}(?P<one>{person}){_HOW}给(?P<two>{person})(?P<deed>写信|写了一封信|写了封信|写过信|洗澡|洗脸|梳头|喂饭|买了|做了|倒了|治病|看病|包扎)"))


@cache
def _forms(name: str) -> tuple[re.Pattern[str], re.Pattern[str]]:
    acts, bears = next((acts, bears) for names, acts, bears in _PEOPLE if re.fullmatch(names, name))
    return re.compile(rf"(?<!\w)(?:{acts})(?!\w)", re.IGNORECASE), re.compile(rf"(?<!\w)(?:{bears})(?!\w)", re.IGNORECASE)


def changed_roles(source: str, translation: str) -> tuple[int, int, str] | None:
    """Where the simplified ``source`` names a deed that the translation gives to the other person, and that person."""
    if len(source) > 80 or len(translation) > 400 or _PASSIVE.search(translation):
        return None
    found = [match for pattern in _patterns() for match in pattern.finditer(source)]
    # With several deeds the people may well change places; 给他 of 给他写信 is no deed of its own.
    if len({(match["one"], match["two"]) for match in found}) == 1:
        found = found[-1:]
    if len(found) != 1 or found[0]["one"] == found[0]["two"]:
        return None
    match = found[0]
    (one_acts, one_bears), (two_acts, two_bears) = _forms(match["one"]), _forms(match["two"])
    stems = next(stems for words, stems in _DEEDS if match["deed"] in words.split("|"))
    for sentence in re.split(r"[.!?…;:«»“”\n]|(?:^|\s)[—–-]\s", translation):
        if (actor := two_acts.search(sentence)) is None or not re.search(rf"{_FOR if match['deed'] in _FOR_WHOM else _ON if match['deed'] in _ON_WHOM else _WITH}{one_bears.pattern}", sentence, re.IGNORECASE):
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


_OWNED = {
    "错": "вин|ошибк|оплошн", "剑": "меч", "刀": "нож|сабл|клинк", "手": "рук|ладон", "眼睛": "глаз", "脸": "лиц", "名字": "им[яе]", "房子": "дом", "家": "дом|сем", "房间": "комнат", "车": "машин",
    "父亲": "от[ец]|пап", "母亲": "мат|мам", "妻子": "жен", "丈夫": "муж", "儿子": "сын", "女儿": "доч", "孩子": "дет|реб[её]н", "哥哥": "брат", "弟弟": "брат", "姐姐": "сест", "妹妹": "сест", "师父": "учител|наставн|мастер",
    "朋友": "друг|друз|подруг", "钱": "ден", "书": "книг", "衣服": "одежд|плать", "手机": "телефон|мобильн", "声音": "голос", "心": "серд", "命": "жизн", "主意": "иде|задум", "功劳": "заслуг", "敌人": "враг", "老板": "начальн|босс|хозяи",
}
_OWNER = {"我": r"мо[йяеёиюмг]\w*", "你": r"тво[йяеёиюмг]\w*|ваш\w*", "他": "его", "她": "её|ее"}
# «Он сказал, что это его меч» for “这是我的剑” only retells the speech.
_NOT_OWNER = {"我": "你", "你": "我", "他": "我你她", "她": "我你他"}
_OWNS = re.compile(f"([我你他她])的({'|'.join(sorted(_OWNED, key=len, reverse=True))})(?![{''.join(set(''.join(_OWNED)))}人里上机表套臂心事意])")


def changed_owner(source: str, translation: str) -> tuple[int, int, str] | None:
    """这是我的错 as «это твоя вина»: where the simplified ``source`` names whose the thing is, and whose it became."""
    found = list(_OWNS.finditer(source))
    if len(found) != 1 or len(source) > 80:
        return None
    whose, thing = found[0].groups()
    if re.search(rf"(?<!\w)(?:{_OWNER[whose]}|сво\w+|наш\w*)(?!\w)", translation, re.IGNORECASE):
        return None
    for other in _NOT_OWNER[whose]:
        if other not in source and (written := re.search(rf"(?<!\w)(?:{_OWNER[other]})\s+(?:\w+(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ую|юю|ого|его)\s+)?(?:{_OWNED[thing]})\w*", translation, re.IGNORECASE)):
            return found[0].start(), found[0].end(), written[0].lower()
    return None


_TURN = re.compile("轮到([我你他她])(?!们)")
_WHOSE = {"我": "мо[йяё]", "你": "тво[йяё]|ваш[а]?", "他": "его", "她": "её|ее"}


def changed_turn(source: str, translation: str) -> tuple[int, int, str] | None:
    """轮到我了 as «очередь была его»."""
    if (found := _TURN.search(source)) is None or len(source) > 80:
        return None
    # «Настала очередь его сестры» names somebody else.
    whose, turn = "|".join(_WHOSE.values()), "очередь|черёд|черед"
    told = re.findall(rf"(?<!\w)(?:(?:{whose})\s+(?:{turn})|(?:{turn})\s+(?:теперь\s+)?(?:была?\s+)?(?:{whose})(?=\s*(?:[.,!?…]|$)))(?!\w)", translation, re.IGNORECASE)
    if len(told) != 1 or re.search(rf"(?<!\w)(?:{_WHOSE[found[1]]})(?!\w)", told[0], re.IGNORECASE) or any(other in source for other in _NOT_OWNER[found[1]]):
        return None
    return found.start(), found.end(), told[0].lower()


_LOVES = re.compile(r"([我你他她])(?:深深地?|一直|其实|虽然|是)?(爱|喜欢|恨|信任|相信|认识|了解)着?([我你他她])(?![们的])[，,；;](?:可是?|但是?|然而|而)?\3(?:却|可|并|根本|从来|从)*不再?\2[我你他她](?![们的])")


def crossed_feelings(source: str, translation: str) -> tuple[int, int, str] | None:
    """他爱她，她却不爱他 as «она любила его, а он её не любил»."""
    if (found := _LOVES.search(source)) is None or len(source) > 80 or found[1] == found[3] or "нрав" in translation:
        return None
    actors = []
    for part in re.split(r"[,;.!?…]", translation):
        here = [who for who in (found[1], found[3]) if _forms(who)[0].search(part)]
        if len(here) == 1:
            actors.append((here[0], re.search(r"(?<!\w)(?:не|нет)(?!\w)", part, re.IGNORECASE) is not None, part.strip()))
    if [actor[:2] for actor in actors] == [(found[3], False), (found[1], True)]:
        return found.start(), found.end(), actors[1][2]
    return None


_BORROWS = re.compile("([他她我你])(?:也|又|只好|曾经|就|便|去)?(?:向|跟|找|问)([^，。！？]{1,4}?)借(?:了|过|来)?")
_LENT = re.compile(r"(?<!\w)у\s+(него|неё|нее|меня|тебя|вас)(?!\w)", re.IGNORECASE)
_AT = {"他": "него", "她": "неё нее", "我": "меня", "你": "тебя вас"}


def changed_borrower(source: str, translation: str) -> tuple[int, int, str] | None:
    """他向老师借书 as «учитель одолжил у него книгу»."""
    if (found := _BORROWS.search(source)) is None or source.count("借") != 1 or (lent := _LENT.search(translation)) is None or lent[1].lower() not in _AT[found[1]].split() \
            or re.search(r"(?<!\w)(?:заня|одолжи|взя|позаимств|попроси)\w*", translation, re.IGNORECASE) is None or found[1] in found[2]:
        return None
    # «У него жил кот» in another sentence is no loan.
    sentence = next(part for part in re.split(r"[.!?…\n]", translation) if _LENT.search(part))
    return (found.start(), found.end(), lent[0].lower()) if re.search(r"(?<!\w)(?:заня|одолжи|взя|позаимств|попроси)", sentence, re.IGNORECASE) else None
