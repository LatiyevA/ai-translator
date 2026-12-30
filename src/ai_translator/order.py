"""What comes first and what was never denied: 先吃饭再洗澡 as «сначала вымойся, потом поешь», 他认识她 as «он с ней не знаком»."""

import re
from functools import cache

from .numerals import characters

# What is done, and the beginnings of the words for it.
_DEEDS = (
    ("吃早饭|吃午饭|吃晚饭|吃饭|吃点东西|吃东西|吃完", "по?ем|по?ел|поеш|поес|ешь|есть|еда|еды|еду|перекус|обед|пообед|отобед|завтрак|позавтр|ужин|поужин|куша|покуша"),
    ("吃药|服药", "лекарств|табл|пилюл"), ("洗澡|沐浴", "ванн|душ|мы[лтвеё]|мо[йею]|вымо|вымы|помо|помы|купа|искупа|омы"), ("洗手|洗了手|洗完手", "мы[лтвеё]|мо[йею]|вымо|вымы|помо|помы|рук"),
    ("洗脸", "умы|умо|мы[лтвеё]|лиц"), ("睡觉|睡一觉|睡一会儿", "спа|спи|посп|сон|сна|высп|усн|засн|лож|лечь|ляг|л[её]г|вздрем"), ("休息", "отдо|отды|передо|перед[ыо]"),
    ("喝茶", "чай|чая|чаю"), ("喝酒", "вин|выпи|пить|пь[её]|пил"), ("喝水", "вод|пить|попи|выпи|напи"), ("喝汤", "суп|бульон|пох[лл]"),
    ("换衣服|穿衣服|穿好衣服", "пере?оде|оде|одё|платье|одежд"), ("写作业|做作业", "урок|домашн|задан"), ("写信", "письм|пиш|напи"), ("看书|读书", "чита|почита|книг|учи|учё"),
    ("付钱|给钱|交钱|付款", "плат|заплат|оплат|распла|деньг|рассч"), ("交货|给货|拿货", "товар|груз"), ("救人", "спас|люд"), ("杀人|杀了他|杀他|杀", "уби|убь|кон[чш]|прикон"),
    ("关门", "закр|запер|запр|затвор"), ("开门", "откр|отвор|отпер|отпир"), ("点灯|开灯", "ламп|свет|огонь|заж"), ("回家", "дом|верн|возвр"), ("上学", "школ|уч"), ("上班|工作|干活", "работ|служб|труд|дел"),
    ("坐下", "сад|сяд|сел|присе|прися|усе"), ("动手", "нап[ао]|удар|рук|драк"), ("说话|开口", "говор|сказ|заговор|рот"), ("道歉", "извин|прощ"), ("结婚|成亲", "жен|замуж|свадьб|брак|пожен"),
    ("买菜|买东西", "куп|покуп|магаз|рын|прод"), ("做饭", "готов|стря|свар|вар"), ("打扫", "убер|убир|уборк|подмет|приб"), ("练剑|练功|修炼", "трен|упраж|практ|меч|культив|соверш"), ("治伤|疗伤|治病", "леч|рану|раны|исцел|вылеч"),
    ("报仇", "мст|мщ|отом|мест"), ("救他|救她", "спас"), ("哭", "плак|плач|рыда|слез|слёз"), ("笑", "смея|улыб|хохо|смех|рассме"), ("打雷", "гром|грем|гроз"), ("下雨", "дожд"), ("下雪", "снег"), ("刮风", "вет"),
    ("敲门", "сту[кч]|посту[кч]"), ("进去|进门|进屋|进来", "вош|вхо|войд|войт|зайд|зайт|заш[её]?л|захо"), ("出门|出去|离开", "выш|вых|выйд|выйт|уйд|уйт|уш[её]?л|ухо"), ("穿鞋", "обу|обув"), ("脱鞋", "разу|разув"), ("挖坑", "яму|ям|коп|рыт|выры"),
    ("埋人|埋了", "хоро|зары|закоп"), ("签字|签合同|签约", "подпи"), ("验货|检查|看货", "провер|осмотр|посмотр"), ("报名", "запис|заяв"), ("考试", "экзам|сда"), ("订婚|定亲", "помол|обруч"), ("提亲", "сват"), ("审问|审讯", "допр"),
    ("打电话", "звон|позвон|телефон"), ("报警", "полиц"), ("烧水", "вскип|кипя|вод"), ("泡茶|沏茶", "завар|чай|чаю"), ("磨刀", "точ|нат|нож"), ("砍柴", "дров|руб|наруб"), ("喂马|喂狗", "корм|накорм|покорм"), ("收拾行李|收拾东西", "собир|собер|собра|вещ|чемод"),
    ("排队", "очеред"), ("买票", "билет"), ("上车", "сад|сяд|сел|машин"), ("交代|嘱咐", "нака|распоряд|велел"), ("自首", "повин|сда[лт]"), ("离婚", "разв"), ("搬家", "переез|перее"), ("上香|拜佛|磕头", "благовон|помол|поклон|свеч"),
)
_FIRST = re.compile(r"(?<!\w)(?:сначала|сперва|вначале|поначалу|прежде)(?!\w)", re.IGNORECASE)
_THEN = re.compile(r"(?<!\w)(?:потом|затем|после|дальше|следом)(?!\w)", re.IGNORECASE)


