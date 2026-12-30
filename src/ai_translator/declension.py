"""Common Russian nouns in all their forms, and the words beside them that want another form: «старая дом», «к столом»."""

import re
from functools import cache

# The stem of the oblique cases stands after a colon where it is another one: отец, отца.
_HE_THINGS = """
стол стул дом город лес сад мост дождь снег ветер:ветр туман меч нож кинжал щит лук плащ халат пояс рукав воротник карман сапог башмак ботинок:ботинк чулок:чулк платок:платк шарф зонт мешок:мешк сундук ящик шкаф диван ковёр:ковр
матрас замок:замк ключ гвоздь молоток:молотк топор колокол фонарь факел костёр:костр дым огонь:огн уголь:угл пепел:пепл двор забор порог потолок:потолк этаж балкон подвал чердак коридор кабинет зал дворец:дворц храм монастырь
трон лифт вокзал поезд вагон автобус самолёт корабль парус якорь причал берег остров океан пруд ручей:ручь поток водопад холм хребет:хребт овраг камень:камн песок:песк лёд:льд цветок:цветк куст лист корень:корн плод орех арбуз
огурец:огурц рис хлеб суп бульон чай кофейник чайник кувшин стакан бокал сыр сахар мёд яд рецепт порошок:порошк бинт шрам синяк палец:пальц локоть:локт кулак живот лоб:лб рот:рт нос глаз зуб язык голос крик стон вздох смех плач
шёпот шум звук запах вкус цвет узор рисунок:рисунк портрет журнал листок:листк конверт договор указ приказ закон суд приговор налог долг подарок:подарк приз кошелёк:кошельк банк рынок:рынк магазин товар завод телефон экран
компьютер сигнал выстрел удар взрыв бой поединок:поединк поход отряд полк лагерь враг_ план замысел:замысл совет ответ вопрос разговор спор скандал секрет обман страх гнев стыд ужас восторг сон:сн день:дн вечер год месяц час миг
век праздник обед ужин завтрак экзамен урок класс институт университет театр концерт фильм танец:танц роман рассказ стих мир народ род клан обычай характер нрав ум талант опыт успех провал выход вход путь_ след шаг прыжок:прыжк
поворот угол:угл край конец:конц круг ряд слой кусок:куск обломок:обломк осколок:осколк луч блеск мрак воздух космос метеорит дуб клён бамбук лотос пион персик рог хвост коготь:когт клык панцирь мех
"""
_HE_LIVING = """
человек мужчина_ старик мальчик юноша_ парень:парн отец:отц сын брат внук племянник муж жених друг враг сосед гость хозяин_ слуга_ судья_ государь адвокат редактор полицейский_ раб король император принц князь генерал полководец:полководц солдат воин стражник разбойник
убийца_ вор врач лекарь учитель наставник ученик студент писатель поэт художник певец:певц актёр повар портной_ кузнец плотник охотник рыбак купец:купц торговец:торговц чиновник монах даос отшельник волшебник
демон дух призрак дракон тигр лев:льв волк медведь заяц:зайц лис кот пёс:пс конь бык козёл:козл осёл:осл орёл:орл ворон журавль гусь петух паук муравей:муравь жук младенец:младенц ребёнок_ гонец:гонц
водитель пассажир прохожий_ незнакомец:незнакомц противник соперник соратник товарищ приятель начальник директор
"""
_SHE = """
рука нога голова спина шея грудь_ щека бровь_ борода коса кожа рана кровь_ слеза улыбка мать_ сестра бабушка внучка жена невеста вдова девушка девочка женщина старуха служанка принцесса королева подруга хозяйка соседка
вода река волна гора скала пещера дорога тропа улица площадь_ деревня столица провинция страна граница крепость_ стена дверь_ комната кухня спальня крыша лестница башня беседка лодка карета повозка машина телега трава роща
роза слива груша дыня тыква капуста каша лапша рыба курица утка кошка собака лошадь_ корова овца лиса обезьяна птица сова бабочка пчела муха одежда шапка шляпа рубаха юбка туфля перчатка подушка
кровать_ постель_ лампа свеча чашка миска тарелка ложка бутылка корзина коробка сумка верёвка стрела пуля пушка винтовка книга страница тетрадь_ бумага картина карта газета записка песня музыка игра победа битва война армия
атака защита сила душа жизнь_ смерть_ судьба удача беда надежда мечта любовь_ дружба ненависть_ месть_ радость_ печаль_ злость_ боль_ усталость_ болезнь_ погода зима весна осень_ ночь_ минута секунда неделя луна звезда туча
молния буря гроза тень_ тишина тьма пыль_ грязь_ вещь_ мысль_ память_ школа больница тюрьма казна лавка гостиница церковь_ могила
"""
_IT = """
окно зеркало кресло одеяло полотенце стекло письмо слово дело тело лицо сердце плечо колено ухо_ горло небо_ солнце море озеро болото поле дерево_ яблоко мясо молоко масло вино зерно золото серебро железо оружие копьё
платье пальто_ кольцо ожерелье крыло_ гнездо яйцо место_ село утро лето чувство счастье горе несчастье желание решение наказание сражение войско государство королевство правило число чудо_ колесо кладбище училище сокровище
здание собрание задание внимание молчание дыхание движение поколение предложение приключение растение
"""
# The nominative of many things at once where it is formed in a way of its own.
_MANY = """
очки ножницы брюки штаны люди дети друзья братья листья деревья стулья крылья перья колёса сёстры звёзды гнёзда вёдра стёкла озёра слёзы жёны зёрна вёсла клавиши цветы родители крестьяне горожане небеса чудеса соседи черти хозяева господа
сыновья мужья князья отсветы пробелы акции цены часы ворота дрова духи сумерки каникулы похороны
"""
_VOWELS = "аеёиоуыэюя"


