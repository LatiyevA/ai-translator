"""Set phrases that a translation wears out: «уголки губ приподнялись» three hundred times in one book."""

import re
from collections import Counter
from functools import lru_cache

_WORD = re.compile(r"[а-яё]+(?:-[а-яё]+)*|[^\s]", re.IGNORECASE)
_VERB = re.compile(r"[а-яё]+[аеёиоуыюя]л(?:а|о|и)?(?:ся|сь)?|[а-яё]+[иыауюя]в(?:ший|шая|шие|шись)|[а-яё]{2,}[иаыуя]в|[а-яё]{3,}[ая]сь")
# Words that carry little of their own, and the verbs of speech and being that no book can do without.
_LIGHT = frozenset("""
    если когда чтобы только даже тоже также очень было была были быть будет этот этого этом этой этим того этому этих свой своей своего своих
    своим свою свои себя себе собой него нему ними него неё ним ней них тебя тебе меня мной мною вами вами вам наши ваши который которая которые
    которого которой которых которым более менее можно нужно надо есть нет уже ещё еще после перед через между вокруг возле около потом затем тогда
    теперь сейчас здесь туда сюда куда откуда почему потому поэтому однако хотя будто словно точно просто совсем снова опять вновь один одна одно
    одного одной одним два две три несколько весь вся всё все всего всей всех всем самом самый самого самой деле время раз раза лишь пока ведь
    вдруг сразу мог могла могли может стал стала стали стало сказал сказала сказали спросил спросила ответил ответила говорил говорила
    такой такая такие такого другой другого другие каждый каждого ничего никого никто ничто что-то кто-то какой-то какая-то
""".split())
# Nouns with the ending of a verb.
_NOUNS = frozenset("дело тело село мыло стекло стекла число числа масло масла кресло кресла горло горла крыло крыла одеяло зеркало покрывало начало светило светила сила силы скала стрела игла пила школа смола юла мгла хвала похвала тела дела села зеркала начала одеяла покрывала канала канал зал зала стол стола стула стул пол угол угла "
                   "пепел орёл осёл козёл узел котёл посол посла мысли земли боли роли соли пыли доли воли недели модели капли туфли сабли метал металл материал генерал генерала идеал "
                   "глаза лицо право слева справа зелёная чёрная белая первая вторая голая большая целая левая правая новая старая молодая".split())
# A phrase is worn out when it comes this often, and at least once in so many words.
OFTEN, ONCE_IN = 12, 5000
SHOWN = 8
_LIMIT = 400_000


class Phrases:
    """Counts phrases of two to four words around a verb, whatever the gender and the number of the words."""

    def __init__(self) -> None:
        self.words = 0
        self.counts: Counter[tuple[str, ...]] = Counter()
        self.forms: dict[tuple[str, ...], Counter[str]] = {}
        self.names: set[str] = set()

    def read(self, text: str) -> None:
        run: list[str] = []
        opening = True
        for token in _WORD.findall(text):
            if not token[0].isalpha() or not ("а" <= token[0].lower() <= "я" or token[0] in "ёЁ"):
                self._count(run)
                run, opening = [], opening or token in ".!?…—«"
                continue
            self.words += 1
            word = token.lower()
            if token[0].isupper() and not opening:
                # A name in the middle of a sentence; the same word that opens one is a name as well.
                self.names.add(word)
                self._count(run)
                run = []
            else:
                run.append(word)
            opening = False
        self._count(run)
        if len(self.counts) > _LIMIT:
            self.counts = Counter({key: count for key, count in self.counts.items() if count > 1})
            self.forms = {key: self.forms[key] for key in self.counts}

    def _count(self, run: list[str]) -> None:
        for length in (2, 3, 4):
            for start in range(len(run) - length + 1):
                words = run[start:start + length]
                if not (_heavy(words[0]) or words[0] in ("не", "ни", "в", "на", "с", "из")) or not _heavy(words[-1]) \
                        or sum(map(_heavy, words)) < 2 or not any(map(_verb, words)):
                    continue
                key = tuple(word[:5] for word in words)
                self.counts[key] += 1
                self.forms.setdefault(key, Counter())[" ".join(words)] += 1

    def worn(self) -> list[tuple[str, int]]:
        """The phrases that the book repeats far too often, each in its most common form, the most frequent first."""
        least = max(OFTEN, self.words // ONCE_IN)
        often = [(key, count) for key, count in self.counts.most_common() if count >= least
                 and not any(word in self.names for form in self.forms[key] for word in form.split())]
        found: list[tuple[tuple[str, ...], int]] = []
        for key, count in often:
            longer = next((other for other, amount in often if len(other) > len(key) and _within(key, other) and amount * 10 >= count * 7), None)
            if longer is None and not any(_shared(key, other) for other, _ in found):
                found.append((key, count))
        return [(self.forms[key].most_common(1)[0][0], count) for key, count in found]


@lru_cache(maxsize=65536)
def _heavy(word: str) -> bool:
    return len(word) >= 4 and word not in _LIGHT or word in ("губ", "лба", "рот", "рта")


@lru_cache(maxsize=65536)
def _verb(word: str) -> bool:
    return len(word) >= 4 and word not in _LIGHT and word not in _NOUNS and _VERB.fullmatch(word) is not None


def _shared(one: tuple[str, ...], other: tuple[str, ...]) -> bool:
    """Whether two words in a row are the same: «энергия хлынула в» and «духовная энергия хлынула» are one phrase."""
    return any(pair in {other[at:at + 2] for at in range(len(other) - 1)} for pair in (one[at:at + 2] for at in range(len(one) - 1)))


def _within(short: tuple[str, ...], long: tuple[str, ...]) -> bool:
    return any(long[start:start + len(short)] == short for start in range(len(long) - len(short) + 1))
