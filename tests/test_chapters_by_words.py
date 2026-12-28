"""A translation whose chapters are numbered or divided in another way than those of its original is compared chapter by chapter all the same."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from test_qualities_by_both_ends import RIGHT

from ai_translator.checking import Check
from ai_translator.formats import read_book
from ai_translator.ready import read_ready

# Eight paragraphs to a chapter.
CHAPTERS = [RIGHT[start:start + 8] for start in range(0, 160, 8)]


class ChaptersTests(TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source, self.translation = Path(folder.name) / "a.txt", Path(folder.name) / "ru.txt"
        self.source.write_text("\n".join(line for number, chapter in enumerate(CHAPTERS, 1) for line in (f"第{number}章 路", *(source for source, _ in chapter))), encoding="utf-8")

    def written(self, chapters):
        self.translation.write_text("\n".join(line for heading, chapter in chapters for line in (*([heading] if heading else []), *(text for _, text in chapter))), encoding="utf-8")
        return [reason for _, kind, reason in Check(self.source, self.translation).found]

    def test_the_numbers_went_apart(self):
        for name, number in (("one more", lambda number: number + (number > 5)), ("one less", lambda number: number - (number > 5)), ("one number for all", lambda number: 1)):
            with self.subTest(name):
                found = self.written((f"Глава {number(place)}. Дорога", chapter) for place, chapter in enumerate(CHAPTERS, 1))
                self.assertEqual(len(found), 1, found)
                self.assertIn("пронумерованы иначе", found[0])

    def test_a_prologue(self):
        found = self.written(("Пролог" if place == 1 else f"Глава {place - 1}. Дорога", chapter) for place, chapter in enumerate(CHAPTERS, 1))
        self.assertLessEqual(len(found), 2, found)

    def test_chapters_in_two_parts(self):
        for name, heading in (("dot", "Глава {}.{}"), ("part", "Глава {}. Часть {}"), ("brackets", "Глава {} ({}/2)")):
            with self.subTest(name):
                found = self.written((heading.format(place, part + 1), chapter[4 * part:4 * part + 4]) for place, chapter in enumerate(CHAPTERS, 1) for part in range(2))
                self.assertLessEqual(len(found), 2, found)
        found = self.written((f"Глава {2 * place + part + 1}", chapter[4 * part:4 * part + 4]) for place, chapter in enumerate(CHAPTERS) for part in range(2))
        self.assertLessEqual(len(found), 2, found)
        self.assertIn("Такого заголовка в оригинале нет: перевод делит главы по-своему. Таких строк 20.", found)

    def test_two_chapters_in_one(self):
        found = self.written((f"Глава {place + 1}", [*CHAPTERS[place], *CHAPTERS[place + 1]]) for place in range(0, 20, 2))
        self.assertLessEqual(len(found), 1, found)

    def test_a_translation_from_the_middle_that_counts_from_one(self):
        found = self.written((f"Глава {place}", chapter) for place, chapter in enumerate(CHAPTERS[9:], 1))
        self.assertEqual(len(found), 2, found)
        self.assertIn("без перевода", found[0])

    def test_lost_chapters_are_still_told(self):
        found = self.written((f"Глава {place - 2 * (place > 7)}", chapter) for place, chapter in enumerate(CHAPTERS, 1) if place not in (7, 8))
        self.assertTrue(any("Отсюда подряд 18 абзацев без перевода." in reason for reason in found), found)
        self.assertLessEqual(len(found), 3, found)

    def test_a_ready_translation_is_taken_by_words(self):
        self.written((f"Глава {place + (place > 5)}", chapter) for place, chapter in enumerate(CHAPTERS, 1))
        units = [unit for section in read_book(self.source).sections for unit in section]
        taken = read_ready(self.translation, self.source, units, None, {}).texts
        right = dict(pair for chapter in CHAPTERS for pair in chapter)
        wrong = [units[place].source for place, text in taken.items() if units[place].source in right and right[units[place].source] != text]
        self.assertEqual(wrong, [])
        self.assertGreater(len(taken), 170)