def _soft(word: str, hard: str, soft: str) -> str:
    return soft if word[-1:] in "гкхжчшщ" else hard


def _he(entry: str, living: bool) -> dict[str, set[tuple[str, str, str]]]:
    word, _, stem = entry.partition(":")
    forms: dict[str, set[tuple[str, str, str]]] = {}

    def add(form: str, *cases: str, number: str = "one") -> None:
        forms.setdefault(form, set()).update((case, number, "he") for case in cases)

    soft = word[-1] in "ьй"
    stem = stem or (word[:-1] if soft else word)
    add(word, "nom", *(() if living else ("acc",)))
    add(stem + ("я" if soft else "а"), "gen", *(("acc",) if living else ()))
    add(stem + ("ю" if soft else "у"), "dat", "loc")
    for ending in ("ем", "ём") if soft else ("ом", "ем"):
        add(stem + ending, "ins")
    add(stem + ("и" if word.endswith("ий") else "е"), "loc")
    many = "и" if soft else _soft(stem, "ы", "и")
    for form in (stem + many, *(() if living else (stem + ("я" if soft else "а"),))):
        add(form, "nom", *(() if living else ("acc",)), number="many")
    for ending in ("ов", "ев", "ей", "ёв", ""):
        add(stem + ending, "gen", *(("acc",) if living else ()), number="many") if ending or word in ("солдат", "сапог", "человек", "волос", "партизан") else None
    a = "я" if soft else "а"
    add(stem + a + "м", "dat", number="many")
    add(stem + a + "ми", "ins", number="many")
    add(stem + a + "х", "loc", number="many")
    return forms


