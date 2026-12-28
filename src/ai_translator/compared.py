"""Which of two is more: 猫比狗聪明 as «собаки умнее кошек», 今天比昨天冷 as «вчера было холоднее, чем сегодня»."""

import re
from functools import cache

from .lexicon import told_of

# What one has more of than the other, and the Russian words for just that. «Меньше» of 大 turns the sides round, and is no slip.
_MORE = (
    ("大", r"больше|крупнее|старше|просторнее|сильнее"), ("小", r"меньше|мельче|младше|моложе|теснее"), ("高", r"выше|рослее"), ("矮|低", r"ниже"), ("长", r"длиннее|дольше"), ("短", r"короче"),
    ("重", r"тяжелее|тяжеле"), ("轻", r"легче"), ("快", r"быстрее|скорее|проворнее"), ("慢", r"медленнее"), ("近", r"ближе|короче"), ("远", r"дальше|длиннее"), ("早", r"раньше"), ("晚", r"позже|позднее"),
    ("冷", r"холоднее|прохладнее|морознее"), ("热", r"жарче|горячее|теплее"), ("暖和?", r"теплее"), ("亮", r"светлее|ярче"), ("暗|黑", r"темнее"), ("老", r"старее|старше"), ("年轻", r"моложе|младше"),
    ("聪明", r"умнее|сообразительнее|смышл[её]нее"), ("笨", r"глупее"), ("漂亮|好看|美", r"красивее|краше|милее|прекраснее"), ("难看|丑", r"уродливее|некрасивее|страшнее"), ("贵", r"дороже"), ("便宜", r"дешевле"),
    ("强|厉害", r"сильнее|могущественнее|опаснее|круче"), ("弱", r"слабее"), ("好(?!看)", r"лучше|удачнее"), ("差|坏|糟", r"хуже"), ("难(?!看)", r"труднее|сложнее|тяжелее"), ("容易|简单", r"легче|проще"),
    ("多", r"больше"), ("少", r"меньше"), ("深", r"глубже"), ("浅", r"мельче"), ("宽", r"шире"), ("窄", r"уже|теснее"), ("厚", r"толще"), ("薄", r"тоньше"), ("胖", r"толще|полнее"), ("瘦", r"тоньше|худее"),
    ("勇敢", r"храбрее|смелее"), ("危险", r"опаснее"), ("安全", r"безопаснее"), ("重要", r"важнее|дороже"), ("可怕", r"страшнее|ужаснее"), ("富|有钱", r"богаче"), ("穷", r"беднее"), ("狠", r"злее|безжалостнее|ж[её]стче"), ("甜", r"слаще"),
    ("苦", r"горше|горче"), ("硬", r"тв[её]рже"), ("软", r"мягче"), ("忙", r"занятее"), ("急", r"нетерпеливее"), ("了解|清楚", r"лучше"), ("喜欢|爱", r"больше|сильнее"),
)
_VERY = "(?:还要|还|更|都|要)?"
_THAN = re.compile(rf"(?:^|[，。！？；：“”])(?P<one>[^，。！？；：“”比不没]{{1,10}}?)比(?P<two>[^，。！？；：“”比不没]{{1,8}}?){_VERY}(?P<more>{'|'.join(more for more, _ in _MORE)})(?:得多|多了?|一?[点些]儿?|很多|许多|了|[一二两三四五六七八九十几半]+[^，。！？；]{{1,3}})?(?=[，。！？；”]|$)")
# Words that the lexicon has not, or that say which of two alike is meant.
_ALSO = (
    ("这", r"эт\w+|здесь|тут"), ("那", r"т(?:от|а|о|ой|ого|е|у|ом|ем)|там"), ("今[天日晚]", r"сегодня\w*"), ("昨[天日晚]", r"вчера\w*"), ("明[天日晚]", r"завтра\w*"), ("今年", r"в\s+этом\s+году|нынешн\w+"), ("去年", r"прошл\w+"),
    ("左", r"лев\w+|слева"), ("右", r"прав\w+|справа"), ("姐姐|哥哥|大哥|大姐|大的", r"старш\w+"), ("妹妹|弟弟|小的", r"младш\w+"), ("以前|从前|过去", r"раньше|прежде|прежн\w+"), ("现在|如今", r"теперь|сейчас|нынешн\w+"),
    ("我(?!们)", r"я|меня|мо\w{1,3}"), ("你(?!们)|您", r"ты|тебя|вы|вас|тво\w{1,3}|ваш\w*"), ("他(?!们)", r"он|его|него"), ("她(?!们)", r"она|е[её]|не[её]"), ("我们", r"мы|нас|наш\w*"), ("他们|她们", r"они|их|них"), ("自己", r"сам\w*|себя"),
    ("想象", r"ожид\w*|вообра\w*|дума\w*"), ("命|性命|生命", r"жизн\w*"), ("钱", r"ден[ье]\w*"), ("死", r"смерт\w*"), ("父亲|爸爸", r"от\w{1,3}ц?\w*|пап\w*"), ("母亲|妈妈", r"мат\w+|мам\w*"), ("儿子", r"сын\w*"), ("女儿", r"доч\w*"),
    ("楼|房", r"дом\w*|здани\w*"), ("月亮", r"лун\w*"), ("太阳", r"солнц\w*"), ("春天", r"весн\w*"), ("夏天", r"лет\w*"), ("秋天", r"осен\w*"), ("冬天", r"зим\w*"), ("南方", r"юг\w*|юж\w*"), ("北方", r"север\w*"), ("城里", r"город\w*"), ("乡下", r"дерев\w*"),
)


