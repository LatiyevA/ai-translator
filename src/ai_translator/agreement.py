"""A subject and its verb that stand apart and do not agree: «Она осторожно вскрыл конверт», «Он снял шляпу и вошла»."""

import re

from .declension import every_form, forms

# Between a subject and its verb these say nothing of another subject.
_ADVERBS = (
    r"не|и|уже|вс[её]|ещ[её]|так|то|вдруг|тут|там|здесь|лишь|только|сразу|снова|вновь|опять|потом|тогда|теперь|сам[а]?|его|е[её]|ему|ей|их|им|меня|мне|тебя|тебе|нас|нам|вас|вам|себя|себе|"
    r"долго|никогда|всегда|часто|редко|иногда|почти|едва|даже|тоже|также|вс[юе]\s+(?:ночь|жизнь|дорогу|день)|весь\s+(?:день|вечер)|каждый\s+(?:день|раз|вечер|месяц|год)|всякий\s+раз|"
    r"трижды|дважды|шаг\s+за\s+шагом|понемногу|кое-как|то|при\s+всех|одним\s+(?:духом|махом|ударом|прыжком)|с\s+(?:трудом|улыбкой|тоской|радостью|испугом|удивлением|первого\s+взгляда)|в\s+(?:ужасе|тишине|одиночку|ответ|темноте)|за\s+(?:ночь|день|минуту)|"
    r"наконец|сейчас|сегодня|вчера|утром|вечером|ночью|дн[её]м|молча|нехотя|вполголоса|наскоро|невольно|мигом|тотчас|тайком|украдкой|равно|[а-яё]{3,}(?:енно|анно|тно|дно|вно|рно|лно|льно|чно|жно|шно|мно|сно|зно|нно|ко|во|ло|ро|то|го|мо|бо|по|жо|чо|що|шо|до|зо)"
)
# Nouns that end like a verb in the past.
_NOT_HE = (
    "стол|пол|угол|узел|кот[её]л|пос[её]л|ор[её]л|ос[её]л|коз[её]л|бокал|вокзал|журнал|металл|зал|бал|вал|канал|капитал|генерал|идеал|сигнал|скандал|материал|капрал|подвал|привал|провал|перевал|обвал|интервал|"
    "квартал|мускул|стул|караул|аул|дол|пепел|дьявол|символ|футбол|протокол|укол|раскол|чехол|мал|цел|светел|кисел|весел|смел|бел|т[её]пел|хвал|ч[её]л|тюл|мыл|пыл|тыл|отдел|предел|раздел|удел|пробел|ангел|адмирал|кинжал|"
    "финал|пенал|овал|нахал|фитил|профил|стил|ствол|вол|щегол|глагол|престол|накал|запал|интеграл|минерал|сериал|персонал|потенциал|оригинал|эпизод|мысл|смысл|промысел|помысел|замысел|вымысел|дятел|осетрин|один"
)
_NOT_SHE = (
    "сила|скала|школа|пчела|игла|стрела|метла|зола|смола|юла|пила|могила|жила|вилла|кукла|мгла|хула|похвала|акула|св[её]кла|шкала|зала|пола|стола|угла|узла|котла|посла|орла|осла|козла|бокала|вокзала|журнала|металла|бала|вала|"
    "канала|капитала|генерала|идеала|сигнала|скандала|материала|капрала|подвала|привала|провала|перевала|обвала|интервала|квартала|мускула|стула|караула|аула|дола|пепла|дьявола|символа|протокола|укола|чехла|мала|цела|светла|весела|"
    "смела|бела|тепла|тела|дела|села|мыла|пыла|тыла|отдела|предела|раздела|удела|пробела|ангела|адмирала|кинжала|финала|начала|зеркала|одеяла|весла|масла|числа|кресла|ремесла|русла|горла|крыла|зла|стекла|покрывала|жала|сала|ствола|вола|"
    "престола|смысла|промысла|замысла|вымысла|дятла|правила|чучела|рыла|шила|мочала|покрывала|забрала|тепла|светила|чернила|белила|перила|горнила|кропила|мерила|удила|точила|вила|скула|гондола|консоль|щеголя|кобыла|горилла|мантилья"
)
_HE_DID = rf"(?!(?:{_NOT_HE})(?!\w))[а-яё]{{2,}}[аеиыуяоё]л(?:ся)?|(?:с?мог|[а-яё]*(?:н[её]с|в[её]з|полз|лез|сох|дох|тих|гас|м[её]рз|умер|запер|отпер|замер|вымер|рос|пас|спёк|л[её]г|пр[её]г|ст[её]р|в[её]л|ш[её]л|охрип|пог[иы]б|слеп|глох|мок))(?:ся)?"
_SHE_DID = rf"(?!(?:{_NOT_SHE})(?!\w))[а-яё]{{2,}}(?:[аеиыуяоё]|[зсгкхрш])ла(?:сь)?"
_THEY_DID = (
    r"(?!(?:или|если|мысли|земли|вдали|издали|дали|нули|роли|соли|боли|недели|модели|мели|цели|петли|сабли|капли|корабли|рубли|короли|кегли|пули|туфли|стали|детали|медали|морали|печали|скрижали|вуали|спирали|магистрали|вертикали|горизонтали|мозоли|моли|кули|"
    r"учители|родители|жители|кисели|отели|ели|щели|колыбели|параллели|кудели|гантели|пастели|качели|метели|бордели|шинели|свирели|картели|артели|форели|трели|постели|пыли|были|мили|нежели|неужели|разве|едва|вряд)(?!\w))"
    r"[а-яё]{2,}(?:[аеиыуяоё]|[зсгкхрш])ли(?:сь)?"
)
_MEN = (
    "старик|мальчик|мальчишка|отец|брат|дед|дедушка|дядя|сын|внук|муж|монах|воин|стражник|король|император|государь|принц|полководец|юноша|парень|мужчина|старейшина|наставник|разбойник|вор|убийца|полицейский|"
    "рыбак|охотник|крестьянин|плотник|кузнец|купец|торговец|лекарь|жених|мужик|незнакомец|слуга|даос|князь|чиновник|возница|старец|толстяк|здоровяк|моряк|матрос|капитан"
)
# A thing may stand first and be acted upon, «меч держала она», but nobody «дождь перестала».
_THINGS_HE = "самол[её]т|поезд|корабль|дождь|снег|ветер|меч|нож|дом|город|лес|огонь|костёр|свет|звук|голос|крик|смех|шум|запах|дым|туман|мост|камень|цветок|лист|сон|страх|гнев|враг|конь|кот|п[её]с|волк|тигр|дракон|автобус|лифт|телефон"
_THINGS_SHE = "дверь|ночь|зима|весна|осень|война|луна|река|лодка|повозка|карета|машина|рука|нога|голова|кровь|боль|улыбка|слеза|тень|вода|земля|гора|дорога|деревня|улица|комната|тишина|тьма|буря|гроза|волна|птица|лошадь|собака|кошка|лиса|змея|рыба|душа|жизнь|смерть|надежда|радость|формация|сила|свеча|лампа"
_ITSELF_SHE = r"[а-яё]{3,}[аеиыуяоё]лась|(?:приш|уш|выш|вош|прош|сош|подош|отош)ла|(?:у|про|вы|с)?пала|опоздала|перестала|исчезла|погасла|замерла|стихла|отступила|наступила|рухнула|погибла|умерла"
_ITSELF_HE = r"[а-яё]{3,}[аеиыуяоё]лся|(?:приш|уш|выш|вош|прош|сош|подош|отош)[её]л|(?:у|про|вы|с)?пал|опоздал|перестал|исчез|погас|замер|стих|отступил|наступил|рухнул|погиб|умер"
_WOMEN = "старуха|старушка|мать|бабушка|т[её]тя|дочь|сестра|внучка|жена|девочка|девушка|женщина|принцесса|служанка|хозяйка|невеста|вдова|свекровь|императрица|монахиня|подруга|незнакомка|госпожа|королева|ведьма|колдунья|красавица"
_START = r"(?<![\w-])"
_CALM = r"[^\s,.!?;:—…«»()-]+"


