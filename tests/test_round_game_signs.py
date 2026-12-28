from unittest import TestCase

from ai_translator.tidy import uniform_signs


class GameSignsTests(TestCase):
    def test_all_messages_stand_in_the_brackets_that_most_have(self):
        for usual, mine in ("[]", "【】"), ("【】", "[]"):
            with self.subTest(usual):
                texts = [f"{usual[0]}Опыт +{number}{usual[1]}" for number in range(6)]
                sources = [f"【经验+{number}】" for number in range(6)]
                rest = [("【任务完成】", f"{mine[0]}Задание выполнено{mine[1]}", f"{usual[0]}Задание выполнено{usual[1]}"),
                        ("【获得《剑诀》】", "«Получен „Канон меча“»", f"{usual[0]}Получен «Канон меча»{usual[1]}"),
                        ("【力】【敏】", f"{mine[0]}Сила{mine[1]} {mine[0]}Ловкость{mine[1]}", f"{usual[0]}Сила{usual[1]} {usual[0]}Ловкость{usual[1]}"),
                        ("他说：【走】", "Он сказал: «Иди»", "Он сказал: «Иди»"), ("他走了[1]。", f"Он {mine}ушёл[1].", f"Он {mine}ушёл[1].")]
                self.assertEqual(uniform_signs(texts + [text for _, text, _ in rest], sources + [source for source, *_ in rest]),
                                 texts + [wanted for *_, wanted in rest])

    def test_a_book_without_a_custom_stays(self):
        sources = ["【任务完成】"] * 8
        for texts in (["[Готово]"] * 4 + ["【Готово】"] * 4, ["[Готово]"] * 4, ["«Готово»"] * 8):
            self.assertEqual(uniform_signs(texts, sources[:len(texts)]), texts)
