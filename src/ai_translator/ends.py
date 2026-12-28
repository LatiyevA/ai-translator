"""Two ends of one link that changed places: 从北京飞到上海 as «из Шанхая в Пекин», 要茶不要咖啡 as «кофе, а не чай», 把苹果换成梨 as «груши на яблоки»."""

import re
from functools import cache

from .compared import _names

_Words = list[re.Pattern[str]]
# Words that stand at the ends of a link and are not in the table of plain words.
_MORE = (
    ("北京", "пекин"), ("上海", "шанха"), ("南京", "нанкин"), ("广州", "гуанчжоу"), ("深圳", "шэньчжэн"), ("香港", "гонконг"), ("成都", "чэнду"), ("重庆", "чунцин"), ("西安", "сиан"), ("杭州", "ханчжоу"), ("苏州", "сучжоу"),
    ("武汉", "ухан"), ("天津", "тяньцзин"), ("台湾", "тайван"), ("台北", "тайбэ"), ("洛阳", "лоян"), ("长安", "чанъан"), ("开封", "кайфэн"), ("扬州", "янчжоу"), ("日本", "япон"), ("中国", "кита"), ("美国", "америк|сша|соединённ"),
    ("英国", "англи|британ"), ("法国", "франц"), ("俄国|俄罗斯", "росси"), ("德国", "герман"), ("韩国", "коре"), ("东京", "токио"), ("纽约", "нью-йорк"), ("伦敦", "лондон"), ("巴黎", "париж"), ("莫斯科", "москв"),
    ("英语|英文", "английск|по-английск|англ"), ("法语|法文", "французск|по-французск"), ("日语|日文", "японск|по-японск"), ("俄语|俄文", "русск|по-русск"), ("中文|汉语|国语", "китайск|по-китайск"), ("德语", "немецк|по-немецк"),
    ("咖啡", "коф"), ("啤酒", "пив"), ("牛奶", "молок"), ("果汁", "сок"), ("米饭", "рис"), ("面条?", "лапш"), ("苹果", "яблок|яблоч"), ("梨", "груш"), ("桃子?", "персик"), ("金", "золот"), ("银", "серебр"), ("鸡", "кур|петух"), ("鸭", "утк|утин|утят"),
    ("红", "красн|ал(?=[аоуы])"), ("蓝", "син|голуб"), ("绿", "зел"), ("白(?!天)", "бел"), ("黑", "ч[её]рн"), ("黄", "ж[её]лт"), ("穷", "бедн|нищ|голодран"), ("富", "бога|состоят"), ("一楼", "перв"), ("二楼", "втор"), ("三楼", "трет"), ("楼上", "верх"), ("楼下", "ниж"),
    ("老师", "учител|наставн"), ("朋友", "друг(?!ой|ого|ому|ая|ую|ие|их|ими?(?!\\w)|\\s+друга)|друз|прияте"), ("命", "жизн"), ("北(?!京)", "север"), ("南(?!京)", "юг|юж"), ("东(?!京)", "восто"), ("西(?!安)", "запад"),
)
_NEAR = r"(?:(?!(?:из|с|со|от|в|во|на|до|к|ко|по|под|не|а|и)\s)[\w-]+\s+){0,2}?"
_FROM = rf"(?<!\w)(?:из|с|со|от)\s+{_NEAR}"
_INTO = rf"(?<!\w)(?:ста(?:л|ла|ли|ть|нет|нут)|сделал\w*|(?:превра|обра)[щт]\w+\s+в|в|во|на|до|к|ко|по|под)\s+{_NEAR}"
_SIDES = (("左", "слева", "налево|влево"), ("右", "справа", "направо|вправо"), ("上", "сверху", "вверх|наверх|доверху"), ("下", "снизу", "вниз|донизу|книзу"), ("里", "изнутри", "внутрь"), ("外", "снаружи|извне", "наружу"))
_END = "[^，。！？；：“”从由到不没]"
_WAY = re.compile(rf"(?:从|由)(?P<one>{_END}{{1,5}}?)(?:[飞走跑坐赶搬逃回去来开驶游爬传卖运寄调转骑]|出发)?(?:车|船)?(?:到了?|去了?|往|回|变成?了?|向)(?P<two>{_END}{{1,5}}?)(?:来|去|了|的.{{0,3}})?(?=[，。！？；”]|$)")
_CHANGED = re.compile(rf"(?:把|将|用|拿)(?P<one>{_END}{{1,5}}?)(?:全|都)?(?:换|改|兑换)(?:成|为|了|做|来)?了?(?:一[^，。！？；]|几[^，。！？；])?(?P<two>{_END}{{1,5}}?)(?=[，。！？；”]|$)")
_DOES = "是|要|叫|喜欢|爱|喝|吃|说|会|想要|相信|信|去|找|怕|买|学|用|恨|选"
_YES_NO = re.compile(rf"(?P<does>{_DOES})(?:我|你|他|她)?(?P<one>[^，。！？；：“”不没别]{{1,5}})[，、](?:而|却|可|但)?(?:并|从|绝)?(?:不|没|别|不要|不是)(?P=does)(?:我|你|他|她)?(?P<two>[^，。！？；：“”不没别]{{1,5}}?)(?=[，。！？；”]|$)")
_NO_YES = re.compile(rf"(?:不|没|别|不要)(?:再)?(?P<does>{_DOES})(?:我|你|他|她)?(?P<two>[^，。！？；：“”不没别]{{1,5}})[，、](?:而|却|可|但|只|就)?(?:是)?(?P=does)(?:我|你|他|她)?(?P<one>[^，。！？；：“”不没别]{{1,5}}?)(?=[，。！？；”]|$)")