def _apart(subjects: str, verb: str, least: int) -> re.Pattern[str]:
    return re.compile(rf"{_START}(?:{subjects})\s+(?:(?:{_ADVERBS})\s+){{{least},4}}(?:{verb})(?![\w-])")


def _of_things(subjects: str, verb: str) -> re.Pattern[str]:
    """A thing opens the clause and does something by itself: in «запер дверь и ушёл» it does not."""
    return re.compile(rf"(?:^|(?<=[.!?…;:,«—–]\s)|(?<=[.!?…;:,«—–]\sи\s)|(?<=«))(?:{subjects})\s+(?:(?:не|уже|вс[её]|ещ[её]|вдруг|сразу|тотчас|снова|вновь|опять|наконец|мигом|почти|едва|тоже)\s+){{0,3}}(?:{verb})(?![\w-])")


def _joined(subjects: str, first: str, verb: str) -> re.Pattern[str]:
    """«Он вернулся в родные края и открыла закусочную»: nothing after the second verb may be a subject of its own."""
    return re.compile(rf"{_START}(?:{subjects})\s+(?:(?:{_ADVERBS})\s+){{0,4}}(?:{first})(?:\s+{_CALM}){{0,5}}\s+и\s+(?:(?:не|тут\s+же|сразу|тотчас|снова|опять|вновь)\s+)?(?:{verb})(?![\w-])(?P<rest>[^,.!?;:—…]*)")