@cache
def _order() -> re.Pattern[str]:
    deed = "|".join(sorted((word for words, _ in _DEEDS for word in words.split("|")), key=len, reverse=True))
    return re.compile(f"先(?:去|好好|来|把)?(?P<one>{deed})[了过完好]?[，,]?(?:然后|接着|之后|随后|再|后|才)(?:再|去|又|才|是)*(?P<two>{deed})")


def _stems(name: str) -> str:
    return next(stems for words, stems in _DEEDS if name in words.split("|"))


def changed_order(source: str, translation: str) -> tuple[int, int, str] | None:
    """Where the simplified ``source`` has two deeds that the translation puts in the other order, and its first one."""
    if source.count("先") != 1 or (found := _order().search(source)) is None:
        return None
    one, two = (re.compile(rf"(?<!\w)(?:{_stems(found[name])})\w*", re.IGNORECASE) for name in ("one", "two"))
    # «Он вошёл и потом постучал» names no first deed, and still puts them so.
    begins = first.end() if (first := _FIRST.search(translation)) is not None else 0
    if (then := _THEN.search(translation, begins)) is None or _FIRST.search(translation, then.end()) or first is None and then[0].lower() == "после":
        return None
    before = re.split(r"[.!?…\n]", translation[begins:then.start()])[-1] if first is None else translation[begins:then.start()]
    after = re.split(r"[.!?…\n]", translation[then.end():])[0]
    if (written := two.search(before)) is None or one.search(before) or one.search(after) is None or two.search(after):
        return None
    return found.start(), found.end(), written[0].lower()


