"""A character who «сказал» in one chapter and «сказала» in another: Chinese often leaves the gender to the reader."""

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from typing import Generic, NamedTuple, TypeVar

from .declension import forms
from .excerpts import snippet

Place = TypeVar("Place")

# Fewer mentions than this do not tell which gender the book has settled on.
SETTLED = 4
_NEARLY_ALL = 0.9
# Every place needs a look of its own, but a character of two genders would fill the whole list.
PLACES_SHOWN = 10

_NAME = re.compile(r"[А-ЯЁ][а-яё]+(?:[ -][А-ЯЁ][а-яё]+){0,3}")
# The name opens a clause, so it is the subject: «За Ли Мэй пришёл отец» says nothing about Ли Мэй.
_CLAUSE = r"(?:^|(?<=[.!?…»”\":;,—–«„\n])|(?<=[.!?…»”\":;,—–]\s))(?:(?:а|но)\s+)?"
_BETWEEN = (r"(?:(?:не|же|уже|ещё|еще|вдруг|тоже|также|снова|опять|вновь|лишь|только|тут|там|сначала|сразу|потом|затем|теперь|тогда|"
            r"едва|чуть|почти|совсем|даже|всё|все|сам|сама|всегда|никогда|\w{2,}о)\s+){0,3}")
# What the person does, and hardly anything does to a person: a woman's name does not change by case, so «Ли Мэй увидел
# стражник» and «Ли Мэй охватил ужас» have a man's verb beside it.
_DEEDS = frozenset("""
    сказал ответил спросил прошептал воскликнул крикнул закричал пробормотал добавил возразил буркнул вздохнул продолжил продолжал
    проговорил заговорил молчал замолчал промолчал помолчал умолк кивнул стоял сидел лежал лёг сел присел встал привстал вскочил
    побежал бежал подбежал выбежал вбежал убежал шёл пошёл ушёл вышел вошёл подошёл отошёл прошёл зашёл сошёл уехал поехал
    думал подумал решил понял знал узнал хотел захотел мог смог сумел чувствовал почувствовал ощутил смотрел посмотрел взглянул глядел
    поглядел оглянулся моргнул прищурил нахмурил покачал пожал поднял опустил взял достал вынул открыл закрыл распахнул захлопнул
    положил поставил снял надел стал начал принялся перестал попробовал вспомнил забыл услышал слушал замер застыл вздрогнул
    задрожал побледнел покраснел заплакал плакал зарыдал засмеялся захохотал хмыкнул фыркнул умер погиб уснул заснул проснулся спал
    произнёс умолчал согласился отвернулся повернулся шагнул отступил прыгнул упал поклонился выпрямился потянулся
""".split())
# «Ли Мэй нравился дождь», «Ли Мэй достался меч»: the other verbs in -ся have the person as their subject.
_HAPPENED = frozenset("""
    нравился понравился казался показался понадобился потребовался достался попался удался приснился снился послышался слышался
    открылся представился пригодился полагался подвернулся встретился хотелся вспомнился запомнился почудился померещился
""".split())
_WOMANS = {"лёг": "легла", "замер": "замерла", "умер": "умерла", "погиб": "погибла", "умолк": "умолкла", "мог": "могла", "смог": "смогла",
           "произнёс": "произнесла"}


def _womans(verb: str) -> str:
    if verb.endswith("ся"):
        return verb[:-2] + "ась"
    if verb.endswith(("шёл", "шел")):
        return verb[:-2] + "ла"
    return _WOMANS.get(verb) or verb + "а"


_WOMANS_DEEDS, _WOMANS_HAPPENED = (frozenset(map(_womans, verbs)) for verbs in (_DEEDS, _HAPPENED))
_PAST = r"(?P<did>\w+)(?!\w)"


