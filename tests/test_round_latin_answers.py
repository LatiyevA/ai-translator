"""Answers with Latin names, full-width Latin in the original, and a required name split by markup."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.formats import Unit
from ai_translator.pipeline import InvalidAnswer, Piece, _translations


def piece(text: str, markers: frozenset[str] = frozenset()) -> Piece:
    return Piece(Unit(text, lambda value: None, markup_markers=markers), text, True, True, 0, 0)


def answer(*texts: str) -> dict:
    return {"translations": [{"id": index, "text": text} for index, text in enumerate(texts, 1)]}


class LatinAnswerTests(TestCase):
    def test_names_and_titles_kept_in_latin_letters_are_accepted(self):
        for source, text in (("他打开了微软办公软件。", "Он открыл Microsoft Office."),
                             ("他在纽约时报工作。", "Он работал в The New York Times."),
                             ("他唱起了《昨日重现》。", "Он запел «Yesterday Once More».")):
            with self.subTest(source=source):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_sentence_in_english_is_still_refused(self):
        with self.assertRaisesRegex(InvalidAnswer, "связный русский текст"):
            _translations(answer("Он сказал: «i do not know what you are talking about at all»."),
                          [piece("他说：“我不知道你在说什么。”")])

    def test_full_width_latin_in_the_original_counts_as_latin(self):
        source = "屏幕上显示着“ＧＡＭＥ　ＯＶＥＲ，ＴＲＹ　ＡＧＡＩＮ”。"
        text = "На экране горело «GAME OVER, TRY AGAIN»."
        self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_required_name_split_by_markup_is_found(self):
        strict = {"哈利波特": {"ru": "Гарри Поттер", "forms": []}}
        group = [piece("哈利⟦A1⟧波特", frozenset({"⟦A1⟧"}))]
        self.assertEqual(_translations(answer("Гарри⟦A1⟧Поттер"), group, strict=strict), ["Гарри⟦A1⟧Поттер"])
        with self.assertRaisesRegex(InvalidAnswer, "пропущена форма"):
            _translations(answer("Гарри⟦A1⟧Уизли"), group, strict=strict)


class QuotedAndDeclinedTests(TestCase):
    def test_quoted_written_characters_in_a_wordplay_are_accepted(self):
        source = "“日”加“月”就是“明”，“木”加“木”就是“林”，“人”加“木”就是“休”。"
        text = "«日» плюс «月» даёт «明», «木» и «木» — «林», а «人» и «木» — «休»."
        self.assertEqual(_translations(answer(text), [piece(source)]), [text])

    def test_a_declined_rendering_of_a_longer_word_excuses_a_one_character_name(self):
        glossary = {"王": "Ван", "王后": "королева"}
        strict = {"王": {"ru": "Ван", "forms": []}}
        group = [piece("王后走进了大厅。"), piece("他向王后鞠躬。")]
        texts = ["Королева вошла в зал.", "Он поклонился королеве."]
        self.assertEqual(_translations(answer(*texts), group, glossary=glossary, strict=strict), texts)
        with self.assertRaisesRegex(InvalidAnswer, "пропущена форма"):
            _translations(answer("Царь вошёл в зал.", "Он поклонился ему."), [piece("王走进了大厅。"),
                                                                         piece("他向王鞠躬。")],
                          glossary=glossary, strict=strict)

    def test_quoted_dialogue_left_in_chinese_is_refused(self):
        with self.assertRaisesRegex(InvalidAnswer, "китайские иероглифы"):
            _translations(answer("Он сказал: «我们走吧»."), [piece("他说：“我们走吧。”")])

    def test_a_gloss_in_brackets_and_a_mixed_title_may_keep_characters(self):
        for source, text in (("他读了道德经。", "Он прочёл «Дао дэ цзин» (道德经)."),
                             ("他读了道德经。", "Он прочёл «Дао дэ цзин 道德经».")):
            with self.subTest(text=text):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])


class GlossaryWordTests(TestCase):
    def test_a_word_holding_a_one_character_name_keeps_its_own_rendering(self):
        from ai_translator.pipeline import _entries

        known = {"王": {"ru": "Ван", "forms": []}, "哈利": {"ru": "Гарри", "forms": []}}
        response = {"entries": [{"zh": "王子", "ru": "принц"}, {"zh": "哈利的魔杖", "ru": "палочка"},
                                {"zh": "哈利的猫头鹰", "ru": "сова Гарри"}]}
        self.assertEqual(_entries(response, ["王子拿起哈利的魔杖，看着哈利的猫头鹰。"], known),
                         {"王子": "принц", "哈利的猫头鹰": "сова Гарри"})

    def test_a_term_with_hidden_characters_is_left_out(self):
        from ai_translator.pipeline import _entries

        source = ["师\u200b父来了。", "长\x0c老来了。", "师父来了。"]
        response = {"entries": [{"zh": "师\u200b父", "ru": "учитель"}, {"zh": "长\x0c老", "ru": "старейшина"},
                                {"zh": "师父", "ru": "учитель"}]}
        self.assertEqual(_entries(response, source, {}), {"师父": "учитель"})


class ShortLineTests(TestCase):
    def test_a_short_line_returned_in_chinese_is_refused(self):
        for source, text in (("“走吧。”", "«走吧.»"), ("“好！”", "«好!»"), ("“是你？”", "«是你?»"), ("走吧。", "«走吧»"),
                             ("他说：“走吧。”", "(走吧)")):
            with self.subTest(text=text), self.assertRaises(InvalidAnswer):
                _translations(answer(text), [piece(source)])
        self.assertEqual(_translations(answer("«Пошли.»"), [piece("“走吧。”")]), ["«Пошли.»"])

    def test_a_name_kept_in_latin_letters_may_stand_alone(self):
        for source, text in (("《加州旅馆》", "«Hotel California»"), ("《纽约时报》", "«The New York Times»"),
                             ("微软办公软件", "Microsoft Office")):
            with self.subTest(text=text):
                self.assertEqual(_translations(answer(text), [piece(source)]), [text])
        for source, text in (("他走了。", "He left."), ("我不知道你在说什么。", "I Do Not Know What You Say")):
            with self.subTest(text=text), self.assertRaises(InvalidAnswer):
                _translations(answer(text), [piece(source)])
        with self.assertRaises(InvalidAnswer):
            _translations(answer("«I do not know»"), [piece("他说：“我不知道。”")])


class ShortNameTests(TestCase):
    def test_a_short_name_is_not_found_in_a_common_word(self):
        strict = {"李": {"ru": "Ли", "forms": []}}
        group = [piece("李和王是朋友。"), piece("李走了。")]
        with self.assertRaisesRegex(InvalidAnswer, "пропущена форма"):
            _translations(answer("Он и Ван дружат.", "Неизвестно, ушёл ли он."), group, strict=strict)
        texts = ["Ли и Ван дружат.", "ЛИ УШЁЛ."]
        self.assertEqual(_translations(answer(*texts), group, strict=strict), texts)
        moon = {"龙儿": {"ru": "Лун", "forms": ["Луну", "Луна"]}}
        with self.assertRaisesRegex(InvalidAnswer, "пропущена форма"):
            _translations(answer("Она подняла голову и посмотрела на луну."), [piece("龙儿抬头看着月亮。")],
                          strict=moon)
