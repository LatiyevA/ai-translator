"""Two sides of a phrase that changed places: who is older than whom, from where to where, what is better than what and who alone knew."""

import re
from functools import cache

_WHO = {"我": ("я", "меня", "мною|мной"), "你": ("ты|вы", "тебя|вас", "тобой|вами"), "您": ("вы", "вас", "вами"), "他": ("он", "него|его", "ним|им"), "她": ("она", "н?е[её]", "ней|нею"),
        "我们": ("мы", "нас", "нами"), "你们": ("вы", "вас", "вами"), "他们": ("они", "них|их", "ними")}
_PERSON = "(?:[我你他]们|[我你您他她](?!们))"
_MORE = (
    ("大|年长", "старше|больше"), ("小|年轻", "младше|моложе|меньше"), ("高", "выше"), ("矮|低", "ниже"), ("强|厉害|有力气", "сильнее|мощнее|лучше|искуснее"), ("弱", "слабее"), ("快", "быстрее|скорее"),
    ("慢", "медленнее"), ("聪明", "умнее|сообразительнее|смышл[её]нее"), ("笨|傻|蠢", "глупее|тупее"), ("早", "раньше"), ("晚", "позже|позднее"), ("多", "больше"), ("少", "меньше"), ("重", "тяжелее"), ("轻", "легче"),
    ("好", "лучше"), ("差|坏", "хуже"), ("有钱|富", "богаче"), ("穷", "беднее"), ("漂亮|美|好看", "красивее|прекраснее|краше"), ("丑", "уродливее|страшнее"), ("胖", "толще|полнее"), ("瘦", "худее|тоньше|стройнее"),
    ("勇敢|大胆", "храбрее|смелее|отважнее"), ("紧张", "напряж[её]ннее"), ("清楚|明白", "лучше|яснее"), ("远", "дальше"), ("近", "ближе"), ("老", "старше|старее"), ("着急|急", "нетерпеливее"),
)
_THAN = re.compile(f"({_PERSON})(?:都|也|还|却|确实|的确|其实)?比({_PERSON})(?!的)(?:都|更|还|要|可)*(?:跑得|走得|长得|来得|学得|说得|看得|懂得|知道得|吃得)?({'|'.join(sign for sign, _ in _MORE)})")
# From where to where; each place with the forms after «из» and after «в».
_PLACES = (
    ("[东東](?:[边邊面方]|(?=[到往向至]|$|[，。]))", r"восток\w*", r"восток\w*"), ("西(?:[边邊面方]|(?=[到往向至]|$|[，。]))", r"запад\w*", r"запад\w*"), ("南(?:[边邊面方]|(?=[到往向至]|$|[，。]))", r"юг\w*", r"юг\w*"),
    ("北(?:[边邊面方]|(?=[到往向至]|$|[，。]))", r"север\w*", r"север\w*"), ("左(?:[边手]|(?=[到往向至]|$|[，。]))", "лев\\w+", "лев\\w+|лево"), ("右(?:[边手]|(?=[到往向至]|$|[，。]))", "прав\\w+", "прав\\w+|право"),
    ("屋里|屋内|房间里|房里|家里", r"дома|комнаты|хижины|помещения", r"дом\w*|комнат\w*|хижин\w*"), ("屋外|门外|外面|院子里?", r"улицы|двора|мороза", r"улицу|двор|мороз|крыльц\w*"),
    ("山上|山顶", r"гор\w*|вершин\w*", r"гор\w*|вершин\w*"), ("山下|山脚", r"подножия|долины|низины", r"подножи\w*|долин\w*|низин\w*"), ("城里|城市|城中", r"города", r"город\w*"), ("乡下|村里|村子|农村", r"деревни|села", r"деревн\w*|сел\w*"),
    ("城外", r"пригорода|предместья", r"пригород\w*|предместь\w*"), ("楼上", r"верхн\w+", r"верхн\w+|наверх"), ("楼下", r"нижн\w+", r"нижн\w+|вниз"), ("学校", r"школы", r"школ\w*"), ("家", r"дома", r"дом\w*"),
    ("头", r"головы|макушки|темени", r"голов\w*|макушк\w*"), ("脚", r"ног|пят\w*", r"ног|пят\w*"), ("早上?|清晨", r"утра", r"утра"), ("晚上?|深夜", r"вечера|ночи", r"вечера|ночи"), ("春天?", r"весны", r"весны"), ("秋天?", r"осени", r"осени"),
    ("天上", r"неба|небес", r"неб\w*"), ("地上|地下|人间", r"земли", r"земл\w*"), ("森林|树林|林子里?", r"леса", r"лес\w*"), ("河边|河岸", r"реки|берега", r"рек\w*|берег\w*"), ("床上", r"постели|кровати", r"постель|кровать"),
    ("地板", r"пола", r"пол"), ("椅子上?", r"стула|кресла", r"стул|кресло"), ("客厅", r"гостиной", r"гостин\w*"), ("厨房", r"кухни", r"кухн\w*"), ("卧室", r"спальни", r"спальн\w*"), ("书房", r"кабинета", r"кабинет\w*"),
    ("医院", r"больницы", r"больниц\w*"), ("车站|火车站", r"вокзала|станции", r"вокзал\w*|станци\w*"), ("公司", r"офиса|компании|фирмы", r"офис\w*|компани\w*"), ("宗门|门派", r"секты|школы|клана", r"сект\w*|школ\w*"), ("洞里|洞中|山洞", r"пещеры", r"пещер\w*"),
)
_ROAD = re.compile("[从從自由]([^，。！？；从到]{1,5}?)(?:一路|一直|慢慢|飞快地?|急忙|匆匆)?(?:跑|走|飞|搬|逃|赶|来|回|爬|传|吹|滚|冲|退|移|掉|摔|落|找|忙|打量|看|数|变)?(?:到|至|往|向|进)了?([^，。！？；的]{1,4})")
# What a person would choose; the words stand on both sides of «чем».
_CHOSEN = (
    ("死", r"(?:по)?(?:умер|умир|гиб|смерт)\w*"), ("[投归]?降|认输", r"сда\w+|капитул\w*|покори\w*"), ("跪", r"\w*колен\w*"), ("站", r"сто[яй]\w*|стоя"), ("等", r"\w*жд\w+|ждать"), ("战|打|拼|搏", r"сраз\w*|сраж\w*|бит\w*|бой\w*|драт\w*|бо[её]\w*|рискн\w*"),
    ("逃|跑", r"\w*беж\w*|бег\w*"), ("饿", r"голод\w*"), ("求", r"прос\w+|умол\w*|попрош\w*"), ("走|离开", r"уй\w+|уход\w*|уш\w+|уезж\w*|уех\w*"), ("留", r"ост[ао]\w*"), ("说", r"сказ\w*|говор\w*"), ("信", r"\w*вер\w+"), ("哭", r"плак\w*|плач\w*"),
    ("睡", r"\w*сп[аи]\w*"), ("吃", r"есть|съе\w*|поес\w*"), ("喝", r"пить|выпи\w*"), ("嫁", r"замуж\w*"), ("骗", r"обман\w*|\w*лга\w*"), ("放弃", r"сда\w+|отказ\w*|брос\w*"), ("受苦|受罪", r"страда\w*|муч\w*"), ("干活|工作", r"работ\w*|труд\w*"), ("杀", r"уби\w*"), ("输", r"проигр\w*"),
)
_RATHER = re.compile("(?:宁可|宁愿|宁肯|宁)([^，。！？]{1,8})[，,]?(?:也|都)?(?:不|决不|绝不|不愿|不肯|不想)([^，。！？]{1,8})")
_INSTEAD = re.compile("与其([^，。！？]{1,8})[，,]?(?:还|倒|真)?不如([^，。！？]{1,8})")
_BETTER = re.compile(r"(?<!\w)(?:лучше|скорее|предпоч\w+|охотнее)(?!\w)([^.!?;]*?)(?<!\w)(?:чем|нежели)(?!\w)([^.!?;]*)", re.IGNORECASE)
# What one person alone does or everybody but one.
_DOES = (
    ("知道|知情", r"знал\w*|зна(?:ет|ют)|известно"), ("来了?|到了", r"приш\w+|прибы\w+|яви\w+|приех\w+"), ("活着|活下来|幸存|生还", r"выжи\w+|уцеле\w+|жив\w*|спас\w+"), ("去了?", r"пош[её]л|пошл\w+|поех\w+|отправи\w+"), ("走了|离开了?", r"уш[её]л|ушл\w+|уех\w+"), ("死了", r"умер\w*|погиб\w*"),
    ("相信|信", r"\w*вери\w*"), ("看见|看到", r"\w*вид\w+|замет\w+"), ("笑了?", r"\w*сме\w+|улыб\w+"), ("明白|懂", r"\w*пон\w+"), ("会", r"уме\w+"), ("喜欢", r"\w*люб\w*|нрави\w*"), ("睡了|睡着", r"спа\w+|спит|спят|заснул\w*|уснул\w*"), ("同意", r"соглас\w+"),
)
_ONLY = re.compile(f"(?:只有({_PERSON})(?:一个人|自己)?|除了({_PERSON})(?:以外|之外)?[，,]?(?:没有?人|谁[也都](?=[不没]))(?:能)?)([^，。！？]{{0,8}})")
_ALL_BUT = re.compile(f"除了({_PERSON})(?:以外|之外)?[，,]?(?:大家|所有人|别人|其他人|人人|谁)?都(?!不|没)([^，。！？]{{0,8}})")
_HAS_NOT = re.compile(r"(?<!\w)(?:не|ни|нет|никто|никому|никого)(?!\w)", re.IGNORECASE)
_THOUGHTS = (
    ("怕|害怕|担心|生怕", r"бо[яи]\w*|опаса\w*|испуг\w*|пережив\w*|беспоко\w*|волнов\w*"), ("以为|觉得|认为", r"дума\w*|реши\w*|счита\w*|казал\w*|каж\w*|полага\w*"), ("知道", r"зна\w+"), ("相信", r"\w*вери\w*"), ("希望|盼着", r"наде\w*|хот\w+|хоч\w+"),
    ("发现", r"обнаруж\w*|замети\w*|поня\w*"), ("听说", r"\w*слыш\w*"), ("梦见", r"сни\w*|\w*сон|\w*сне"), ("看见|看到", r"\w*вид\w+"), ("怀疑", r"\w*подозр\w*|запод\w*"), ("说", r"сказа\w*|говор\w*"), ("想", r"дума\w*|хот\w+|хоч\w+"),
)
_THINKS = re.compile(f"(?:^|[，。！？“「])({_PERSON})(?:很|也|只|都|就|一直|才|总|忽然|突然)?({'|'.join(sign for sign, _ in _THOUGHTS)})({_PERSON})(?!的)")