@cache
def _tables() -> tuple[list[tuple[re.Pattern[str], re.Pattern[str]]], list[tuple[re.Pattern[str], re.Pattern[str]]]]:
    return tuple([(re.compile(here), re.compile(rf"(?<!\w)(?:{ru})(?!\w)", re.IGNORECASE)) for here, ru in table] for table in (_ALSO, _MORE))  # type: ignore[return-value]


# The first of the words above tell which of two alike is meant: 这条路 and 那条.
_WHICH = 17


def _names(side: str) -> tuple[list[tuple[str, re.Pattern[str]]], list[tuple[str, re.Pattern[str]]]]:
    """The words of one side with the Russian for them, first those that tell which one; a letter stands for itself: A比B大."""
    letters = [(letter, re.compile(rf"(?<!\w){letter}(?!\w)")) for letter in re.findall("[A-Z]", side)]
    known = [(number, found[0], ru) for number, (here, ru) in enumerate(_tables()[0]) if (found := here.search(side))]
    which = [(name, ru) for number, name, ru in known if number < _WHICH]
    return letters + which, letters + [(name, ru) for _, name, ru in known] + list(told_of(side))


def compared(source: str, translation: str) -> str | None:
    """The remark on a comparison whose two sides changed places."""
    if "比" not in source or len(found := list(_THAN.finditer(source))) != 1:
        return None
    match = found[0]
    (which, named), (other_which, other_named) = _names(match["one"]), _names(match["two"])
    if which and other_which:
        named, other_named = which, other_which
    here, there = {name for name, _ in named}, {name for name, _ in other_named}
    one, two = [ru for name, ru in named if name not in there], [ru for name, ru in other_named if name not in here]
    more = next(ru for sign, ru in _tables()[1] if re.fullmatch(sign, match["more"]))
    if not one or not two or len(told := list(more.finditer(translation))) != 1:
        return None
    before = re.split("[.!?…;:«»“”]", translation[:told[0].start()])[-1]
    after = re.split("[.!?…;:«»“”]", re.sub(r"^,\s*(?=чем)", " ", translation[told[0].end():]))[0].split(",")[0]
    if re.search(r"(?<!\w)(?:не|ни|чем)(?!\w)", before, re.IGNORECASE):
        return None
    first = [any(ru.search(part) for ru in one) for part in (before, after)]
    second = [any(ru.search(part) for ru in two) for part in (before, after)]
    if first == [False, True] and second[0]:
        return f"В оригинале «{match[0].strip('，。！？；：“”')}», а в переводе наоборот: «{(before + told[0][0] + after).strip()}»."
    return None
