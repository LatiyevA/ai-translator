"""Round 239: a character whom the glossary lacks is still written in one way."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.names import LearnedNames, Strangers, misspelled
from ai_translator.pipeline import Piece
from ai_translator.proofreading import Proofreading

USUAL = [("徐峰走了。", "Сюй Фэн ушёл."), ("他看见徐峰。", "Он увидел Сюй Фэна."), ("徐峰说好。", "— Хорошо, — сказал Сюй Фэн."),
         ("但是徐峰不说话。", "Но Сюй Фэн молчал."), ("她和徐峰走了。", "Она ушла с Сюй Фэном."), ("徐峰笑了。", "Сюй Фэн улыбнулся.")]


class LearnedNamesTests(TestCase):
    def slips(self, *paragraphs, glossary=None):
        names = LearnedNames(glossary or {})
        for place, (source, text) in enumerate(paragraphs):
            names.read(text, source, place)
        return [(slip.place, slip.term, slip.name, slip.written) for slip in names.slips()]

    def test_the_rare_spelling_of_the_same_characters(self):
        self.assertEqual(self.slips(*USUAL, ("徐峰回来了。", "Сюй Фэнь вернулся."), ("徐峰坐下。", "Су Фэн сел.")),
                         [(7, "徐峰", "Сюй Фэн", "Су Фэн"), (6, "徐峰", "Сюй Фэн", "Сюй Фэнь")])

    def test_who_is_another_person(self):
        # 徐芬 is «Сюй Фэнь» by right, and an even split settles nothing.
        self.assertEqual(self.slips(*USUAL, ("徐芬回来了。", "Сюй Фэнь вернулась.")), [])
        self.assertEqual(self.slips(*USUAL, *[("徐峰回来了。", "Сюй Фэнь вернулся.")] * 3), [])
        self.assertEqual(self.slips(*USUAL[:4], ("徐峰回来了。", "Сюй Фэнь вернулся.")), [])
        # 李梅 is with him in every scene and has scenes of her own, so her name is not taken for his.
        together = [(f"{source}李梅笑了。", f"{text} Ли Мэй улыбнулась.") for source, text in USUAL]
        alone = [("李梅来了。", "Ли Мэй пришла.")] * 8
        self.assertEqual(self.slips(*together, *alone, ("徐芬和李梅。", "Сюй Фэнь и Ли Мэй.")), [])
        # The names of the glossary have a check of their own.
        self.assertEqual(self.slips(*USUAL, ("徐峰回来了。", "Сюй Фэнь вернулся."), glossary={"徐峰": "Сюй Фэн"}), [])

    def test_the_report_and_the_check_of_a_new_text(self):
        rows = []
        report = Proofreading(rows.append)
        paragraphs = [*USUAL, ("徐峰回来了。", "Сюй Фэнь вернулся.")]
        units = [Unit(source, lambda text: None) for source, _ in paragraphs]
        group = [Piece(unit, unit.source, True, True, 0, 0, address=(1, number, 1)) for number, unit in enumerate(units, 1)]
        report.unexpected_names(group, [source for source, _ in paragraphs], [text for _, text in paragraphs], {})
        report.finish({})
        self.assertEqual([(row["block"], row["status"], row["remark"], row["sure"]) for row in rows],
                         [(7, "name_misspelled", "Имя 徐峰 пишется «Сюй Фэн».", True)])
        (piece, remark), = report.mendable()
        self.assertEqual(remark, "Имя 徐峰 пишется «Сюй Фэн».")
        self.assertTrue(report.still_wrong(piece, "Сюй Фэнь пришёл.", {}))
        self.assertFalse(report.still_wrong(piece, "Сюй Фэн вернулся.", {}))

    def test_a_name_that_the_whole_book_has_in_an_english_spelling(self):
        texts = [("陈伟走了。", "Чен Вей ушёл."), ("他看见陈伟。", "Он увидел Чена Вея."), ("陈伟说好。", "— Хорошо, — сказал Чен Вей."),
                 ("但是陈伟不说话。", "Но Чен Вей молчал."), ("她和陈伟走了。", "Она ушла с Ченом Веем."), ("陈伟笑了。", "Чен Вей улыбнулся."), ("陈伟坐下。", "Чен Вей сел.")]
        names = LearnedNames({})
        for place, (source, text) in enumerate(texts):
            names.read(text, source, place)
        self.assertEqual((list(names.slips()), names.unusual), ([], [("陈伟", "Чен Вей", "Чэнь Вэй")]))
        # «Е Фан» is a row of syllables as good as any, and still not how 葉凡 is read. A declined form is no other name.
        for term, forms, usual in (("葉凡", ["Е Фан"] * 6, ["Е Фань"]), ("司马懿", ["Сыма Ий"] * 6, []), ("司马徽", ["Сыма Хуй"] * 6, ["Сыма Хуэй"]),
                                   ("孙阳", ["Сунь Яна"] * 6, []), ("叶凡", ["Е Фань"] * 6, []), ("叶乐", ["Е Лэ"] * 6, []), ("王龙", ["Ванг Лонг"] * 6, ["Ван Лун"])):
            with self.subTest(term):
                names = LearnedNames({})
                for place, form in enumerate(forms):
                    names.read(f"Он видел, как {form} ушёл.", f"他看见{term}走了{'吗呢吧啊呀了'[place]}", place)
                self.assertEqual((list(names.slips()), [name for _, _, name in names.unusual]), ([], usual))
        for paragraphs, glossary in ((texts[:5], {}), (texts, {"陈伟": "Чен Вей"}), (USUAL, {})):
            names = LearnedNames(glossary)
            for place, (source, text) in enumerate(paragraphs):
                names.read(text, source, place)
            self.assertEqual((list(names.slips()), names.unusual), ([], []))


class OneLetterTests(TestCase):
    def test_a_surname_of_one_letter_is_seen(self):
        self.assertEqual("Е Фан", misspelled("Е Фань", "Вошёл Е Фан.", ()))
        self.assertIsNone(misspelled("Е Фань", "Вошёл с Е Фанем.", ()))
        self.assertEqual([("Е Фань", "Е Фаня")], Strangers({"叶凡": "Е Фань"}).find("Он увидел Е Фаня.", "他看见了他。"))