_SOON_SHE = re.compile(r"\s+(?:\w+\s+)?\w+[аеиыуяозсгкхрш]ла(?:сь)?(?!\w)")
_SOON_HE = re.compile(r"\s+(?:\w+\s+)?\w+[аеиыуяоё]л(?:ся)?(?!\w)")
_HE, _SHE = "он", "она"
_PATTERNS = (_apart(_HE, _SHE_DID, 1), _apart(_SHE, _HE_DID, 0), _apart(_MEN, _SHE_DID, 0), _apart(_WOMEN, _HE_DID, 0),
             _apart(f"{_HE}|{_SHE}|{_MEN}|{_WOMEN}|начальник|адвокат|врач|учитель|мастер|хозяин|директор|солдат|генерал|никто", _THEY_DID, 0),
             _apart("они|мы", f"{_HE_DID}|{_SHE_DID}", 1), _apart("(?<!в )(?<!за )(?<!на )оба|(?<!за )двое|(?<!за )трое", f"{_HE_DID}|{_SHE_DID}", 0), _of_things(_THINGS_HE, _ITSELF_SHE), _of_things(_THINGS_SHE, _ITSELF_HE))
_TOGETHER = (_joined(f"{_HE}|{_MEN}|учитель|судья|врач|начальник", _HE_DID, _THEY_DID), _joined(f"{_SHE}|{_WOMEN}", _SHE_DID, _THEY_DID))
_JOINED = ((_joined(f"{_HE}|{_MEN}", _HE_DID, _SHE_DID), re.compile(r"(?<!\w)[а-яё]*(?:[ая]|ь|сть)(?!\w)")), (_joined(f"{_SHE}|{_WOMEN}", _SHE_DID, _HE_DID), re.compile(r"(?<!\w)[а-яё]*(?:[бвгджзклмнпрстфхцчшщйь])(?!\w)")))