def _one(words: str) -> str:
    return rf"(?<!\w)(?:{words})(?!\w)"


def _stated(signs: tuple[tuple[str, str], ...], text: str) -> str | None:
    """The Russian words for the only one of the signs in the text."""
    here = [words for sign, words in signs if re.search(sign, text)]
    return here[0] if len(here) == 1 else None


def _than(source: str, translation: str) -> str | None:
    if (found := _THAN.search(source)) is None or source.count("比") != 1 or found[1] == found[2] or re.search("[不没]", source):
        return None
    (one, of_one, _), (two, of_two, _) = _WHO[found[1]], _WHO[found[2]]
    more = next(words for sign, words in _MORE if re.fullmatch(sign, found[3]))
    apart = r"[^.!?;,]{0,40}"
    if re.search(rf"{_one(one)}{apart}{_one(more)}|{_one(more)}{apart}{_one(of_two)}", translation, re.IGNORECASE) or _HAS_NOT.search(translation):
        return None
    written = re.search(rf"{_one(two)}{apart}{_one(more)}{apart}(?:{_one(of_one)}|,\s+чем\s+{_one(one)})|{_one(two)}{apart}{_one(of_one)}{apart}{_one(more)}", translation, re.IGNORECASE)
    return None if written is None else f"В оригинале {found[0]}, а в переводе наоборот: «{written[0].lower()}»."


