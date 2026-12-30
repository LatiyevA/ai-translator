import unittest

from ai_translator.grammar import disagreement
from ai_translator.named import misnamed
from ai_translator.pipeline import paragraph_doubts


def told(source: str, translation: str) -> bool:
    return bool(paragraph_doubts(source, translation))


class NamedThingsTest(unittest.TestCase):
    def test_one_thing_for_another(self) -> None:
        for source, wrong, right in (
            ("他手里提着一盏马灯。", "В голове он держал фонарь.", "В руке он держал фонарь."),
            ("湖面一直没有结冰。", "Пустыня так и не замёрзла.", "Озеро так и не замёрзло."),
            ("他把灯笼挂在门前。", "Он повесил камень перед дверью.", "Он повесил фонарь перед дверью."),
            ("她扶着墙慢慢站起来。", "Держась за крышу, она медленно поднялась.", "Держась за стену, она медленно поднялась."),
            ("猎人发现了一串脚印。", "Кузнец заметил цепочку следов.", "Охотник заметил цепочку следов."),
            ("他每次出门都带着雨伞。", "Выходя, он всегда брал с собой шляпу.", "Выходя, он всегда брал с собой зонт."),
        ):
            with self.subTest(source):
                self.assertTrue(told(source, wrong))
                self.assertFalse(told(source, right))

    def test_free_words_are_no_swaps(self) -> None:
        for source, translation in (
            ("他碰了一鼻子灰，只好回去。", "Ему дали от ворот поворот, и пришлось вернуться ни с чем."),
            ("她把最后一口粥喂进孩子嘴里。", "Последнюю ложку каши она отдала ребёнку."),
            ("他把门锁上了。", "Он повернул ключ в замке."),
            ("几个徒弟立刻缩起脖子。", "Ученики тут же втянули головы в плечи."),
            ("他像狼一样扑过去。", "Он бросился вперёд, словно тигр."),
            ("他是我的儿子。", "Я его отец."),
        ):
            with self.subTest(source):
                self.assertIsNone(misnamed(source, translation))
                self.assertFalse(told(source, translation))


class LostDenialsTest(unittest.TestCase):
    def test_what_is_denied_and_stated(self) -> None:
        for source, wrong, right in (
            ("我不是贼！", "Я воровка!", "Я не воровка!"),
            ("闹钟没响。", "Будильник зазвонил.", "Будильник не зазвонил."),
            ("修好发动机至少要八个小时。", "На починку двигателя уйдёт меньше восьми часов.", "На починку двигателя уйдёт не меньше восьми часов."),
            ("他差点从椅子上摔下来。", "Он едва свалился со стула.", "Он едва не свалился со стула."),
            ("三个大汉都按不住他。", "Его и трое здоровяков удержат.", "Его и трое здоровяков не удержат."),
            ("老掌柜眼皮也没抬。", "Старый хозяин даже глаз поднял.", "Старый хозяин даже глаз не поднял."),
        ):
            with self.subTest(source):
                self.assertTrue(told(source, wrong))
                self.assertFalse(told(source, right))

    def test_what_is_told_another_way(self) -> None:
        for source, translation in (
            ("他不是我的朋友。", "Он мне враг."),
            ("他不想死。", "Он хотел жить."),
            ("他从不迟到。", "На него всегда можно положиться: он приходит минута в минуту."),
            ("镜子里的人冲他笑了笑，可他自己并没有笑。", "Человек в зеркале улыбнулся ему. А ведь сам он не улыбался."),
        ):
            with self.subTest(source):
                self.assertFalse(told(source, translation))


class SmallNumbersTest(unittest.TestCase):
    def test_small_numbers(self) -> None:
        for source, wrong, right in (
            ("这孩子三岁能背诗，五岁能写字。", "В четыре года мальчик читал наизусть стихи, в пять писал иероглифы.", "В три года мальчик читал наизусть стихи, в пять писал иероглифы."),
            ("三年零四个月。", "Четыре года и четыре месяца.", "Три года и четыре месяца."),
            ("他等了一个时辰。", "Он прождал три часа.", "Он прождал два часа."),
        ):
            with self.subTest(source):
                self.assertTrue(told(source, wrong))
                self.assertFalse(told(source, right))
        self.assertFalse(told("她怀孕三个月了。", "Она на четвёртом месяце."))


class PredicatesTest(unittest.TestCase):
    def test_wrong(self) -> None:
        for text in ("Она сломан, а выбросить жалко.", "Он должна уйти.", "Дверь была открыт.", "Письмо было написана.", "Он сама виновата.", "Они сам виноваты.", "Ночь была тёмный.",
                     "Он вошёл и увидела брата.", "Она села и открыл книгу.", "Я пришла и сел у окна.", "Мальчик подошёл к двери, постучала и стал ждать."):
            with self.subTest(text):
                self.assertIsNotNone(disagreement(text))

    def test_right(self) -> None:
        for text in ("Она любит красный цвет.", "На завтрак были соевое молоко и жареный хворост.", "Противник был сильнее.", "Она спит.", "Он ушёл, но пришла сестра.", "Он сам собой гордился.",
                     "Она одна за другой открывала коробки.", "Она был бы рада.".replace("был бы", "была бы"), "Он кивнул и сел.", "Это была тёмная ночь.", "Он был капитан."):
            with self.subTest(text):
                self.assertIsNone(disagreement(text))


if __name__ == "__main__":
    unittest.main()
