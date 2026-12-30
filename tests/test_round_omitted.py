"""A sentence that the translation leaves out is named; a free translation of all of them is left alone."""

from __future__ import annotations

import unittest

from ai_translator.omitted import added_clause, added_sentence, another_text, much_shorter, omitted_clause, omitted_sentence
from ai_translator.pipeline import paragraph_doubts

PARAGRAPHS = (
    (("雪下了一整夜，山路已经看不见了。", "Снег валил всю ночь, и горную дорогу занесло."), ("他站在庙门口，手里握着一把旧剑。", "Он стоял у ворот храма, сжимая в руке старый меч."),
     ("老和尚端来一碗热汤，劝他先吃饭再走。", "Старый монах принёс миску горячего супа и уговаривал его сперва поесть.")),
    (("母亲坐在灯下补衣服，一句话也没说。", "Мать молча чинила одежду при свете лампы."), ("窗外传来狗叫声，好像有人走进了院子。", "За окном залаяла собака: похоже, во двор кто-то вошёл."),
     ("父亲放下酒杯，拿起墙上的猎枪。", "Отец поставил рюмку и снял со стены ружьё."), ("孩子吓得躲到了床底下。", "Ребёнок с перепугу забился под кровать.")),
)

LOST_CLAUSES = (
    ("老板娘的脸色一下子变了，端着茶壶的手抖了抖，热水洒了一桌子。", "Хозяйка мигом переменилась в лице, и кипяток разлился по столу.", ("端着茶壶的手抖了抖",)),
    ("刑场上人山人海，他却在人群中一眼看见了那个穿白衣的女子。", "На площади яблоку негде было упасть.", ("他却在人群中一眼看见了那个穿白衣的女子",)),
    ("天还没亮，码头上已经挤满了等船的人，几个小贩在卖热包子。", "Ещё не рассвело, а несколько торговцев продавали горячие пирожки.", ("码头上已经挤满了等船的人",)),
)
WHOLE_CLAUSES = (
    ("老板娘的脸色一下子变了，端着茶壶的手抖了抖，热水洒了一桌子。", "Хозяйка мигом переменилась в лице, рука с чайником дрогнула, и кипяток разлился по столу.", ""),
    ("那封信她一直藏在枕头底下，从没给任何人看过。", "Письмо лежало у неё под подушкой, и о нём никто не знал.", ""),
    ("船沉了，只有他一个人活了下来。", "После крушения уцелел только он.", ""),
    ("外面下着小雨，她没带伞，就那么慢慢地走着。", "Моросило, зонта у неё не было, и она так и шла не спеша.", ""),
    ("父亲一辈子没夸过我，临走那天却当着外人的面说我有出息。", "За всю жизнь отец ни разу меня не похвалил, а в день отъезда при посторонних сказал, что из меня выйдет толк.", ""),
)


class Omitted(unittest.TestCase):
    def test_every_sentence(self) -> None:
        for paragraph in PARAGRAPHS:
            source = "".join(ours for ours, _ in paragraph)
            self.assertIsNone(omitted_sentence(source, " ".join(theirs for _, theirs in paragraph)))
            for lost in range(len(paragraph)):
                with self.subTest(paragraph[lost][0]):
                    found = omitted_sentence(source, " ".join(theirs for number, (_, theirs) in enumerate(paragraph) if number != lost))
                    self.assertEqual(found, paragraph[lost][0])

    def test_added(self) -> None:
        source, translation = "".join(ours for ours, _ in PARAGRAPHS[0][:2]), " ".join(theirs for _, theirs in PARAGRAPHS[0][:2])
        self.assertIsNone(added_sentence(source, translation))
        extra = "Ребёнок спал в кроватке, а мать пила чай у окна и читала письмо."
        self.assertTrue(extra.startswith((added_sentence(source, f"{translation} {extra}") or "?").rstrip("…")))

    def test_another_paragraph(self) -> None:
        for (ours, theirs), (_, other) in zip(PARAGRAPHS[0], PARAGRAPHS[1]):
            with self.subTest(ours):
                self.assertIsNone(another_text(ours, theirs))
                self.assertIsNotNone(another_text(ours, other))

    def test_a_part_of_a_sentence_is_lost(self) -> None:
        for source, translation, lost in LOST_CLAUSES:
            with self.subTest(source):
                self.assertIn(omitted_clause(source, translation), lost)
                self.assertTrue(paragraph_doubts(source, translation))

    def test_words_of_another_book(self) -> None:
        source = "天还没亮，码头上已经挤满了等船的人。"
        translation = "Ещё не рассвело, а на пристани уже толпились люди, ждавшие парохода."
        self.assertIsNone(added_clause(source, translation))
        self.assertEqual(added_clause(source, translation.replace("рассвело,", "рассвело, принцесса сбросила туфли на траву,")), "принцесса сбросила туфли на траву")

    def test_a_free_translation_loses_and_adds_nothing(self) -> None:
        for source, translation, _ in WHOLE_CLAUSES:
            with self.subTest(source):
                self.assertIsNone(omitted_clause(source, translation))
                self.assertIsNone(added_clause(source, translation))
                self.assertFalse(much_shorter(source, translation))

    def test_a_translation_far_too_short(self) -> None:
        source = "少年盘膝坐在瀑布下，任凭冰冷的水流砸在肩头，三天三夜没有挪动半步。"
        self.assertTrue(much_shorter(source, "Юноша сидел под водопадом и не шелохнулся."))
        self.assertFalse(much_shorter("哈哈" * 12 + "！", "Ха-ха-ха!"))
        self.assertFalse(much_shorter("一千二百三十四万五千六百七十八元八角九分整的欠款", "Долг 12 345 678,89 юаня"))

    def test_nothing_to_tell(self) -> None:
        for source, translation in (("他来了。", "Он пришёл."), ("他来了。她走了。", ""), ("", "Он пришёл."), ("他画蛇添足地补了一句。大家都笑了。", "Он добавил фразу, нужную, как собаке пятая нога. Все рассмеялись."),
                                    ("他喝了很多酒。第二天头疼得厉害。", "Другая книга о совсем иных вещах.")):
            with self.subTest(source):
                self.assertIsNone(omitted_sentence(source, translation))


if __name__ == "__main__":
    unittest.main()
