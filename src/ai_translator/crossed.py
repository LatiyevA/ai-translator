"""Two things set side by side that changed places: 左边是山，右边是河 as «слева река, справа горы»."""

import re
from functools import cache
from itertools import pairwise

# What a sentence sets side by side; each has its own words for the two or more sides.
_FRAMES = (
    (("左[边邊手侧側面]", r"слева|налево|лев\w+"), ("右[边邊手侧側面]", r"справа|направо|прав(?:ой|ая|ую|ее|ый|ом|ого|ые|ых|ыми)")),
    (("前[面边邊方]", r"впереди|спереди|перед\w*"), ("(?:后|後|背)[面边邊方]", r"сзади|позади|сзаду|за\s+\w+")),
    (("[东東](?:[边邊面方]|(?=有|是))", r"\w*восто[кч]\w*"), ("西(?:[边邊面方]|(?=有|是))", r"\w*запад\w*"), ("南(?:[边邊面方]|(?=有|是))", r"юг\w*|юж\w*"),
     ("北(?:[边邊面方]|(?=有|是))", r"север\w*")),
    (("上[面边邊]", r"сверху|наверху|вверху|верх\w*"), ("下[面边邊]", r"снизу|внизу|ниж\w*")),
    (("[里裡][面边邊]|屋[里裡]", r"внутри|изнутри|в\s+(?:доме|комнате)"), ("外[面边邊]|屋外", r"снаружи|на\s+(?:улице|дворе)|за\s+(?:дверью|окном|стеной)")),
    (("山上", r"на\s+(?:горе|вершине|горах)|наверху"), ("山下|山脚", r"под\s+горой|внизу|у\s+подножия")),
    (("昨[天日晚夜]", r"вчера\w*"), ("今[天日晚夜早]", r"сегодня\w*"), ("明[天日晚早]", r"завтра\w*")),
    (("去年", r"в\s+прошлом\s+году|прошл\w+\s+год\w*"), ("今年", r"в\s+этом\s+году|нынешн\w+"), ("明年", r"в\s+(?:следующем|будущем)\s+году|через\s+год")),
    (("以前|从前|從前|过去|過去", r"раньше|прежде|когда-то"), ("现在|現在|如今", r"теперь|сейчас|ныне")),
    (("早[上晨]|清晨", r"утр\w*"), ("中午", r"в\s+полдень|полдень|дн[её]м"), ("晚上|傍晚", r"вечер\w*|ноч\w*")),
    (("白天|白日", r"дн[её]м|день"), ("晚上|夜[里裡晚间間]", r"ноч\w*|вечер\w*")),
    (("春[天日]", r"весн\w*"), ("夏[天日]", r"лет(?:ом|о)"), ("秋[天日]", r"осен\w*"), ("冬[天日]", r"зим\w*")),
    (("男(?:的|人|孩|子|生)?", r"мужчин\w*|мальчи\w*|пар(?:ень|ни|ня)|юнош\w*"), ("女(?:的|人|孩|子|生)?", r"женщин\w*|девуш\w*|девоч\w*")),
    (("哥哥|兄长|大哥|老大", r"старш\w*"), ("弟弟|老二|二弟", r"младш\w*")),
    (("姐姐|大姐", r"старш\w*"), ("妹妹|小妹", r"младш\w*")),
    (("大的|年长的", r"больш\w+|старш\w*"), ("小的|年幼的", r"маленьк\w+|меньш\w+|младш\w*")),
    (("父亲|父親|爸爸|爹", r"от(?:ец|ц\w+)|пап\w+"), ("母亲|母親|妈妈|媽媽|娘(?!娘)", r"мат(?:ь|ер\w+)|мам\w+")),
    (("丈夫|老公", r"муж\w{0,3}"), ("妻子|老婆", r"жен(?:а|ы|е|у|ой)")),
    (("儿子|兒子", r"сын\w*"), ("女儿|女兒", r"доч\w*")),
    (("师父|師父|师傅|老师|老師", r"учител\w+|наставник\w*|мастер\w*"), ("徒弟|弟子|学生|學生", r"учени\w+")),
    (("老人|老头|老頭", r"стари\w+"), ("孩子|小孩|年轻人", r"реб[её]н\w+|дет\w+|молод\w+")),
    (("我们|我們|我方|我军", r"мы|нас|нам|у\s+нас|наш\w*"), ("他们|他們|敌人|敵人|敌军", r"они|их|им|у\s+них|враг\w*|противник\w*")),
    (("我(?![们們])", r"я|мне|меня"), ("你(?![们們])", r"ты|тебе|тебя|вы|вам|вас"), ("他(?![们們])", r"он|ему|него"), ("她(?![们們])", r"она|ей|не[её]")),
    (("城[里裡]|城市", r"в\s+городе|город\w*"), ("乡下|鄉下|村[里裡]|城外", r"в\s+деревне|дерев\w+|за\s+городом|сел\w+")),
    (("一[个個](?=叫|姓|是|在|说|去|想)", r"один|одного|одному|первый"), ("另一?[个個]", r"другой|другого|другому|второй")),
    (("有[钱錢]的", r"богат\w*|деньг\w*|с\s+деньгами"), ("有力的|没钱的|沒錢的", r"сил\w*|бедн\w*|без\s+денег")),
)
# What is said of each: the sign and any word for it.
_SAID = (
    ("山(?![上下脚洞])", r"гор(?!од|ел|ьк|яч)\w*"), ("河|江(?!湖)", r"рек\w*|речк\w*"), ("湖(?!人)", r"оз[её]р\w*"), ("海", r"мор(?!оз)\w+"), ("森林|树林|樹林", r"лес\w*|рощ\w*"), ("田", r"пол[еяю]\w*"),
    ("[桥橋]", r"мост\w*"), ("路", r"дорог\w*|троп\w*"), ("悬崖|懸崖|峭壁", r"обрыв\w*|пропаст\w*|ут[её]с\w*|скал\w*"), ("墙|牆", r"стен\w*"), ("[门門](?!派)", r"двер\w*|ворот\w*"), ("窗", r"ок(?:но|на|он|нам|ном)\w*"),
    ("[剑劍]", r"меч\w*"), ("刀", r"сабл\w*|нож\w*|клин\w*|тесак\w*"), ("[枪槍]", r"копь\w*|пик\w*|пистолет\w*|ружь\w*"), ("弓", r"лук\w*"), ("盾", r"щит\w*"), ("棍|棒", r"палк\w*|посох\w*|шест\w*|дубин\w*"),
    ("[书書](?!生|房|包)", r"книг\w*|книж\w*"), ("[笔筆]", r"кист\w*|ручк\w*|карандаш\w*|перо"), ("伞|傘", r"зонт\w*"), ("灯|燈", r"фонар\w*|ламп\w*|светильник\w*"),
    ("虎", r"тигр\w*"), ("狼", r"волк\w*|волч\w*"), ("狗|犬", r"соба\w*|п[её]с\w*|пс\w+"), ("猫|貓", r"кот\w*|кош\w*"), ("马(?!上|车)|馬(?!上|車)", r"лошад\w*|кон[ьяюеи]\w*|верхом|скакун\w*"), ("马车|馬車|[车車]", r"повозк\w*|экипаж\w*|карет\w*|телег\w*|машин\w*"),
    ("牛", r"бык\w*|коров\w*|вол\w{0,3}"), ("羊", r"ов\w+|баран\w*|коз\w*"), ("[龙龍]", r"дракон\w*"), ("[凤鳳]", r"феникс\w*"), ("蛇", r"зме\w+"), ("[鸡雞]", r"кур\w*|петух\w*"), ("[鱼魚]", r"рыб\w*"),
    ("酒", r"вин\w*|водк\w*"), ("茶", r"ча(?:й|я|ю|ем|е)"), ("[饭飯]", r"ел\w?|поел\w*|рис\w*|еда|еду|обед\w*|пообед\w*"), ("肉", r"мяс\w*"), ("菜", r"овощ\w*|блюд\w*"), ("水", r"вод\w+"),
    ("种花|種花|种树|種樹|播种|播種", r"саж\w*|посад\w*|се[яю]\w*|посе\w*"), ("月", r"лун\w*"),
    ("雨", r"дожд\w*"), ("雪", r"снег\w*|снеж\w*"), ("晴", r"ясн\w*|солнеч\w*|солнц\w*"), ("[阴陰]天", r"пасмурн\w*|хмур\w*"), ("风|風", r"вет\w+"), ("雾|霧", r"туман\w*"),
    ("[红紅]", r"красн\w*|ал\w{2,3}|багр\w*"), ("黑", r"ч[её]рн\w*"), ("白(?!天|日)", r"бел\w*"), ("[蓝藍]", r"син\w+|голуб\w*"), ("[绿綠]", r"зел[её]н\w*"), ("[黄黃]", r"ж[её]лт\w*"),
    ("哭", r"плак\w*|плач\w*|заплак\w*|расплак\w*|рыда\w*|зарыда\w*"), ("笑", r"сме[яй]\w*|засме\w*|рассме\w*|улыб\w*|хохот\w*|захохот\w*"), ("死了?", r"умер\w*|м[её]ртв\w*|погиб\w*|скончал\w*"), ("活着|活著", r"жив\w*"),
    ("睡", r"спа\w+|спит|спят|заснул\w*|усну\w*"), ("练功|練功|练剑|修炼", r"трен\w*|упражн\w*|практик\w*|соверш\w*"), ("读书|讀書|学习|學習|上学", r"учи\w*|читал?\w*|занима\w*"), ("工作|干活|幹活|上班", r"работ\w*|труд\w*"),
    ("起身|站[起着著了]", r"встал\w*|вста[её]т|поднял\w*|сто[яи]\w*"), ("坐下|坐[着著]", r"сел\w*|сад\w*|сид\w*|усел\w*|присел\w*"), ("躺", r"леж\w*|л[её]г\w*"), ("跪", r"колен\w*"),
    ("进[门门来去屋]|進[門來去屋]", r"в(?:о|ъ)?(?:ш[её]л|шл|ход|бе[гж])\w*"), ("出[门门来去]|出[門來去]", r"вы(?:ш[её]л|шл|ход|бе[гж])\w*|уход\w*"), ("上山", r"подн\w+|взби\w*|восход\w*|взош\w*"), ("下山", r"спус\w+|сош\w*|сход\w*"),
    ("唱歌|唱", r"пе(?:л|ла|ли|ть|сн)\w*|по[её]т|поют|запе\w*"), ("跳舞", r"танц\w*|пляс\w*"), ("种地|種地|耕", r"пах\w*|пол[ея]\w*|земл\w*"), ("织布|織布", r"тка\w*|тк[её]т|пря\w*"), ("做[饭飯]", r"готов\w*|стряп\w*|вари\w*"), ("打猎|打獵", r"охот\w*"),
    ("赢了?|胜|勝", r"победи\w*|выигра\w*"), ("输了?|輸了?|败|敗", r"проигр\w*|пораж\w*"), ("买|買", r"купи\w*|покуп\w*"), ("卖|賣", r"прода\w*"), ("点头|點頭", r"кив\w*"), ("[摇搖][头頭]", r"покача\w*|мот\w*|помот\w*"),
    ("高兴|高興|开心|開心", r"рад\w*|обрад\w*|весел\w*|счаст\w*"), ("难过|難過|伤心|傷心|悲", r"груст\w*|печал\w*|горе\w*|расстро\w*"), ("生气|生氣|大怒", r"рассерд\w*|серди\w*|разозл\w*|злил\w*|гнев\w*|зол|зла"), ("害怕|怕", r"бо[яи]\w*|испуг\w*|страш\w*|страх\w*"),
    ("高(?!兴|興)", r"высок\w*"), ("矮|低", r"низ(?!м)\w*|невысок\w*"), ("胖", r"толст\w*|полн\w*"), ("瘦", r"худ\w*|тощ\w*"), ("热|熱", r"жар\w*|горяч\w*|тепл\w*"), ("冷", r"холод\w*|мороз\w*|м[её]рз\w*"),
    ("聪明|聰明", r"умн\w*|ум[её]н|сообраз\w*|смышл\w*"), ("笨|愚", r"глуп\w*|туп\w*"), ("富", r"богат\w*"), ("[穷窮]", r"бедн\w*|беден|нищ\w*"), ("强|強", r"сильн\w*|сил[её]н|крепк\w*"), ("弱", r"слаб\w*"), ("美|漂亮", r"крас[аи]\w*|прекрасн\w*"), ("丑|醜", r"некрасив\w*|урод\w*|безобраз\w*"),
    ("出[钱錢]", r"деньг\w*|денег|плат\w*"), ("出力", r"сил\w*|помога\w*|труд\w*"), ("金", r"золот\w*"), ("[银銀]", r"серебр\w*"), ("火", r"ог[оно]н\w*|плам\w*"), ("冰", r"л[её]д\w*|ледян\w*|льд\w*"),
    ("姓王", r"Ван\w{0,3}"), ("姓李", r"Ли"), ("姓[张張]", r"Чжан\w{0,3}"), ("姓[刘劉]", r"Лю"), ("姓[陈陳]", r"Чэн\w{0,3}"), ("姓[赵趙]", r"Чжао"), ("姓[杨楊]", r"Ян\w{0,3}"), ("姓林", r"Линь|Лин\w"), ("姓周", r"Чжоу"), ("姓[吴吳]", r"У"),
    ("医生|醫生|大夫", r"врач\w*|доктор\w*|лекар\w*"), ("将军|將軍", r"генерал\w*|полководц\w*|полководец"), ("商人", r"купц\w*|купец|торговц\w*|торговец"), ("和尚", r"монах\w*"), ("农民|農民|农夫", r"крестьян\w*"), ("老师|老師", r"учител\w*"),
    ("一", r"од(?:ин|на|но|ного|ну|ной)"), ("[两兩二]", r"дв(?:а|е|ух|ое|умя)"), ("三", r"тр(?:и|[её]х|ое)"), ("四", r"четыр\w*|четвер\w*"), ("五", r"пят[ьиеё]\w*"),
)
_BREAK = re.compile("[，,；;。！？]")
_PART = re.compile(r"[,;.!?]|(?<!\w)(?:а|и|но|зато|тогда\s+как)(?!\w)|\s[—–]\s", re.IGNORECASE)
_NEGATIVE = re.compile("[不没沒别別未]")
_ANOTHER = re.compile("[像如比把被让讓给給对對跟和与與]")
_NOT = re.compile(r"(?<!\w)(?:не|нет|ни)(?!\w)", re.IGNORECASE)