def _she(word: str) -> dict[str, set[tuple[str, str, str]]]:
    forms: dict[str, set[tuple[str, str, str]]] = {}

    def add(form: str, *cases: str, number: str = "one") -> None:
        forms.setdefault(form, set()).update((case, number, "she") for case in cases)

    stem, last = word[:-1], word[-1]
    if last == "ь":
        add(word, "nom", "acc")
        add(stem + "и", "gen", "dat", "loc")
        add(stem + "ью", "ins")
    else:
        soft = last == "я"
        add(word, "nom")
        add(stem + ("и" if soft else _soft(stem, "ы", "и")), "gen")
        for ending in ("и",) if word.endswith("ия") else ("е",):
            add(stem + ending, "dat", "loc")
        add(stem + ("ю" if soft else "у"), "acc")
        for ending in ("ей", "ёй", "ею") if soft else ("ой", "ою", "ей", "ею"):
            add(stem + ending, "ins")
    many = "и" if last in "ья" else _soft(stem, "ы", "и")
    add(stem + many, "nom", "acc", number="many")
    for form in _bare(stem, last == "я") if last != "ь" else (stem + "ей",):
        add(form, "gen", "acc", number="many")
    a = "я" if last == "я" or last == "ь" and stem[-1] not in "жчшщ" else "а"
    add(stem + a + "м", "dat", number="many")
    add(stem + a + "ми", "ins", number="many")
    add(stem + a + "х", "loc", number="many")
    return forms


def _bare(stem: str, soft: bool) -> tuple[str, ...]:
    """The genitive of many: книг, сестёр, чашек, деревень."""
    if soft:
        return (stem + "ь", stem + "й", stem + "ей", stem, *(stem[:-1] + vowel + stem[-1] + end for vowel in "еёо" for end in ("ь", "") if len(stem) > 2))
    return (stem, *(stem[:-1].rstrip("ьй") + vowel + stem[-1] for vowel in "еёо" if stem[-2:-1] not in _VOWELS))


def _it(word: str) -> dict[str, set[tuple[str, str, str]]]:
    forms: dict[str, set[tuple[str, str, str]]] = {}

    def add(form: str, *cases: str, number: str = "one") -> None:
        forms.setdefault(form, set()).update((case, number, "it") for case in cases)

    stem, last = word[:-1], word[-1]
    soft = last in "её" and stem[-1] not in "жчшщц"
    add(word, "nom", "acc")
    add(stem + ("я" if soft else "а"), "gen")
    add(stem + ("ю" if soft else "у"), "dat")
    for ending in ("ем", "ём") if last in "её" else ("ом",):
        add(stem + ending, "ins")
    add(stem + ("и" if word.endswith("ие") else "е"), "loc")
    add(stem + ("я" if soft else "а"), "nom", "acc", number="many")
    for form in (*_bare(stem, soft), stem + "ев"):
        add(form, "gen", number="many")
    a = "я" if soft else "а"
    add(stem + a + "м", "dat", number="many")
    add(stem + a + "ми", "ins", number="many")
    add(stem + a + "х", "loc", number="many")
    return forms


@cache
def forms() -> dict[str, frozenset[tuple[str, str, str]]]:
    """Every form of the nouns → the cases, numbers and genders that it may be."""
    found: dict[str, set[tuple[str, str, str]]] = {}
    for one in (
        *(_he(entry, False) for entry in _HE_THINGS.split() if "_" not in entry), *(_he(entry, True) for entry in _HE_LIVING.split() if "_" not in entry),
        *(_she(entry.rstrip("_")) for entry in _SHE.split() if entry not in ("мать_", "церковь_", "любовь_")), *(_it(entry) for entry in _IT.split() if "_" not in entry),
    ):
        for form, meanings in one.items():
            found.setdefault(form, set()).update(meanings)
            if "ё" in form:
                found.setdefault(form.replace("ё", "е"), set()).update(meanings)
    for form in _MANY.split():
        found.setdefault(form, set()).update({("nom", "many", "he"), ("acc", "many", "he")})
        found.setdefault(form.replace("ё", "е"), set()).update({("nom", "many", "he"), ("acc", "many", "he")})
    return {form: frozenset(meanings) for form, meanings in found.items() if form not in _OTHER_WORDS}