# Verbs that act upon nothing: «колёса скрипел» holds no other subject, «билеты раскупил» may.
_NO_OBJECT = (
    "залая|лая|завы|заворча|мяука|скрипе|молча|стуча|блесте|сверка|дрожа|горе|шуме|гуде|звене|греме|свисте|шелесте|опозда|переста|упа|пропа|замолча|умолка|смолка|стих|затих|погас|исчез|замер|погиб|умер|высох|промок|"
    "засох|сгоре|наступи|отступи|рухну|вырос|прибы|уе[зх]а|приеха|подъеха|побледне|покрасне|потемне|задрожа|зазвене|загреме|вспыхну|мелькну|сверкну|хрустну|скрипну|тресну|лопну|увя|завя|остыва|осты|стоя|лежа|висе|сиде|спа|торча|беле|темне|плы|лете|полете|взлете|пролете|бежа|побежа"
)
_BY_ITSELF = re.compile(
    rf"(?:(?:^|(?<=[.!?…;:—–«]\s)|(?<=«))|(?<=,\s)|(?<=,\sи\s))(?:(?:даже|лишь|только|и|вот|тут|там|[а-яё]{{3,}}о)\s+)?(?:[а-яё]+(?:ый|ий|ой|ая|яя|ое|ее|ые|ие|ины|его|её|их)\s+){{0,2}}(?P<noun>[а-яё]{{3,}})\s+(?:(?:в|на|за|из|под|над|у|от|с)\s+[а-яё]{{3,}}\s+)?(?:(?:{_ADVERBS})\s+){{0,3}}"
    rf"(?:(?P<verb>[а-яё]{{2,}}[аеиыуяоё]л(?:ся|ась|ось|ись)|(?:{_NO_OBJECT})л?(?:[аои])?)|(?P<acts>{_HE_DID}|{_SHE_DID}|{_THEY_DID}))(?![\w-])(?P<rest>[^.!?…;:—–]*)"
)
# What may be the subject of such a verb further on: «меч держала старуха».
_MAY_ACT = {
    "he": re.compile(r"(?<![\w-])(?:он|кто|никто|[а-яё]*[бвгджзклмнпрстфхцчшщйь])(?![\w-])"),
    "she": re.compile(r"(?<![\w-])(?:она|[а-яё]*[аяь])(?![\w-])"),
    "many": re.compile(r"(?<![\w-])(?:они|все|мы|вы|[а-яё]*[иыаяе])(?![\w-])"),
}


# A thing may be feared or touched: «смерти боялся», «дома остался».
_OF_SOMETHING = re.compile("(?:по)?бо[яи]|опаса|каса|косну|держа|доби|лиши|дожд|стесня|слуша|остерег|чужда|стыди|стои|кос|хвати|сторони|наслуша|напи|нае|начита|нахвата|придерж|избег|набра|ослуша|испуга|пуга")
_ELSE = frozenset("дома муж жена верх правда".split())
# «Суп съела, посуду помыла»: a thing at the start is mostly acted upon, but these act themselves.
_FORCES = frozenset("ветер вихрь ураган снег дождь град гром огонь мороз холод страх гнев ужас стыд голос взгляд звук шум свет туман дым удар взрыв поезд автобус самолёт корабль лифт поток водопад сон ночь боль смерть болезнь жизнь кровь тень тьма судьба".split())


def _by_itself(small: str) -> tuple[int, int] | None:
    """«Лифт сломались», «колёса скрипел», «туча рассеялся»: a thing that opens a clause and does something by itself."""
    known = forms()
    for match in _BY_ITSELF.finditer(small):
        told = known.get(match["noun"])
        verb = (match["verb"] or match["acts"]).removesuffix("ся").removesuffix("сь")
        if told is None or match["noun"] in _ELSE or not verb.endswith(("л", "ла", "ло", "ли")):
            continue
        cases = {case for case, _, _ in told}
        if "nom" not in cases or cases - {"nom", "acc"} and (cases - {"nom", "acc", "gen"} or _OF_SOMETHING.match(verb)):
            continue
        # Something that may be acted upon as well leaves room for another subject: «меч держала она».
        if match["acts"] and cases != {"nom"} and cases != {"nom", "acc"}:
            continue
        # «Снял фартук и взялась», «стая за стаей тянулись».
        between = small[match.end("noun"):match.start("verb")]
        if " и " in between or (after := re.match(r"\s+(?:за|от|с|из)\s+(\w+)", between)) and after[1][:3] == match["noun"][:3]:
            continue
        does = "many" if verb.endswith("ли") else "she" if verb.endswith("ла") else "it" if verb.endswith("ло") else "he"
        agree = {"many" if number == "many" else gender for case, number, gender in told if case == "nom"}
        # «Врач опоздала» may be said of a woman.
        # «Риса осталось мало».
        if does in agree or does == "it" and "gen" in cases or agree == {"he"} and does != "many" and "acc" not in cases:
            continue
        if match["acts"] and cases != {"nom"} and (does in ("it", "many") or match["noun"] not in _FORCES or _MAY_ACT[does].search(match["rest"])):
            continue
        # «Отец, мать, сын погибли», «на полу лежали мел, нож и ключ остались».
        before = re.split(r"[.!?…;:—–«]", small[:match.start()])[-1]
        if before.strip(" ,") and (does == "many" or "many" in agree) and any(len(part.split()) < 3 for part in re.split(r",", before) if part.strip()):
            continue
        return match.start("noun"), match.start("rest")
    return None