def _gender_of(verb: str) -> bool | None:
    """Whether the verb is a woman's, or None when the name beside it need not be its subject."""
    plain = verb.replace("е", "ё") if verb.replace("е", "ё") in _DEEDS else verb
    if plain in _DEEDS or verb.endswith("лся") and verb not in _HAPPENED:
        return False
    if verb in _WOMANS_DEEDS or verb.endswith("лась") and verb not in _WOMANS_HAPPENED:
        return True
    return None


# Verbs that take no person as an object: in «спросил Ли Мэй» she may be the one who was asked.
_SAID = (r"(?P<said>(?:сказал|ответил|прошептал|воскликнул|крикнул|пробормотал|добавил|возразил|буркнул|"
         r"вздохнул|продолжил|проговорил|согласил|усмехнул|рассмеял)(?:а|ся|ась)?|произн[её]с(?:ла)?)")

# «девушка, говорит язвительно»: the note of a glossary entry may settle the gender for the whole book.
_WOMAN = re.compile(r"(?<!\w)(?:женщин[аы]|девушк[аи]|девочк[аи]|старух[аи]|старушк[аи]|женск(?:ий|ого)\s+пол\w*|пол\W{1,3}ж(?:ен\w*)?)(?!\w)", re.IGNORECASE)
_MAN = re.compile(r"(?<!\w)(?:мужчин[аы]|юнош[аи]|парень|парня|мальчика?|старика?|старичок|мужско(?:й|го)\s+пол\w*|пол\W{1,3}м(?:уж\w*)?)(?!\w)", re.IGNORECASE)


def noted_gender(note: str) -> bool | None:
    """Whether the note is about a woman; None when it does not say so or names both, «юноша, любит девушку»."""
    woman, man = _WOMAN.search(note) is not None, _MAN.search(note) is not None
    return None if woman == man else woman


class GenderDoubt(NamedTuple, Generic[Place]):
    place: Place
    name: str
    verb: str
    feminine: bool
    # Mentions in the other gender and all mentions.
    usual: int
    total: int
    noted: bool = False
    # The words around the name in the translation.
    excerpt: str = ""

    def __str__(self) -> str:
        here, usually = ("женском", "мужском") if self.feminine else ("мужском", "женском")
        if self.noted:
            return (f"О персонаже «{self.name}» здесь сказано в {here} роде («{self.verb}»), а пояснение в глоссарии требует "
                    f"{usually[:-2]}ого. Проверьте, о ком речь.")
        return (f"О персонаже «{self.name}» здесь сказано в {here} роде («{self.verb}»), а в книге обычно в {usually}: "
                f"{self.usual} из {self.total}. Проверьте, о ком речь.")


class GenderUse(Generic[Place]):
    """The past tense beside every name of the glossary, in the order of the book."""

    def __init__(self, names: Iterable[str], noted: Mapping[str, bool] | None = None) -> None:
        """``noted`` says of some names whether they belong to a woman."""
        self.noted = noted or {}
        known = sorted({name for name in names if _NAME.fullmatch(name)}, key=lambda name: (-len(name), name))
        either = "|".join(map(re.escape, known))
        self.pattern = re.compile(
            rf"{_CLAUSE}(?P<before>{either})\s+{_BETWEEN}{_PAST}"
            rf"|[—–,»]\s*{_SAID}\s+(?P<after>{either})(?=\s*(?:[.,:;!?…—–]|$))", re.MULTILINE) if known else None
        self.mentions: dict[str, list[tuple[bool, str, Place, str]]] = defaultdict(list)

    def read(self, text: str, place: Place) -> None:
        if self.pattern is None:
            return
        for match in self.pattern.finditer(text):
            verb = match["did"] or match["said"]
            feminine = verb.endswith(("ла", "лась")) if match["said"] else _gender_of(verb)
            if feminine is not None:
                self.mentions[match["before"] or match["after"]].append((feminine, verb, place, snippet(text, *match.span())))

    def settled(self) -> dict[str, bool]:
        """The names that the text has nearly always in one gender → whether it is a woman's."""
        found = {}
        for name, mentions in self.mentions.items():
            women = sum(feminine for feminine, *_ in mentions)
            if max(women, len(mentions) - women) >= max(SETTLED, _NEARLY_ALL * len(mentions)):
                found[name] = women * 2 > len(mentions)
        return found

    def doubts(self, shown: int | None = PLACES_SHOWN) -> Iterator[GenderDoubt[Place]]:
        """The places in the unusual gender, of every name the first ``shown``."""
        for name, mentions in self.mentions.items():
            women = sum(feminine for feminine, *_ in mentions)
            rare = women * 2 < len(mentions)
            usual = max(women, len(mentions) - women)
            if (known := self.noted.get(name)) is not None:
                rare = not known
                usual = women if known else len(mentions) - women
            elif len(mentions) < SETTLED or usual * 2 == len(mentions):
                continue
            unusual = [mention for mention in mentions if mention[0] is rare]
            for _, verb, place, excerpt in unusual[:shown]:
                yield GenderDoubt(place, name, verb, rare, usual, len(mentions), known is not None, excerpt)