# What the original states, and the same with «не». Rhetorical words, conditions and «only» turn a phrase round by themselves.
_STATED = (
    ("认识|认得", r"зна(?:ю|ешь|ет|ем|ете|ют|л|ла|ли)|знаком\w*"), ("知道", r"зна(?:ю|ешь|ет|ем|ете|ют|л|ла|ли)"), ("同意|答应", r"соглас\w*"), ("喜欢(?=[我你他她它这那了,，。！]|$)", r"нрав\w+|люб(?:лю|ишь|ит|им|ите|ят|ил|ила|или)"),
    ("相信", r"(?:по)?вер(?:ю|ишь|ит|им|ите|ят|ил|ила|или)"), ("记得", r"помн(?:ю|ишь|ит|им|ите|ят|ил|ила|или)"), ("(?:听懂|明白|懂)了", r"понял[аи]?|понимаю|понимает"), ("看见了|看到了", r"(?:у)?видел[аи]?|вижу|видит"),
    ("听见了|听到了", r"(?:у)?слышал[аи]?|слышу|слышит"), ("死了", r"умер(?:ла|ли)?|погиб(?:ла|ли)?"), ("[他她们]来了", r"приш(?:[её]л|ла|ли)|приехал[аи]?"), ("睡着了", r"(?:у|за)снул[аи]?|спал[аи]?|спит"), ("醒了|醒来", r"проснул\w+|очнул\w+"),
    ("哭了|哭起来", r"(?:за)?плакал\w*|плачет"), ("赢了", r"выиграл[аи]?|победил[аи]?"), ("输了", r"проиграл[аи]?"), ("受了?伤", r"ранен[аы]?|пострадал[аи]?|поранил\w*"), ("后悔", r"(?:по)?жале\w+|раска\w+"), ("害怕", r"бо(?:юсь|ится|имся|ятся|ял\w+)|испуг\w+"),
    ("忘了|忘记了?|忘掉", r"забы(?:л|ла|ли|ла|ть)"), ("(?:门|箱子|柜子).{0,2}锁(?:着|上了|了)|锁着门", r"запер(?:т|та|л|ла|ли|то|ты)|заперт\w*"), ("(?:很|太|真|非常|十分)高兴", r"рад[аы]?|обрадовал\w*|довол(?:ен|ьна|ьны)"), ("(?:很|太|真|非常|十分)累", r"устал[аи]?"),
    ("成功了", r"удал\w+|получил\w+"), ("结婚了|成亲了", r"женат\w*|замужем|поженил\w*|женил\w*"),
)
_TURNS = re.compile("保持|始终|坚持|一如既往|照旧|如初|[不没沒无無未别莫勿休非否难難才只除少懒谁哪怎岂甚何前直等刚另先?？吗么呢若假]|后(?!悔)|以为|当作|差点|险些|如果|要是|的话|要|拒绝|放弃|停止|终于|第一次|从来|从未|本来|原来|原本|好像|似乎|即使|就算|虽|但|可是|却|反")
_TURNED = re.compile(r"[?？]|(?<!\w)(?:если|пока|чтобы|бы|хоть|хотя|раньше|прежде|больше|разве|едва|только|ещё|еще|ни|никак\w*|никогда|никто|ничего|нет|но|будто|почти|вряд|столь|так|уже)(?!\w)", re.IGNORECASE)


# «Не был с ней знаком», but not «не сразу увидел» or «не удержалась и заплакала».
_BETWEEN = r"(?:был[аио]?|с|со|н?им|н?ей|ними|меня|мне|тебе|тебя|его|е[её]|их|в|во|на|это|этого|этому|об|о|н[её]м|уже|с?мог\w*|стал[аио]?|хотел[аио]?|очень|особенно|совсем|вовсе)"


@cache
def _statements() -> list[tuple[frozenset[str], re.Pattern[str], re.Pattern[str], re.Pattern[str]]]:
    return [(characters(stated), re.compile(stated), re.compile(rf"(?<!\w)не\s+(?:{_BETWEEN}\s+){{0,3}}(?:{verb})(?!\w)", re.IGNORECASE), re.compile(rf"(?<!\bне )(?<!\w)(?:{verb})(?!\w)", re.IGNORECASE))
            for stated, verb in _STATED]


_NEVER = re.compile(r"(?<!\w)(?:так\s+(?:\w+\s+){0,2}и\s+не|ни\s+разу\s+(?:\w+\s+){0,2}не)\s+(?!\w+(?:в|вши|вшись|ясь|яя?)(?!\w))\w+", re.IGNORECASE)
_NOTHING_CAME = re.compile("[不没沒无無未非别別莫勿难難忘失空缺绝絕拒禁瞒瞞只仍还還白徒休免欠丢丟默黄败敗否甭？?吗]|保持|坚持|始终|每|总|都|一直")


def never_after_all(source: str, translation: str) -> str | None:
    """他终于来了 as «он так и не пришёл»: a denial that no word of the original explains."""
    if len(source) > 60 or _NOTHING_CAME.search(source) or (written := _NEVER.search(translation)) is None:
        return None
    return written[0].lower()


def added_negation(source: str, translation: str) -> tuple[int, int, str] | None:
    """Where the simplified ``source`` states what the translation denies, and the words of the denial."""
    if len(source) > 40 or len(translation) > 200 or len(re.findall(r"(?<!\w)не(?!\w)", translation, re.IGNORECASE)) != 1 or _TURNS.search(source) or _TURNED.search(translation):
        return None
    printed = frozenset(source)
    for signs, stated, denied, said in _statements():
        if not signs.isdisjoint(printed) and (found := stated.search(source)) and (written := denied.search(translation)) and not said.search(translation[:written.start()] + translation[written.end():]):
            return found.start(), found.end(), written[0].lower()
    return None