@cache
def _place(sign: str) -> tuple[str, str] | None:
    return next(((start, end) for here, start, end in _PLACES if re.search(f"^(?:{here})", sign)), None)


def _road(source: str, translation: str) -> str | None:
    found = list(_ROAD.finditer(source))
    if len(found) != 1 or (start := _place(found[0][1])) is None or (end := _place(found[0][2])) is None or start == end:
        return None
    left, into = r"(?<!\w)(?:с|со|из|от|ото|с\s+самого|с\s+самой)\s+(?:\w+(?:ого|его|ой|ей)\s+)?", r"(?<!\w)(?:до|к|ко|в|во|на|до\s+самого|до\s+самой)\s+(?:\w+(?:ого|его|ой|ей|ую|ый)\s+)?"
    # «Домой» needs no preposition.
    into = rf"(?:(?<!\w)домой(?!\w)|{into}(?:{{0}})(?!\w))"
    to_start, to_end = (into.replace("{0}", place[1]) if "дом" in place[1] else into.replace("{0}", place[1]).replace(r"(?<!\w)домой(?!\w)|", "") for place in (start, end))
    turned = re.search(rf"{left}(?:{end[0]})(?!\w)", translation, re.IGNORECASE), re.search(to_start, translation, re.IGNORECASE)
    if None in turned or re.search(rf"{left}(?:{start[0]})(?!\w)", translation, re.IGNORECASE) or re.search(to_end, translation, re.IGNORECASE):
        return None
    return f"В оригинале {found[0][0]}, а в переводе путь обратный."