# 她笑了 as «Он улыбнулся». The pronoun opens a clause, so it is the one who acts, and nobody of the other sex is near.
_HER = re.compile("(?:^|[，。！？；：、—…“”「」『』\\s])她(?![们們的俩倆])")
_HIM = re.compile("(?:^|[，。！？；：、—…“”「」『』\\s])他(?![们們的俩倆妈媽人乡鄉日])")
_MALE = re.compile("他|它|牠|男|[父爸爹哥兄弟爷爺叔伯舅公郎夫侄孙孫儿兒君王帝皇僧道]|先生|少[爷爺]|小子|老[头頭]|人")
_FEMALE = re.compile("她|它|牠|女|[母妈媽娘姐姊妹婆奶姨姑婶嬸嫂妻妇婦妃后尼]|小姐|太太|夫人|丫[头頭]|人")
# In the first clause or beside a verb of speech: further on the pronoun may stand for a thing, «Голос был тих, он едва долетал».
_HE, _SHE = (re.compile(rf"(?:^[^,.!?;:…()]*?|[—–]\s+(?:\w+\s+){{0,2}}?\w+(?:л|ла|лся|лась)\s+)(?<![\w-])(?P<who>{word})(?![\w-])", re.IGNORECASE) for word in ("он", "она"))
# Any sign of the right sex: a pronoun, a verb in the past or a short form.
_SIGNS_HER = re.compile(r"(?<!\w)(?:она|е[её]|ей|ею|не[её]|ней|нею|самой?|одной?|должна|рада|готова|жива|мертва|права|девуш\w+|женщин\w+|\w+(?:ла|лась|вшая|вшаяся|[её]на|ана|ита|ыта|ута))(?!\w)", re.IGNORECASE)
_SIGNS_HIM = re.compile(r"(?<!\w)(?:он|его|него|ему|нему|им|ним|н[её]м|самому?|один|одному|должен|рад|готов|жив|м[её]ртв|прав|мужчин\w+|юнош\w+|парень|(?:по|с|из)?мог|\w*л[её]г|(?:у|за)мер|\w*[её]с|\w*в[её]з"
                        r"|\w*рос|исчез|\w+(?:л|лся|вший|вшийся|[её]н|ит|ыт|ут))(?!\w)", re.IGNORECASE)
# Nouns that look like such a verb.
_NOUNS = re.compile(r"(?<!\w)(?:стола|дела|тела|пола|угла|стула|стекла|зеркала|масла|числа|сила|школа|скала|зала|одеяла|покрывала|узла|котла|журнала|сигнала|вокзала"
                    r"|стол|пол|угол|стул|зал|узел|кот[её]л|журнал|сигнал|вокзал|орел|ор[её]л|щит|быт|стыд|тут|минут)(?!\w)", re.IGNORECASE)
