"""The reader of a remark doesn't read Chinese: the words of the original stand with their meaning."""

import re
import tempfile
import unittest
from pathlib import Path

from ai_translator import glosses
from ai_translator.checking import Check, seen_places
from ai_translator.glosses import explained, meaning, plain
from ai_translator.pipeline import paragraph_doubts


class GlossesTests(unittest.TestCase):
    def test_every_word_stands_in_the_table_once_and_is_chinese(self):
        seen = set()
        for line in glosses._TABLE.strip().splitlines():
            told, words = line.split(": ")
            self.assertNotRegex(told, r"[\u4e00-\u9fff()«»]")
            for word in words.split():
                self.assertRegex(word, r"^[A\u4e00-\u9fff…]+$", line)
                self.assertNotIn(word, seen, line)
                seen.add(word)
        self.assertGreater(len(seen), 3500)

    def test_the_meaning_of_a_word_and_of_a_phrase_that_ends_in_it(self):
        for words, told in (("锋利", "острый"), ("很锋利", "острый"), ("加了三天班", "работать сверхурочно"), ("比他高", "выше"),
                            ("火车晚点", "задержка"), ("把伞让给她", "уступить другим, поделиться"), ("把绳解开", "развязать")):
            with self.subTest(words=words):
                self.assertEqual(meaning(words), told)

    def test_a_part_that_says_something_else_explains_nothing(self):
        # 背着 of 背着背包 is no «тайком», 不 turns the word, and nobody knows 甲乙丙.
        for words in ("背着篓子", "并不好看", "没有看穿", "甲乙丙", "山", ""):
            with self.subTest(words=words):
                self.assertIsNone(meaning(words))

    def test_a_remark_is_explained_once_and_can_be_read_back(self):
        source, translation = "剑刃锋利无比，他不敢用手去碰。", "Лезвие было совсем тупым, и он не решался его коснуться."
        reason = paragraph_doubts(source, translation)[0]
        told = explained(reason)
        self.assertIn("锋利", told)
        self.assertRegex(told, r"\(острый\), а в переводе «тупым»")
        self.assertEqual(explained(told), told)
        self.assertEqual(plain(told), str(reason))

    def test_a_remark_without_chinese_words_stays(self):
        for reason in ("Оригинал заканчивается вопросом, а в переводе вопроса нет.", "В оригинале 三百里, это около 150 км, а в переводе «300 км».",
                       "В оригинале 张伟 («Чжан Вэй»), а в переводе «Ли Мин».", "В переводе остались иероглифы: 甲乙."):
            with self.subTest(reason=reason):
                self.assertEqual(explained(reason), reason)
                self.assertEqual(plain(reason), reason)
        self.assertEqual(explained("В переводе остались иероглифы: 公主."), "В переводе остались иероглифы: 公主 (принцесса).")

    def test_a_list_with_meanings_and_one_without_them_are_the_same_list(self):
        with tempfile.TemporaryDirectory() as folder:
            book, translation = Path(folder, "book.txt"), Path(folder, "book.ru.txt")
            book.write_text("剑刃锋利无比，他不敢用手去碰。\n他每天早上都去河边打水。", encoding="utf-8")
            translation.write_text("Лезвие было совсем тупым, и он не решался его коснуться.\nКаждое утро он ходил к реке за водой.", encoding="utf-8")
            check = Check(book, translation)
            self.assertEqual(len(check.found), 1)
            for kind in (".txt", ".csv", ".xlsx"):
                saved = Path(folder, f"list{kind}")
                check.write_places(saved, kind)
                again = Check(book, translation)
                again.leave_out(seen_places(saved))
                self.assertEqual((again.found, again.left_out), ([], (1, 0)))
            old = Path(folder, "old.txt")
            text = Path(folder, "list.txt").read_text(encoding="utf-8")
            self.assertIn("(острый)", text)
            old.write_text(re.sub(r" \(острый\)", "", text), encoding="utf-8")
            again = Check(book, translation)
            again.leave_out(seen_places(old))
            self.assertEqual(again.found, [])
            check.write_places(page := Path(folder, "list.html"), ".html")
            shown = page.read_text(encoding="utf-8")
            self.assertIn("(острый)", shown)
            # The remark for the model stays as the checks word it.
            self.assertRegex(shown, r'data-remark="В оригинале 锋利[^"(]*, а в переводе «тупым»')


if __name__ == "__main__":
    unittest.main()
