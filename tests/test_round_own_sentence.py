"""The contrary counts only where the sentence with the word is translated: the next sentence may speak of something else."""

from unittest import TestCase

from ai_translator.pipeline import paragraph_doubts
from ai_translator.sentences import said_near

REST = (("他读了两页书。", "Он прочёл две страницы."), ("院子里很安静。", "Во дворе было тихо."))


class OwnSentenceTests(TestCase):
    def doubts(self, *pairs: tuple[str, str]) -> list[str]:
        return paragraph_doubts("".join(one for one, _ in pairs), " ".join(other for _, other in pairs))

    def test_another_sentence_is_no_translation_of_this_one(self) -> None:
        for pair, other in (
            (("他头疼地看着账单。", "Он с тоской глядел на счёт."), ("他背靠着墙。", "Он прислонился спиной к стене.")),
            (("他蹲下身，看了看狗的脚印。", "Он рассматривал следы у забора."), ("他从马上摔了下来。", "Он упал с коня.")),
            (("音乐停止了。", "Музыка стихла."), ("八十年代初，他来到北京。", "В начале восьмидесятых он приехал в Пекин.")),
        ):
            with self.subTest(pair[0]):
                self.assertEqual([], self.doubts(pair, *REST, other))
                self.assertEqual([], self.doubts(other, *REST, pair))

    def test_its_own_translation_still_counts(self) -> None:
        for pair in (("他把门锁上了。", "Он отпер дверь."), ("一只猫跑过去了。", "Мимо пробежала собака.")):
            for paragraph in ((pair, *REST), (*REST, pair), (REST[0], pair, REST[1])):
                with self.subTest(paragraph[0][0]):
                    self.assertEqual(1, len(self.doubts(*paragraph)))

    def test_a_paragraph_that_cannot_be_divided(self) -> None:
        import re
        self.assertTrue(said_near("他走了", "Он ушёл", 0, re.compile("дом")))
