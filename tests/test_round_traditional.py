import re
import unittest
from pathlib import Path

import ai_translator
from ai_translator.numerals import plain_words
from ai_translator.pipeline import paragraph_doubts
from ai_translator.traditional import SIMPLER, _SIMPLE, _WRITTEN


class TraditionalTests(unittest.TestCase):
    """The checks read a book from Taiwan or Hong Kong as well as one from the mainland."""

    def test_table(self) -> None:
        self.assertEqual(len(_WRITTEN), len(_SIMPLE))
        self.assertEqual(len(_WRITTEN), len(set(_WRITTEN)))
        # What is simple already stays: a character that stands on both sides would change twice.
        self.assertEqual(set(), set(_WRITTEN) & set(_SIMPLE))

    def test_tables_of_the_checks_are_simplified(self) -> None:
        for name in ("swaps", "things", "events", "antonyms", "acts", "deeds", "fates", "turns", "sayings"):
            text = (Path(ai_translator.__file__).parent / f"{name}.py").read_text(encoding="utf-8")
            table = "".join(re.findall("[\u4e00-\u9fff]", text.split('"""', 2)[2]))
            self.assertEqual("", "".join(sorted({character for character in table if ord(character) in SIMPLER})), name)

    def test_words(self) -> None:
        self.assertEqual("他把头发弄干净了，乾坤袋内还有鸽子。", plain_words("他把頭髮弄乾淨了，乾坤袋內還有鴿子。"))
        self.assertEqual("著名的作家看着原著。", plain_words("著名的作家看著原著。"))

    def test_doubts(self) -> None:
        for source, translation in _PAIRS:
            with self.subTest(source=source):
                self.assertNotEqual([], paragraph_doubts(source, translation), translation)

    def test_note_quotes_the_book(self) -> None:
        self.assertIn("В оригинале выражение 滿頭霧水,", "".join(paragraph_doubts("他滿頭霧水。", "Голова его полна туманной воды.")))


_PAIRS = (
    ("他是兇手。", "Он не убийца."),
    ("老闆罵了他。", "Он обругал хозяина."),
    ("超過一百人。", "Меньше ста человек."),
    ("他把劍遞給了她。", "Она отдала ему меч."),
    ("老闆罵了他。", "Он обругал хозяина."),
    ("師父罵了徒弟。", "Ученик выругал учителя."),
    ("你欺負了她。", "Она тебя обидела."),
    ("先付錢，後交貨。", "Сначала товар, потом деньги."),
    ("將近五十人。", "Свыше пятидесяти человек."),
    ("超過一千人。", "Меньше тысячи человек."),
    ("他摘下眼鏡。", "Он снял перчатки."),
    ("她在廚房。", "Она была в спальне."),
    ("他是兇手。", "Он не убийца."),
    ("他不是兇手。", "Он убийца."),
    ("她打開電視。", "Она выключила телевизор."),
    ("他把信燒了。", "Он порвал письмо."),
    ("他點燃了蠟燭。", "Он задул свечу."),
    ("他被錄取了。", "Ему отказали."),
    ("公司破產了。", "Компания процветала."),
    ("他升職了。", "Его уволили."),
    ("我保證。", "Я сомневаюсь."),
    ("謝謝你。", "Извини."),
    ("王經理來了。", "Пришёл управляющий Ли."),
    ("劉醫生說沒事。", "Доктор Чэнь сказал, что всё в порядке."),
)


if __name__ == "__main__":
    unittest.main()