# Forms that are other words as well: «стали», «дали», «пола», «уже».
_OTHER_WORDS = frozenset("""
ключом душу душа крика стены стали три шею шей пять мести месте мех мыл мой пары пара рад ран рано слив суд суда суде дел дела делу дело дух духи дует жал жить зло зол корм лег мало мать миг мира мире миром мол
моря море мука ноги нос носа носу носом носи носим пали пила пол пола полу полей поле полом пола права право прав рот рой рук род рода роде роду родом роди село села сел слова словом сон спор срок стать стих стихи суши сук
те тем то том тома тон утра утром ум ума уме уму устали чем чай час часа часу часе часом часами час чаем чаю чуть шаг шею шел шёл язык яд края крае краю краем край вина вином вине вину вин винам конец конца конце концом концу
круг кругом круга ряд рядом ряда ряду ряде раз раза разу лет лета летом лето лету год года году годом годе годам год день дня дню днем днём дне дни дней вечером вечера вечер ночью ночи ночь утро зимой зима весной осенью
минуту минуты минут секунду секунды неделю недели недель месяц месяца раны силой сила силы сил силу рода путь места место мест местом век века веке страх страха беда беды лисы лис лиса лису волос даль друг друга другу другом друге
правило правила правил число числа чисел чудо горе горя горю горем счет стекло стекла стекол слив сливы слива груши роз роза розы суп супа ужас ужасом угол уголь углом угла угол свет света мир след следом следа совет игра игры
дуб дуба смех смеха смеху смехом лук луки лука бой боя бою боем бои боев плач плачем плача крик криком стон стоном шум шумом боль болью больно тень тени печаль печали беде коса косы косой косу кос груди грудь грудью
голос голосом вкус вкуса запах запахом запаха цвет цвета цветом цвете тьма тьмы тьму тьмой тишина мрак мраком долг долга долгом долги толк луна вид стыд стыда стыдом вход выход выходом выхода плод орден народ народа
""".split())
_ADJECTIVES: dict[str, frozenset[tuple[str, str, str]]] = {}


def _adjective(ending: str, *told: str) -> None:
    _ADJECTIVES[ending] = frozenset((case, number, gender) for line in told for case, number, genders in [line.split()] for gender in genders.split(","))