_NO_WOMAN = re.compile("[她它牠女母妈媽娘姐姊妹婆奶姨姑婶嬸嫂妻妇婦妃后尼您]|小姐|太太|夫人|丫[头頭]|情人|恋人|爱人|客人|病人|孩子")
_NO_MAN = re.compile("[他它牠男父爸爹哥弟爷爺叔伯舅公郎夫侄孙孫儿兒君王帝皇僧道子人兵师師徒]|先生|老[头頭板]")
_OF_HER = re.compile(r"(?<![\w-])(?:е[её]|ей|не[её]|ней|нею)(?![\w-])", re.IGNORECASE)
_OF_HIM = re.compile(r"(?<![\w-])(?:его|ему|него|нему|ним|н[её]м)(?![\w-])", re.IGNORECASE)
_ANY_HE = re.compile(r"(?<![\w-])(?:он|его|ему|него|нему|им|ним|н[её]м)(?![\w-])", re.IGNORECASE)
_ANY_SHE = re.compile(r"(?<![\w-])(?:она|е[её]|ей|не[её]|ней|нею)(?![\w-])", re.IGNORECASE)
_HE_OR_SHE = re.compile("[他她]")
_HE_ALONE, _SHE_ALONE = (re.compile(rf"(?<![\w-]){word}(?![\w-])", re.IGNORECASE) for word in ("он", "она"))
# Whom or what «он» may stand for: a word that ends in a consonant, or a man whose name does not.
_NO_HE = re.compile("[他它牠男父爸爹哥弟爷爺叔伯舅公郎夫侄孙孫王帝皇僧道师師徒谁誰]|人家|先生|老[头頭板]|那家伙|小子|孩子|儿子")
_A_HE = re.compile(r"[а-яё]*[бвгджзклмнпрстфхцчшщйь](?![\w-])|(?<!\w)(?:мужчин|дедушк|дяд|пап|юнош|судь|слуг|старост|хозя)\w+|(?<=[а-яё,] )(?-i:[А-ЯЁ][а-яё]+)", re.IGNORECASE)
_MY_DEED = re.compile(r"(?<![\w-])[а-яё]{2,}(?:ю|юсь|усь|жу|шу|чу|щу|гу|ку|ду|му)(?![\w-])", re.IGNORECASE)
_ANYBODY_ELSE = re.compile("[她他它牠谁誰]|人家|对方|對方|那家伙")
_THIRD = re.compile(r"(?<![\w-])(?:он|она|они)(?![\w-])", re.IGNORECASE)
_FIRST = re.compile(r"(?<![\w-])(?:я|меня|мне|мной|мною|мо[йяеёюи]\w*|мы|нас|нам|нами|наш\w*)(?![\w-])", re.IGNORECASE)
_SECOND = re.compile(r"(?<![\w-])(?:ты|тебя|тебе|тобой|тво\w+|вы|вас|вам|вами|ваш\w*|\w+(?:шь|шься|те|тесь|й|йся|и|ись|ь))(?![\w-])", re.IGNORECASE)
# Verbs, adverbs and small words are no nouns, whatever they end in.
_NO_NOUNS = re.compile(r"(?<![\w-])(?:\w+(?:лся|лась|лось|лись|ился|ла|ло|ли|л|[её]т|ит|ют|ут|ат|ят|ть|ться|в|вши|вшись|я(?<=ая)|о)|не|ни|и|а|но|да|или|уже|ещ[её]|вс[её]|так|то|вот|тут|там|как|что|когда|если|даже|тоже|также|лишь|чуть|опять|вновь|теперь"
                       r"|в|во|на|с|со|к|ко|у|о|об|от|до|из|за|над|под|по|при|для|без|через|перед|после|он|они|я|ты|мы|вы|его|ему|их|им|мой|твой|свой)(?![\w-])", re.IGNORECASE)
_MAY_BE_SHE = re.compile(r"[а-яё](?:[аяыиуюь]|ой|ей|ам|ям|ах|ях|ами|ями)(?!\w)", re.IGNORECASE)
_MAY_BE_HE = re.compile(r"[а-яё]{2}(?!\w)", re.IGNORECASE)
# In a longer paragraph someone else may come in without a word that tells it.
_LONGEST = 200