# «Писал она», «шла он», «он села»: the rest of the clause has no verb that would agree.
_BEFORE_IT = ((re.compile(rf"{_START}(?:{_SHE_DID}|шла|пела|ела)\s+он(?![\w-])|{_START}он\s+села(?![\w-])"), re.compile(rf"(?<![\w-])(?:{_HE_DID})(?![\w-])")),
              (re.compile(rf"{_START}(?:{_HE_DID})\s+она(?![\w-])"), re.compile(rf"(?<![\w-])(?:{_SHE_DID})(?![\w-])")))
_STANDS = re.compile(
    rf"(?<![\w-])(?P<verb>[а-яё]{{2,}}[аеиыуяоё]л(?:ся|ась|ось|ись)|(?:{_NO_OBJECT}|прозвуча|раздал|шл)л?(?:[аои])?)\s+(?:(?:лишь|только|уже|ещё|всё|там|тут|вдруг)\s+)?(?:[а-яё]+(?:ый|ий|ой|ая|яя|ое|ее|ые|ие)\s+){{0,2}}(?P<noun>[а-яё]{{3,}})(?![\w-])"
)
# How long and how far: «проспал ночь», «пробежала метр».
_HOW_LONG = frozenset("ночь минута минуту неделя неделю час день год месяц век вечер метр километр шаг круг этаж раз секунда жизнь путь миг гектар дорога верх стена тень половина".split())


def _after_it(small: str) -> tuple[int, int] | None:
    for pattern, agrees in _BEFORE_IT:
        for match in pattern.finditer(small):
            clause = _MARKS.split(small[match.end():], maxsplit=1)[0]
            before = _MARKS.split(small[:match.start()])[-1]
            if not agrees.search(clause) and not agrees.search(before):
                return match.span()
    known = every_form()
    for match in _STANDS.finditer(small):
        noun, verb = match["noun"], match["verb"].removesuffix("ся").removesuffix("сь")
        told = known.get(noun)
        if told is None or noun in _HOW_LONG or noun in _ELSE or not verb.endswith(("л", "ла", "ли")):
            continue
        cases = {case for case, _, _ in told}
        if "nom" not in cases or cases - {"nom", "acc", "gen"} or "gen" in cases and _OF_SOMETHING.match(verb):
            continue
        does = "many" if verb.endswith("ли") else "she" if verb.endswith("ла") else "he"
        agree = {"many" if number == "many" else gender for case, number, gender in told if case == "nom"}
        # «Стояли дом и сарай», «врач пришла», «Маша, где стоял дом»: another subject may come before or after.
        if does in agree or agree == {"he"} and "acc" not in cases or does == "many" and re.match(r"\s*(?:,|и\s|с\s|со\s)", small[match.end():]):
            continue
        before = _MARKS.split(small[:match.start()])[-1]
        if _PLACED.fullmatch(before) is None:
            continue
        return match.span()
    return None


_MARKS = re.compile(r"[,.!?…;:—–«»()\n]|\s(?:и|а|но)\s")
# In front of the verb only a place, a time or an adverb may stand, no subject of its own.
_PLACED = re.compile(
    r"\s*(?:(?:(?:в|во|на|за|под|над|у|с|со|из|от|до|по|к|ко|при|перед|около|возле|среди|между|через|после|посреди|вокруг|напротив|из-за|из-под)\s+(?:(?:[а-яё]+(?:ом|ем|ой|ей|ых|их|ым|им|ого|его|ую|юю|ый|ий|ые|ие)|его|её|их)\s+){0,2}[а-яё]+"
    rf"|{_ADVERBS}|и|а|но|вот|там|тут|где-то|уже|всё)\s+)*"
)