@cache
def _frames() -> list[list[tuple[re.Pattern[str], re.Pattern[str]]]]:
    return [[(re.compile(here), _word(words)) for here, words in frame] for frame in _FRAMES]


@cache
def _framed() -> re.Pattern[str]:
    return re.compile("|".join(here for frame in _FRAMES for here, _ in frame))


@cache
def _said() -> list[tuple[re.Pattern[str], re.Pattern[str]]]:
    return [(re.compile(here), _word(words)) for here, words in _SAID]


def _word(words: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w)(?:{words})(?!\w)", re.IGNORECASE)


def _only(word: re.Pattern[str], parts: list[str]) -> int | None:
    """The number of the only part with the word."""
    where = [number for number, part in enumerate(parts) if word.search(part)]
    return where[0] if len(where) == 1 else None


def _sides(first: str, second: str) -> tuple[re.Pattern[str], re.Pattern[str], str, str] | None:
    """The Russian words for what two clauses of the original are about, when they are set side by side."""
    for frame in _frames():
        about = [[(number, found[0]) for number, (here, _) in enumerate(frame) if (found := here.search(clause))] for clause in (first, second)]
        if len(about[0]) == len(about[1]) == 1 and (one := about[0][0])[0] != (other := about[1][0])[0]:
            return frame[one[0]][1], frame[other[0]][1], one[1], other[1]
    return None


