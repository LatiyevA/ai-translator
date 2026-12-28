"""Who does what: a person of the book named instead of another, or two that changed places."""

import re
from collections import defaultdict
from collections.abc import Mapping
from typing import NamedTuple

from .names import CAPITALISED, SYLLABLES, WORDS, declined
from .numerals import _simplified
from .sentences import paired_sentences

# «Он» of the original is often named in Russian, so such a paragraph says nothing of a name that it lacks.
_SOMEBODY = re.compile("[他她它其谁]|对方|这[人位]|那[人位]|两人|二人|众人")
# After these words the first name of a sentence is not who acts: 李明身后, 李明和王强, 李明被王强打了.
_NOT_ACTING = re.compile("的|[和与跟同及向对朝往从由被给让叫使受挨听看见遇问]|身[后前旁边上]|[后前旁]面|面前|背后|对面|[、，,：:“「]")
_TO_WHOM = re.compile("(?:[被让叫由和与跟]|(?<![交送递还留拿带寄借])给)$")
# «Ли Мин и Ван Цян» do it together, and «получил от» turns the sentence round.
_TOGETHER = re.compile(r"\s(?:и|со?)\s+(?:\S+\s+)?$|вдво|вместе|оба|обо|друг|получ|принял|взял|достал|услышал|узнал", re.IGNORECASE)
_OPENING = re.compile(r"^[\s—–«„“\"]*")


class Person(NamedTuple):
    term: str
    name: str
    words: tuple[str, ...]


class People:
    """The people of a book by their names in both languages."""

    def __init__(self, names: Mapping[str, str]) -> None:
        self.people: list[Person] = []
        for term, name in names.items():
            words = tuple(WORDS.split(name.replace("ё", "е")))
            if 2 <= len(term) <= 4 and 2 <= len(words) <= 3 and all(map(SYLLABLES.fullmatch, words)):
                self.people.append(Person(_simplified(term), name, words))
        # Two people of the same Russian name cannot be told apart.
        amounts = [person.words for person in self.people]
        self.people = [person for person in self.people if amounts.count(person.words) == 1]
        self.by_letter: dict[str, list[Person]] = defaultdict(list)
        for person in self.people:
            self.by_letter[person.words[0][0]].append(person)
        self.terms = re.compile("|".join(map(re.escape, sorted((person.term for person in self.people), key=len, reverse=True)))) if self.people else None

    def _written(self, translation: str) -> list[tuple[int, Person, str]]:
        """The full names of the translation with their places."""
        found = []
        for match in CAPITALISED.finditer(translation.replace("ё", "е")):
            run = WORDS.split(match[0])
            for start in range(len(run)):
                for person in self.by_letter.get(run[start][0], ()):
                    here = run[start:start + len(person.words)]
                    if len(here) == len(person.words) and all(map(declined, here, person.words)):
                        found.append((match.start() + sum(len(word) + 1 for word in run[:start]), person, " ".join(here)))
        return found

    def confused(self, source: str, translation: str) -> str | None:
        """The remark on a person of this paragraph who is another one in its translation."""
        if self.terms is None:
            return None
        plain = _simplified(source)
        if not (ours := {found[0] for found in self.terms.finditer(plain)}):
            return None
        theirs = self._written(translation)
        there = {person.term for _, person, _ in theirs}
        words = translation.replace("ё", "е")
        lost = [person for person in self.people if person.term in ours and person.term not in there
                # The given name or the surname alone names the person too.
                and not any(re.search(rf"(?<!\w){re.escape(word[:-1] if len(word) > 3 else word)}", words) for word in person.words)]
        strange = [(person, written) for _, person, written in theirs if person.term not in ours and not set(person.term) & set(plain)]
        if lost and strange and not _SOMEBODY.search(plain):
            return f"В оригинале {lost[0].term} («{lost[0].name}»), а в переводе «{strange[0][1]}»."
        if len(there & ours) < 2:
            return None
        for one, other in paired_sentences(source, translation) or ((source, translation),):
            if (changed := self._changed(_simplified(one), other)) is not None:
                return f"Предложение оригинала начинается с {changed[0].term} («{changed[0].name}»), а перевод с «{changed[1].name}». Проверьте, кто что делает."
        return None

    def _changed(self, source: str, translation: str) -> tuple[Person, Person] | None:
        assert self.terms is not None
        order = [(found.start(), found[0]) for found in self.terms.finditer(source)]
        theirs = self._written(translation)
        if len(order) != 2 or len(theirs) != 2 or {term for _, term in order} != {person.term for _, person, _ in theirs} or order[0][1] == order[1][1]:
            return None
        (first, one), (second, _) = order
        (place, person, written), (after, companion, _) = theirs
        between = source[first + len(one):second]
        opening = _OPENING.match(translation)
        if (source[:first].strip("“「\"' ") or person.term == one or _NOT_ACTING.match(between) or _TO_WHOM.search(between)
                or opening is None or place != opening.end() or written != " ".join(person.words)
                or _TOGETHER.search(translation[place + len(written):after])):
            return None
        return companion, person