def _choice(source: str, translation: str) -> str | None:
    if (found := _RATHER.search(source)) is not None:
        chosen, refused = found.groups()
    elif (found := _INSTEAD.search(source)) is not None:
        refused, chosen = found.groups()
    else:
        return None
    wanted, spurned = ("|".join(words for sign, words in _CHOSEN if re.search(sign, side)) for side in (chosen, refused))
    if (better := _BETTER.search(translation)) is None or not wanted or not spurned or not set(wanted.split("|")).isdisjoint(spurned.split("|")):
        return None
    before, after = (re.compile(_one(words), re.IGNORECASE) for words in (wanted, spurned))
    if before.search(better[1]) or after.search(better[2]) or after.search(better[1]) is None or before.search(better[2]) is None:
        return None
    return f"В оригинале {found[0]}, а в переводе выбор обратный: «{better[0].strip().lower()}»."


def _alone(source: str, translation: str) -> str | None:
    """The one who knew became the one who did not."""
    if (only := _ONLY.search(source)) is not None:
        who, deed, but = only[1] or only[2], only[3], False
        if only[1] is None and deed[:1] in ("不", "没"):
            deed = deed[1:]
        if re.search("[不没]", deed):
            return None
    elif (only := _ALL_BUT.search(source)) is not None:
        who, deed, but = only[1], only[2], True
    else:
        return None
    if (does := _stated(_DOES, deed)) is None or re.search("[？?]|吗", source):
        return None
    name, of_name, _ = _WHO[who]
    does = _one(does)
    single = rf"(?:(?<!\w)(?:только|лишь|единственн\w+|один|одна|одни)[^.!?;]{{0,12}}{_one(name)}|{_one(name)}\s+(?:один|одна|одни|единственн\w+))"
    everybody = rf"(?<!\w)(?:все|каждый|остальные)(?!\w)[^.!?;]*(?<!\w)кроме\s+{_one(of_name)}|(?<!\w)кроме\s+{_one(of_name)}[^.!?;]*(?<!\w)все(?!\w)"
    for sentence in re.split(r"[.!?…\n]", translation):
        others = re.search(everybody, sentence, re.IGNORECASE) is not None
        if not others:
            # «Он молчал, не ел, и знал об этом он один»: a denial of another clause is not his.
            sentence = next((clause for clause in re.split("[,;:]", sentence) if re.search(single, clause, re.IGNORECASE)), "")
        alone = re.search(single, sentence, re.IGNORECASE) is not None
        if alone != others and re.search(does, sentence, re.IGNORECASE) is not None:
            # «Он один не знал» is «все, кроме него, знали».
            return f"В оригинале {only[0]}, а в переводе всё наоборот." if (alone != (_HAS_NOT.search(sentence) is not None)) == but else None
    return None


def _thinker(source: str, translation: str) -> str | None:
    found = list(_THINKS.finditer(source))
    if len(found) != 1 or found[0][1] == found[0][3] or len(source) > 60:
        return None
    one, two = _WHO[found[0][1]][0], _WHO[found[0][3]][0]
    if one == two:
        return None
    thinks = next(words for sign, words in _THOUGHTS if re.fullmatch(sign, found[0][2]))
    after = r"[^.!?;,]{0,20},\s+(?:что|как|чтобы|будто)(?!\w)[^.!?;,]{0,20}"
    if re.search(rf"{_one(one)}[^.!?;,]{{0,20}}{_one(thinks)}", translation, re.IGNORECASE) or (
            written := re.search(rf"{_one(two)}[^.!?;,]{{0,12}}{_one(thinks)}{after}{_one(one)}", translation, re.IGNORECASE)) is None:
        return None
    return f"В оригинале {found[0][0].strip('，。！？“「')}, а в переводе наоборот: «{written[0].lower()}»."


_BUT = re.compile(f"不是({_PERSON})(?!的)[^，。！？]{{0,4}}[，,]?(?:而是|是)({_PERSON})(?!的)")


def _not_but(source: str, translation: str) -> str | None:
    """不是他，而是她 as «не она, а он»."""
    if (found := _BUT.search(source)) is None or found[1] == found[2]:
        return None
    one, two = ("|".join(_WHO[person]) for person in found.groups())
    written = re.search(rf"(?<!\w)не\s+{_one(two)}[^.!?;]{{0,30}}(?<!\w)а\s+(?:\w+\s+)?{_one(one)}", translation, re.IGNORECASE)
    return None if written is None else f"В оригинале {found[0]}, а в переводе наоборот: «{written[0].lower()}»."


def changed_sides(source: str, translation: str) -> str | None:
    """The remark on a phrase whose two sides changed places in the translation of the simplified ``source``."""
    if len(source) > 200 or len(translation) > 800:
        return None
    for check in (_than, _road, _choice, _alone, _thinker, _not_but):
        if (remark := check(source, translation)) is not None:
            return remark
    return None