_adjective("ый", "nom one he", "acc one he")
_adjective("ий", "nom one he", "acc one he")
_adjective("ая", "nom one she")
_adjective("яя", "nom one she")
_adjective("ую", "acc one she")
_adjective("юю", "acc one she")
_adjective("ое", "nom one it", "acc one it")
_adjective("ого", "gen one he,it", "acc one he")
_adjective("ому", "dat one he,it")
_adjective("ые", "nom many he,she,it", "acc many he,she,it")
_adjective("ие", "nom many he,she,it", "acc many he,she,it")
_adjective("ых", "gen many he,she,it", "acc many he,she,it", "loc many he,she,it")
_adjective("их", "gen many he,she,it", "acc many he,she,it", "loc many he,she,it")
_adjective("ыми", "ins many he,she,it")
_adjective("ими", "ins many he,she,it")
_adjective("ым", "ins one he,it", "dat many he,she,it")
_adjective("им", "ins one he,it", "dat many he,she,it")
_adjective("ом", "loc one he,it")
_adjective("ой", "nom one he", "acc one he", "gen one she", "dat one she", "ins one she", "loc one she")
_PREPOSITIONS = {
    "к": "dat", "ко": "dat", "из": "gen", "от": "gen", "до": "gen", "у": "gen", "без": "gen", "для": "gen", "около": "gen", "возле": "gen", "после": "gen", "вокруг": "gen", "мимо": "gen", "среди": "gen", "из-под": "gen", "из-за": "gen",
    "против": "gen", "кроме": "gen", "вместо": "gen", "в": "acc loc", "на": "acc loc", "о": "loc acc", "об": "loc acc", "при": "loc", "над": "ins", "перед": "ins", "через": "acc", "сквозь": "acc", "про": "acc", "под": "ins acc", "с": "ins gen acc", "со": "ins gen acc",
}
# Words with the ending of an adjective that are none, those that rule a noun of their own, and those that stand for a noun.
_NO_ADJECTIVE = re.compile(
    r"(?:котор|чей|чь[яюе]|друг(?:ого|ому|ой|их|ими?)$|перв(?:ое|ым|ого|ой)$|послед(?:нее|ним)$|сам(?:ого|ому|ой|им|их)?$|сво[йе]|мо[йе]|тво[йе]|их$|им$|ним$|них$|ими$|ними$|моим|твоим|своим|моих|твоих|своих|нашим|вашим|наших|ваших|всех|всем|этим|этих|тем|тех|чужое|"
    r"полн|достойн|равн|верн|довольн|богат|готов|похож|сед|знаком|подобн|свойствен|виновн|способн|склонн|благодарн|нужн|близк|одн|дв|тр|четыр|сколь|столь|мног|нем|кажд|люб(?:ого|ой|ому)$|тако|како|ино|ничь|ничего|никого|кого|того|этого|этому|тому|кому|чему|"
    r"домой|долой|порой|весной|зимой|герой|второ|покой|чужой|живой|больн|раненый|рулевой|часовой|дежурн|портной|прохож|знать|рабоч|служ|пожилой|взросл|учён|святой|бедный|старший|младший|главное|белом|чёрном|красном|одном|потом|целом|общем|обычном)|"
    r"(?:нн|т|м|щ|вш)(?:ый|ая|ую|ое|ого|ому|ые|ых|ыми|ым|ом|ой|ий|ие|их|ими|им|ем|ее|его|ему)$"
)
# What the stem of an adjective looks like; nouns, adverbs and «поднимая» do not.
_STEM = re.compile(
    r"\w*(?:[бвгджзлмпрстфхчшщ]н|[еияё]нн|ск|цк|[^аеиоуыэюя]ов|ев|лив|чив|"
    r"(?<!\w)(?:стар|молод|нов|бел|красн|чёрн|черн|син|зелён|жёлт|сер|больш|мал|добр|зл|глуп|мудр|хитр|богат|пуст|густ|прост|чист|толст|част|быстр|остр|мокр|бодр|храбр|щедр|кругл|тёпл|кисл|светл|смугл|цел|горяч|дорог|долг|строг|туг|тих|сух|глух|"
    r"плох|лёгк|мягк|низк|узк|гладк|сладк|редк|крепк|громк|тонк|горьк|широк|высок|глубок|жесток|одинок|далёк|маленьк|хорош|хромо|худ|тверд|твёрд|горд|седо|сыр|крут|свят|лют|желт|сит|дряхл|тяжёл|весёл|туп|слеп|груб|слаб|люб|голуб|син|ранн|поздн|древн))(?!\w)"
)
_NOT_THESE = frozenset("лишним лишнего вкусное вручную водяной главное нужное военный военного военному данные данных данным подданный пленный пленного служебный единственное важное следственный поэтому съестное насекомое сонной ванной ванную лесной связной дозорный знатный".split())


_INSIDE = re.compile(r"(?<!\w)(?:в|на|о|об) $")


def wrong_form(small: str) -> tuple[int, int] | None:
    """The span of two words of a text of small letters of which the second is a noun in a form that the first does not allow."""
    known = forms()
    for match in re.finditer(r"(?<![\w-])(?=([а-яё]+(?:-[а-яё]+)?) ([а-яё]+)(?![\w-]))", small):
        first, noun = match[1], match[2]
        if (told := known.get(noun)) is None:
            continue
        span = match.start(), match.end(2)
        if (cases := _PREPOSITIONS.get(first)) is not None:
            # «позвал в гости», «пошёл в солдаты», «ушёл из дому».
            if not any(case in cases for case, _, _ in told) and noun not in ("дому", "лесу", "полу") and not (first == "в" and ("nom", "many", "he") in told):
                return span
            continue
        if len(first) < 5 or first in _NOT_THESE or first in known or _NO_ADJECTIVE.match(first):
            continue
        ending = next((ending for ending in (first[-3:], first[-2:]) if ending in _ADJECTIVES), None)
        if ending is not None and (ending != "ом" or _INSIDE.search(small, max(0, match.start() - 4), match.start())) and _STEM.fullmatch(first[:-len(ending)]) and not _ADJECTIVES[ending] & told:
            return span
    return None