# «Она на одном дыхании взлетел», «она ни у кого ничего не просил»: everything between a pronoun and its verb belongs to the verb.
_PLAIN_HE = rf"{_HE_DID}|(?:вы|при|у|от|за|раз|по|под|с|о|до|про|рас|ис|из|воз|вз|на|пере|об)?(?:шиб|н[её]с|в[её]з|в[её]л|полз|сох|мок|вык|ник|стиг|верг|молк|толк|дох|чах|блёк|гр[её]б|скр[её]б|тр[её]с|бр[её]л|пл[её]л|цв[её]л|ш[её]л|м[её]рз|пёк|т[её]к|рос)(?:ся)?"
_FAR_PRONOUN = [
    (re.compile(rf"{_START}{who}(?P<between>(?:\s+[а-яё-]+){{0,6}}?)\s+(?P<verb>{wrong})(?![\w-])"), re.compile(rf"(?:{right})")) for who, wrong, right in (
        (_SHE, _PLAIN_HE, _SHE_DID), (_HE, _SHE_DID, _PLAIN_HE), (_HE, _THEY_DID, _PLAIN_HE), (_SHE, _THEY_DID, _SHE_DID), ("(?:они|мы)", f"{_PLAIN_HE}|{_SHE_DID}", _THEY_DID))
]
_ENDS_CLAUSE = re.compile(r"и|а|но|да|или|что|чтобы|как|когда|если|где|куда|кто|чем|будто|словно|пока|хотя|я|ты|он|она|оно|мы|вы|они|это|то|котор\w+|чей|чья|кого|чего|один|одна|сам|сама|весь|вся")
_BESIDE = frozenset("в во на с со к ко из от за под над у о об по до без через перед при после для между мимо".split())


def _far_pronoun(small: str) -> tuple[int, int] | None:
    known = every_form()
    for pattern, right in _FAR_PRONOUN:
        for match in pattern.finditer(small):
            words, taken = match["between"].split(), False
            for before, word in zip(["", *words], words):
                # Another nominative in front of the verb may be its subject: «она знала отец пришёл».
                if _ENDS_CLAUSE.fullmatch(word) and not (before in _BESIDE and word in ("кого", "чего", "кому", "чём", "ком", "чем")) or right.fullmatch(word) or before not in _BESIDE and (readings := {case for case, _, _ in known.get(word, ())}) and "nom" in readings and "acc" not in readings:
                    taken = True
                    break
            clause = _MARKS.split(small[match.end():], maxsplit=1)[0]
            # «Она и он пришли», «он с ней пришли».
            if re.search(r"ли(?:сь)?$", match["verb"]) and (re.search(r"(?:^|\W)(?:и|со?|ни)\s+$", small[:match.start()]) or {"с", "со"} & set(words)):
                continue
            if not taken and match["verb"] not in known and not any(right.fullmatch(word) for word in clause.split()) and not re.search(r"(?:ч[её]м|ч[её]го|кого|что|чем|кому|котор[а-яё]+)\s+$", small[:match.start()]):
                return match.span()
    return None


def far_verb(small: str) -> tuple[int, int] | None:
    """The span of a subject and the verb of the other gender in a text of small letters."""
    if (alone := _by_itself(small) or _after_it(small) or _far_pronoun(small)) is not None:
        return alone
    for pattern in _PATTERNS:
        for found in pattern.finditer(small):
            # «Что он она знала» and «кого старик любила»: the subject may be another word before.
            # «Она правил не знала»: the verb comes after a noun that looks like one.
            # «Муж и жена развелись».
            if re.search(r"ли(?:сь)?$", found[0]) and re.search(r"(?:(?:^|\W)(?:и|со?|ни)|(?:^|[.!?…;:—–«,])\s*(?:\w+\s+)?\w+,)\s+$", small[:found.start()]):
                continue
            if not (_SOON_SHE if small[found.start():].startswith("она") else _SOON_HE).match(small, found.end()) and not re.search(r"(?:ч[её]м|ч[её]го|кого|что|чем|которого|котор[а-яё]+)\s+$", small[:found.start()]):
                return found.span()
    for pattern in _TOGETHER:
        for found in pattern.finditer(small):
            if not re.search(r"(?<!\w)(?!(?:только|тихо|быстро|вчера|затем|сразу|вместе)(?!\w))[а-яё]{2,}(?:[иыаяе]|о)(?!\w)", found["rest"]) and not re.search(r"(?<!\w)(?:двое|трое|оба|они|все)(?!\w)", found[0]):
                return found.start(), found.start("rest")
    for pattern, subject in _JOINED:
        for found in pattern.finditer(small):
            if not subject.search(found["rest"]):
                return found.start(), found.start("rest")
    return None