def _denied(rest: list[str], parts: list[str], here: int, there: int) -> str | None:
    """我不去，你去 as «я пойду, а ты нет»: the part with a denial of the other side."""
    bare = [re.sub("[不没沒 就也都会會想要能可以了我你他她]", "", clause) for clause in rest]
    negative = [_NEGATIVE.search(clause) is not None for clause in rest]
    if negative[0] == negative[1] or not bare[0] or bare[0] != bare[1]:
        return None
    said = [_NOT.search(parts[place]) is not None for place in (here, there)]
    return parts[there if said[1] else here].strip().lower() if said == negative[::-1] else None


def crossed(source: str, translation: str) -> str | None:
    """The remark on two things that changed places, None when they stand where the original has them."""
    clauses = [part for part in _BREAK.split(source) if part.strip()]
    if not 2 <= len(clauses) <= 8:
        return None
    parts: list[str] | None = None
    framed = [len(clause) <= 16 and _framed().search(clause) is not None for clause in clauses]
    for (first, one), (second, other) in pairwise(zip(clauses, framed, strict=True)):
        if not one or not other or _ANOTHER.search(first + second) or (sides := _sides(first, second)) is None:
            continue
        rest = [first.replace(sides[2], " ", 1), second.replace(sides[3], " ", 1)]
        if parts is None:
            parts = [part for part in _PART.split(translation) if part.strip()]
        here, there = _only(sides[0], parts), _only(sides[1], parts)
        if here is None or there is None or here == there:
            continue
        if (denied := _denied(rest, parts, here, there)) is not None:
            return f"В оригинале «{first.strip()}» и «{second.strip()}», а в переводе отрицание у другого: «{denied}»."
        if _NEGATIVE.search(first + second):
            continue
        own = [[(sign[0], word) for one, word in _said() if (sign := one.search(clause)) and not one.search(other)] for clause, other in (rest, rest[::-1])]
        moved = [[sign for sign, word in words if _only(word, parts) == place] for words, place in zip(own, (there, here), strict=True)]
        kept = [sign for words, place in zip(own, (here, there), strict=True) for sign, word in words if word.search(parts[place])]
        if moved[0] and moved[1] and not kept:
            return f"В оригинале «{first.strip()}» и «{second.strip()}», а в переводе они поменялись местами."
    return None