_OTHER_ENDINGS = {"she": re.compile(r"(?<![\w-])[а-яё]{2,}(?:ого|его|ому|ему|ые|ие|ых|их|ыми|ими)(?![\w-])", re.IGNORECASE),
                  "he": re.compile(r"(?<![\w-])[а-яё]{2,}(?:ых|их|ой|ей)(?![\w-])", re.IGNORECASE)}


def _without_others(text: str, sex: str) -> str:
    """The text without the nouns and the adjectives that «она» («он») can't stand for: «от отца» has no woman."""
    def kept(found: re.Match[str]) -> str:
        known = forms().get(found[0].lower())
        return " " if known and not any(sex in told for told in known) else found[0]

    return re.sub(r"[а-яё]{3,}", kept, _OTHER_ENDINGS[sex].sub(" ", text), flags=re.IGNORECASE)


def pronoun_doubt(source: str, translation: str) -> str | None:
    """Why the one who acts should be compared with the original: 她 is «он», or 他 is «она», and nothing says otherwise."""
    if len(source) > _LONGEST:
        return None
    for here, others, wrong, signs, sex in ((_HER, _MALE, _HE, _SIGNS_HER, "женщина"), (_HIM, _FEMALE, _SHE, _SIGNS_HIM, "мужчина")):
        if here.search(source) and not others.search(source) and (written := wrong.search(translation)) \
                and not signs.search(_NOUNS.sub("", translation)):
            return f"В оригинале действует {sex} ({'她' if sex == 'женщина' else '他'}), а в переводе «{written['who'].lower()}»."
    # 他的伞被风吹翻了 as «Ветер вывернул её зонт»: no word before the pronoun may be the thing that it stands for.
    for sign, others, written_as, maybe, told in (("他", _NO_WOMAN, _OF_HER, _MAY_BE_SHE, _ANY_HE), ("她", _NO_MAN, _OF_HIM, _MAY_BE_HE, _ANY_SHE)):
        # Somebody whom the original leaves unnamed may be of the other sex: 他对此感激不尽 as «Он был ей благодарен».
        if source.count(sign) > len(told.findall(translation)) and not others.search(source) and (found := written_as.search(translation)) \
                and not maybe.search(_without_others(_NO_NOUNS.sub(" ", translation[:found.start()]), "she" if sign == "他" else "he")):
            return f"В оригинале только {sign}, а в переводе «{found[0].lower()}»."
    # 我赶到渡口时…她站在船尾 as «Когда он добежал до переправы… Она махала»: more people are «он» or «она» than there are 他 and 她.
    if "我" in source and _HE_OR_SHE.search(source) and not _FIRST.search(translation) and not _MY_DEED.search(translation):
        for sign, pattern in (("他它牠", _HE_ALONE), ("她", _SHE_ALONE)):
            if (more := pattern.findall(translation)) and len(more) > sum(source.count(one) for one in sign) and not any(one in source for one in sign):
                return f"В оригинале 我 («я»), а в переводе «{more[0].lower()}»."
    # «Мне было восемнадцать, когда он впервые уехал» for 十八岁那年，我第一次离开家: nobody and nothing before «он» may be meant by it.
    for sign, word in (("我", "я"), ("你", "ты")):
        if sign in source and _NO_HE.search(source) is None and (found := _HE_ALONE.search(translation)) is not None \
                and _A_HE.search(_NO_NOUNS.sub(" ", translation[:found.start()])) is None:
            return f"В оригинале {sign} («{word}»), а в переводе «он»."
    if _ANYBODY_ELSE.search(source) is None and (third := _THIRD.search(translation)) is not None:
        for sign, word, person in (("我", "я", _FIRST), ("你", "ты", _SECOND)):
            if sign in source and not person.search(translation):
                return f"В оригинале {sign} («{word}»), а в переводе «{third[0].lower()}»."
    return None