@cache
def _more() -> list[tuple[re.Pattern[str], re.Pattern[str]]]:
    return [(re.compile(here), re.compile(rf"(?<!\w)(?:{ru})", re.IGNORECASE)) for here, ru in _MORE]


def _called(one: str, two: str) -> tuple[_Words, _Words] | None:
    """The Russian words for what stands at each end and not at the other."""
    sides: list[dict[str, re.Pattern[str]]] = []
    for side in (one, two):
        own = {here.pattern: ru for here, ru in _more() if here.search(side)}
        sides.append(own or dict(_names(side)[1]))
    first, second = ([ru for name, ru in side.items() if name not in other] for side, other in (sides, sides[::-1]))
    return (first, second) if first and second else None


def _stands(before: str, words: _Words, after: str, text: str) -> bool:
    return any(re.search(f"{before}{word.pattern}{after}", text, re.IGNORECASE) for word in words)


def _way(one: str, two: str, text: str) -> bool:
    for sign, whence, where in _SIDES:
        other = next(((theirs, thence) for mark, theirs, thence in _SIDES if mark != sign and two.startswith(mark)), None)
        if one.startswith(sign) and other is not None and len(one) <= 2:
            return re.search(rf"(?<!\w)(?:{other[0]})(?!\w)", text, re.IGNORECASE) is not None and re.search(rf"(?<!\w)(?:{where})(?!\w)", text, re.IGNORECASE) is not None \
                and re.search(rf"(?<!\w)(?:{whence}|{other[1]})(?!\w)", text, re.IGNORECASE) is None
    return (words := _called(one, two)) is not None and _stands(_FROM, words[1], "", text) and _stands(_INTO, words[0], "", text) \
        and not _stands(_FROM, words[0], "", text) and not _stands(_INTO, words[1], "", text)


def _exchange(one: str, two: str, text: str) -> bool:
    if (words := _called(one, two)) is None or (found := re.search(r"(?<!\w)(?:за|об|вы|раз|пере|с|по|про)?(?:мен|мени)\w*[^.!?;:]*?\s(?=на\s)", text, re.IGNORECASE)) is None:
        return False
    clause = re.split("[.!?;:]", text[:found.end()])[-1], re.split("[.!?;:,]", text[found.end():])[0]
    return _stands("", words[1], "", clause[0]) and _stands("", words[0], "", clause[1]) and not _stands("", words[0], "", clause[0]) and not _stands("", words[1], "", clause[1])


_DENIED = rf"(?<!\w)не\s+{_NEAR}"
_ALAS = r"\w*\s+(?:[\w-]+\s+)?(?:нет|не(?=\s))"


def _choice(one: str, two: str, text: str) -> bool:
    if (words := _called(one, two)) is None:
        return False
    denied = [_stands(_DENIED, side, "", text) or _stands("", side, _ALAS, text) for side in words]
    return denied == [True, False] and _stands("", words[1], "", text)


_LINKS = ((_WAY, _way), (_CHANGED, _exchange), (_YES_NO, _choice), (_NO_YES, _choice))


def turned_ends(source: str, translation: str) -> str | None:
    """The remark on a way, an exchange or a choice of the simplified original told the other way round."""
    for link, turned in _LINKS:
        if len(found := list(link.finditer(source))) != 1:
            continue
        one, two = found[0]["one"], found[0]["two"]
        said = [sentence for sentence in re.split(r"(?<=[.!?…])\s", translation) if turned(one, two, sentence)]
        if said and not any(turned(two, one, sentence) for sentence in re.split(r"(?<=[.!?…])\s", translation)):
            return f"В оригинале «{found[0][0]}», а в переводе наоборот: «{said[0].strip()[:80]}»."
    return None
