"""A sentence that the translation leaves out is named; a free translation of all of them is left alone."""

from __future__ import annotations

import unittest

from ai_translator.omitted import added_sentence, another_text, omitted_sentence

PARAGRAPHS = (
    (("雪下了一整夜，山路已经看不见了。", "Снег валил всю ночь, и горную дорогу занесло."), ("他站在庙门口，手里握着一把旧剑。", "Он стоял у ворот храма, сжимая в руке старый меч."),
     ("老和尚端来一碗热汤，劝他先吃饭再走。", "Старый монах принёс миску горячего супа и уговаривал его сперва поесть.")),
    (("母亲坐在灯下补衣服，一句话也没说。", "Мать молча чинила одежду при свете лампы."), ("窗外传来狗叫声，好像有人走进了院子。", "За окном залаяла собака: похоже, во двор кто-то вошёл."),
     ("父亲放下酒杯，拿起墙上的猎枪。", "Отец поставил рюмку и снял со стены ружьё."), ("孩子吓得躲到了床底下。", "Ребёнок с перепугу забился под кровать.")),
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

    def test_nothing_to_tell(self) -> None:
        for source, translation in (("他来了。", "Он пришёл."), ("他来了。她走了。", ""), ("", "Он пришёл."), ("他画蛇添足地补了一句。大家都笑了。", "Он добавил фразу, нужную, как собаке пятая нога. Все рассмеялись."),
                                    ("他喝了很多酒。第二天头疼得厉害。", "Другая книга о совсем иных вещах.")):
            with self.subTest(source):
                self.assertIsNone(omitted_sentence(source, translation))


if __name__ == "__main__":
    unittest.main()
