"""Round 422: what comes first, and denials that the original does not have."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
from unittest import TestCase

from ai_translator.opposites import opposite_doubt

WRONG = (
    ("先吃饭再洗澡。", "Сначала вымойся, потом поешь."),
    ("她先吃饭，然后洗澡。", "Сначала она приняла ванну, потом поела."),
    ("先付钱，后交货。", "Сначала товар, потом деньги."),
    ("先救人，再报仇。", "Сперва отомстим, потом спасём людей."),
    ("他认识她。", "Он не был с ней знаком."),
    ("他忘了带钥匙。", "Он не забыл взять ключи."),
    ("我知道。", "Я не знаю."),
    ("我喜欢你。", "Ты мне не нравишься."),
    ("门是锁着的。", "Дверь была не заперта."),
    ("我后悔了。", "Я не жалею."),
)
RIGHT = (
    ("先吃饭再洗澡。", "Сначала поешь, потом мойся."),
    ("先吃饭再洗澡。", "Мыться будешь после еды."),
    ("先付钱，后交货。", "Сначала деньги, потом товар."),
    ("先救人再说。", "Сначала спасём людей, а там посмотрим."),
    ("他认识她。", "Он с ней не первый день знаком."),
    ("我知道。", "Не говори, знаю."),
    ("我喜欢安静。", "Не люблю шум."),
    ("他忘了带钥匙。", "Он не взял ключи."),
    ("她哭了。", "Она не удержалась и заплакала."),
    ("他看见了我。", "Он не сразу меня увидел."),
    ("他知道自己错了。", "Он не мог не знать, что ошибся."),
    ("他赢了。", "Он не проиграл."),
    ("他输了。", "Он не выиграл."),
    ("你认识他？", "Ты его не знаешь?"),
    ("我以为他死了。", "Я думал, он не умер."),
)


class OrderTests(TestCase):
    def test_a_changed_order_or_an_added_denial_is_noticed(self):
        for source, translation in WRONG:
            with self.subTest(source):
                self.assertIsNotNone(opposite_doubt(source, translation))

    def test_good_translations_pass(self):
        for source, translation in RIGHT:
            with self.subTest(translation):
                self.assertIsNone(opposite_doubt(source, translation))

    def test_what_the_reader_is_told(self):
        self.assertEqual(opposite_doubt("先吃饭再洗澡。", "Сначала вымойся, потом поешь."),
                         "В оригинале 先吃饭再洗澡, а в переводе порядок другой: сначала «вымойся».")
        self.assertEqual(opposite_doubt("他认识她。", "Он не был с ней знаком."), "В оригинале 认识 без отрицания, а в переводе «не был с ней знаком».")
