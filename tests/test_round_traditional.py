"""A book in Traditional characters gets the same help as one in Simplified characters."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.negations import lost_negation
from ai_translator.opposites import opposite_doubt
from ai_translator.sentence_numbers import number_doubt
from ai_translator.txt_structure import site_line


class TraditionalTests(TestCase):
    def test_lines_of_a_site(self):
        for line in ("親,點擊進去,給個好評呗,分數越高更新越快", "加入書簽", "加入書籤", "手機用戶請瀏覽m.biquge.com閱讀，更優質的閱讀體驗。",
                     "手機閱讀更方便，掃描二維碼", "本章未完，請點擊下一頁繼續閱讀！"):
            with self.subTest(line):
                self.assertTrue(site_line(line))
        for line in ("他點擊下一頁。", "手機響了。", "她把書籤夾在書裡。"):
            with self.subTest(line):
                self.assertFalse(site_line(line))

    def test_proofreading(self):
        self.assertIsNotNone(lost_negation("她不喜歡他。", "Он ей нравится."))
        self.assertIsNone(lost_negation("她豈會不喜歡他。", "Он ей нравится."))
        self.assertIsNone(number_doubt("農歷五月十五", "Середина июня"))
        self.assertIsNotNone(opposite_doubt("他輸了。", "Он победил."))
        self.assertIsNotNone(opposite_doubt("她把房子賣了。", "Она купила дом."))
