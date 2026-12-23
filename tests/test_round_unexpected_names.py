"""Round 233: a character whom the translation names although the original nearby does not."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.names import Strangers
from ai_translator.pipeline import Piece
from ai_translator.proofreading import Proofreading

GLOSSARY = {"李梅": "Ли Мэй", "张伟": {"ru": "Чжан Вэй", "forms": []}, "青云": "Цинъюнь", "京城": "Столица"}


class UnexpectedNameTests(TestCase):
    def report(self, *batches):
        rows = []
        report = Proofreading(rows.append)
        for number, batch in enumerate(batches, 1):
            units = [Unit(source, lambda text: None) for source, _ in batch]
            group = [Piece(unit, unit.source, True, True, 0, 0, address=(number, index, 1)) for index, unit in enumerate(units, 1)]
            report.unexpected_names(group, [source for source, _ in batch], [text for _, text in batch], GLOSSARY)
        return [((row["section"], row["block"]), row["reason"].split("»")[0]) for row in rows]

    def test_a_name_out_of_nowhere(self):
        self.assertEqual(self.report([("他走了。", "Он позвал Чжан Вэя и ушёл."), ("李梅笑了。", "Ли Мэй улыбнулась.")]),
                         [((1, 1), "В переводе «Чжан Вэя")])

    def test_what_may_stand_for_the_name(self):
        # A pronoun after a batch with the name, a nickname with a character of it, and names that are no people.
        self.assertEqual(self.report([("张伟来了。", "Чжан Вэй пришёл.")], [("他走了。", "Чжан Вэй ушёл.")]), [])
        self.assertEqual(self.report([("梅姐走了。", "Ли Мэй ушла."), ("他回去了。", "Он вернулся в Столицу Цинъюнь.")]), [])
        self.assertEqual(self.report([("张伟来了。", "Чжан Вэй пришёл.")], [("天亮了。", "Рассвело.")], [("他走了。", "Чжан Вэй ушёл.")]),
                         [((3, 1), "В переводе «Чжан Вэй")])

    def test_traditional_and_simplified_are_one_name(self):
        self.assertEqual(Strangers({"張偉": "Чжан Вэй"}).find("Чжан Вэй ушёл.", "张三走了。"), [])
        self.assertEqual(Strangers({"張偉": "Чжан Вэй", "王强": "Ван Цян"}).find("Чжан Вэй и Ван Цяном.", "他"),
                         [("Чжан Вэй", "Чжан Вэй"), ("Ван Цян", "Ван Цяном")])
