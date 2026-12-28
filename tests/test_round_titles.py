"""Round 264: what the book names in brackets, 《九阳真经》 or 【系统提示】, has one name in Russian."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import Piece
from ai_translator.proofreading import Proofreading

USUAL = [("他练《九阳真经》。", "Он изучал «Канон Девяти Солнц»."), ("《九阳真经》在哪里？", "Где «Канон Девяти Солнц»?"),
         ("他在《九阳真经》里看到。", "Он увидел это в «Каноне Девяти Солнц».")]
OTHER = ("《九阳真经》不见了。", "«Сутра Девяти Ян» пропала.")


class TitlesTests(TestCase):
    def rows(self, *paragraphs, glossary=None):
        rows = []
        report = Proofreading(rows.append)
        units = [Unit(source, lambda text: None) for source, _ in paragraphs]
        group = [Piece(unit, unit.source, True, True, 0, 0, address=(1, number, 1)) for number, unit in enumerate(units, 1)]
        report.bracketed(group, [source for source, _ in paragraphs], [text for _, text in paragraphs])
        report.finish(glossary or {})
        return rows

    def test_the_rare_rendering_is_named_with_the_usual_one(self):
        row, = self.rows(*USUAL, OTHER)
        self.assertEqual((row["block"], row["status"], row["attention"]), (4, "title_varies", True))
        self.assertEqual(row["reason"], "九阳真经 в книге обычно «Канон Девяти Солнц» (3), а здесь «Сутра Девяти Ян».")
        self.assertEqual(row["remark"], "九阳真经 переводится «Канон Девяти Солнц».")
        self.assertIn("Сутра Девяти Ян", row["translation_excerpt"])
        self.assertNotIn("sure", row)

    def test_a_title_inside_a_speech(self):
        self.assertEqual([row["block"] for row in self.rows(
            *USUAL, ("“我有《九阳真经》。”他说。", "— У меня есть «Сутра Девяти Ян», — сказал он."),
            ("“我有《九阳真经》。”他说。", "«У меня есть „Сутра Девяти Ян“», — сказал он."),
            ("“我有《九阳真经》。”他说。", "— У меня есть «Канон Девяти Солнц», — сказал он."))], [])
        # Two of three against four is no rare one; one against three is.
        self.assertEqual([row["block"] for row in self.rows(
            *USUAL, ("“我有《九阳真经》。”他说：“走。”", "— У меня есть «Сутра Девяти Ян», — сказал он. — Идём."))], [4])

    def test_messages_of_the_system(self):
        sign = ("【任务完成】", "【Задание выполнено】")
        row, = self.rows(sign, ("【任务完成】", "[Задание выполнено.]"), sign, sign, ("【任务完成】", "[Квест завершён]"))
        self.assertEqual((row["block"], row["remark"]), (5, "任务完成 переводится «Задание выполнено»."))

    def test_a_message_with_another_number_each_time(self):
        lines = [(f"【获得经验值{number}点】", f"[Получено очков опыта: {number}]") for number in ("10", "250", "1000")]
        row, = self.rows(*lines, ("【获得经验值7点】", "[Вам начислено 7 единиц опыта]"))
        self.assertEqual(row["reason"], "获得经验值N点 в книге обычно «Получено очков опыта: N» (3), а здесь «Вам начислено N единиц опыта».")

    def test_the_labels_of_a_status_window(self):
        for usual, other in (
            (("【等级：{}】", "[Уровень: {}]"), ("【等级：9】", "[Ранг: 9]")),
            (("等级：{}", "Уровень: {}"), ("等级：9", "Ранг: 9")),
            (("【姓名：林凡，等级：{}】", "[Имя: Линь Фань, уровень: {}]"), ("【姓名：林凡，等级：9】", "[Имя: Линь Фань, ранг: 9]")),
        ):
            with self.subTest(usual[0]):
                lines = [tuple(text.format(number) for text in usual) for number in (1, 2, 3)]
                row, = self.rows(*lines, other)
                self.assertEqual((row["block"], row["remark"].lower()), (4, "等级 переводится «уровень»."))

    def test_speech_after_a_colon_is_no_label(self):
        lines = [("林凡说道：快走", "Линь Фань сказал: быстрее")] * 3
        self.assertEqual(self.rows(*lines, ("林凡说道：快走", "Он бросил: быстрее")), [])

    def test_what_says_nothing(self):
        for name, paragraphs, glossary in (
            ("an even split", [*USUAL, OTHER, OTHER], {}),
            ("too few places", [*USUAL[:2], OTHER], {}),
            ("a term of the glossary", [*USUAL, OTHER], {"九阳真经": "Канон Девяти Солнц"}),
            ("quotes that cannot be paired", [*USUAL, ("《九阳真经》和《易经》。", "«Сутра Девяти Ян».")], {}),
            ("a title left out", [*USUAL, ("《九阳真经》不见了。", "Книга пропала.")], {}),
            ("another case", [*USUAL, ("他说起《九阳真经》。", "Он говорил о «канонах девяти солнц».")], {}),
        ):
            with self.subTest(name):
                self.assertEqual(self.rows(*paragraphs, glossary=glossary), [])

    def test_an_address_kept_in_one_place_and_translated_in_another(self):
        usual = [("师兄来了。", "Шисюн пришёл."), ("大师兄笑了。", "Старший шисюн улыбнулся."), ("“师兄！”", "— Шисюн!"), ("他看见师兄。", "Он увидел шисюна.")]
        row, = self.rows(*usual, ("師兄走了。", "Старший брат ушёл."))
        self.assertEqual((row["block"], row["status"], row["reason"]),
                         (5, "title_varies", "師兄 в книге обычно «шисюн» (4), а здесь «старший брат»."))
        for paragraphs in ([*usual, ("师兄走了。", "Он ушёл.")], [*usual, ("师兄走了。", "Шисюн, старший брат по учению, ушёл.")],
                           [*usual[:3], ("师兄走了。", "Старший брат ушёл.")], [*usual, *[("师兄走了。", "Старший брат ушёл.")] * 2],
                           [*usual, ("他的哥哥走了。", "Его старший брат ушёл.")]):
            with self.subTest(paragraphs[-1]):
                self.assertEqual(self.rows(*paragraphs), [])
