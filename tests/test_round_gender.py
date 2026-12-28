"""Round 194: proofreading finds the places where a character changes gender."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main as cli
from ai_translator.gender import GenderUse, noted_gender, pronoun_doubt
from ai_translator.provider import Usage

WOMAN = ["Ли Мэй тихо сказала: «Да».", "— Нет, — сказала Ли Мэй.", "Он ушёл, а Ли Мэй осталась.", "Ли Мэй не ответила."]


class GenderTests(TestCase):
    def doubts(self, *texts, names=("Ли Мэй", "Ли Мин")):
        use = GenderUse(names)
        for number, text in enumerate(texts):
            use.read(text, number)
        return [(doubt.place, doubt.name, doubt.verb, doubt.feminine) for doubt in use.doubts()]

    def test_the_rare_gender_is_named_at_its_place(self):
        self.assertEqual(self.doubts(*WOMAN, "«Нет», — ответил Ли Мэй.", "Ли Мэй опустил глаза."),
                         [(4, "Ли Мэй", "ответил", False), (5, "Ли Мэй", "опустил", False)])
        self.assertEqual(self.doubts(*(f"Ли Мин {verb}." for verb in ("ушёл, а потом вернулся", "произнёс речь", "помог", "рассмеялась", "молчал"))),
                         [(3, "Ли Мин", "рассмеялась", True)])

    def test_a_name_that_is_not_the_subject_says_nothing(self):
        self.assertEqual(self.doubts(*WOMAN, "За Ли Мэй пришёл отец.", "— Нет, — ответил он Ли Мэй.", "Отец Ли Мэй ушёл.",
                                     "— Нет, — сказал Ли Мэй отец.", "Ли Мэй, стол накрыт.", "Ли Мэй пол подметала.", "Ли Мэйлин сказал."), [])

    def test_a_verb_may_have_another_subject_beside_a_name_without_cases(self):
        self.assertEqual(self.doubts(*WOMAN, "Ли Мэй увидел стражник.", "Ли Мэй вёл под руку отец.", "Ли Мэй нравился дождь.", "Ли Мэй достался меч.",
                                     "Ли Мэй разбудил шум.", "Ли Мэй охватил ужас.", "Ли Мэй вдруг пришёл в голову ответ.", "Ли Мэй остановил Чжан Вэй.",
                                     "Ли Мэй был нужен плащ.", "Ли Мэй никто не звал.", "— Туда, — заметил Ли Мэй."), [])
        slips = ("Ли Мэй ушел.", "Ли Мэй взял меч.", "Ли Мэй обернулся.", "Ли Мэй бросился прочь.", "Ли Мэй уже не мог ждать.", "Ли Мэй лёг.")
        self.assertEqual([place for place, *_ in self.doubts(*WOMAN, *WOMAN, *slips)], list(range(8, 14)))

    def test_words_that_look_like_a_verb_are_passed_over(self):
        self.assertEqual(self.doubts("Ли Мин сначала подумал.", "Ли Мин едва не упал.", "Ли Мин сам пришёл.", "Ли Мин потом ушёл.",
                                     "Ли Мин сначала ничего не сказала."), [(4, "Ли Мин", "сказала", True)])

    def test_few_mentions_or_an_even_split_settle_nothing(self):
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй сказал."), [])
        self.assertEqual(self.doubts("Ли Мэй ушла.", "Ли Мэй пришла.", "Ли Мэй ушёл.", "Ли Мэй пришёл."), [])
        self.assertEqual(self.doubts(*WOMAN, "Ли Мэй ушёл.", names=("гора", "ли Мэй")), [])

    def test_the_note_of_the_glossary_settles_it(self):
        for note, woman in (("Девушка, говорит язвительно", True), ("старик, ворчит", False), ("Пол: женский. Лекарь", True), ("пол — м", False),
                            ("юноша, влюблён в девушку", False), ("девушка, дочь старика", None), ("младший ученик", None), ("полный", None)):
            with self.subTest(note=note):
                self.assertEqual(noted_gender(note), woman)
        use = GenderUse(["Ли Мэй", "Ли Мин"], {"Ли Мэй": True, "Ли Мин": False})
        for place, text in enumerate(["Ли Мэй ушёл.", "Ли Мэй вошёл.", "Ли Мин ушёл."]):
            use.read(text, place)
        first, second = use.doubts()
        self.assertEqual((first.place, second.place), (0, 1))
        self.assertIn("в мужском роде («ушёл»), а пояснение в глоссарии требует женского.", str(first))

    def test_the_row_leads_to_the_paragraph(self):
        lines = {f"李梅走了{'一二三四五六七'[index]}步。": text for index, text in enumerate([*WOMAN, "Ли Мэй ушёл."])}
        row, = self.rows(lines, {"李梅": "Ли Мэй"})
        self.assertEqual((row["block"], row["attention"], row["remark"]), (5, True, "Ли Мэй — женщина."))
        self.assertIn("«Ли Мэй» здесь сказано в мужском роде («ушёл»), а в книге обычно в женском: 4 из 5.", row["reason"])
        self.assertEqual(row["translation_excerpt"], "Ли Мэй ушёл.")
        self.assertTrue(row["message"].endswith("Проверьте, о ком речь. · Ли Мэй ушёл. · " + list(lines)[4]))
        rows = self.rows(lines, {"李梅": {"ru": "Ли Мэй", "note": "юноша"}})
        self.assertEqual([(row["block"], row["remark"]) for row in rows], [(block, "Ли Мэй — мужчина.") for block in (1, 2, 3, 4)])

    def test_a_character_with_many_slips_is_better_described_to_the_model(self):
        lines = {f"李梅走了{'一二三四五六七八'[index]}步。": text for index, text in enumerate([*WOMAN, "Ли Мэй ушёл.", "Ли Мэй вздохнул.", "Ли Мэй молчал."])}
        self.assertEqual(len(self.rows(lines, {"李梅": "Ли Мэй"})), 3)
        self.assertIn("в нескольких местах: Ли Мэй — женщина. Напишите пол в поле note глоссария", self.output)
        self.rows(lines, {"李梅": {"ru": "Ли Мэй", "note": "девушка"}})
        self.assertNotIn("gender_advice", self.output)

    def rows(self, lines, glossary):
        class Backend:
            usage = Usage()

            def check(self):
                pass

            def complete(self, model, instructions, data, schema):
                return {"translations": [{"id": block["id"], "text": lines[block["text"]]} for block in json.loads(data)["blocks"]]}

        with TemporaryDirectory() as directory:
            book, terms = Path(directory, "book.txt"), Path(directory, "terms.json")
            book.write_text("\n".join(lines), encoding="utf-8")
            terms.write_text(json.dumps(glossary), encoding="utf-8")
            output = io.StringIO()
            with patch.object(pipeline, "provider_backend", lambda *_: Backend()), \
                    redirect_stdout(output), redirect_stderr(io.StringIO()):
                self.assertEqual(cli(["translate", "--no-auto-glossary", "--proofreading", "--json-events",
                                      "--glossary", str(terms), str(book)]) or 0, 0, output.getvalue()[-900:])
        self.output = output.getvalue()
        return [event for event in map(json.loads, output.getvalue().splitlines()) if event.get("status") == "gender_changes"]


class PronounTests(TestCase):
    def test_the_one_who_acts_is_of_another_sex(self):
        for line in """
她笑了。|Он улыбнулся.
他走进房间，关上了门。|Она вошла в комнату и закрыла дверь.
她拿起桌上的信，看了很久。|Он взял со стола письмо и долго его читал.
他低下头，没有回答。|Она опустила голову и промолчала.
她一夜没睡。|Он не спал всю ночь.
他是个医生。|Она врач.
她很累，但还是笑着说没事。|Он устал, но всё же с улыбкой сказал, что всё в порядке.
“没事。”她说。|— Ничего, — сказал он.
“没事。”他低声道。|— Ничего, — тихо сказала она.
“我饿了。”他说。|— Я голодна, — сказала она.
""".strip().splitlines():
            with self.subTest(line):
                self.assertIsNotNone(pronoun_doubt(*line.split("|")))

    def test_a_pronoun_of_a_thing_or_a_name_is_left_alone(self):
        for line in """
她把茶杯放在桌上，茶杯碎了。|Чашка треснула, едва она поставила её на стол.
她推了推门，门锁着。|Она толкнула дверь: заперто.
她看着那座城，城已经空了。|Она смотрела на город: он опустел.
她伸手去拿灯笼，灯笼却灭了。|Рука потянулась к фонарю, но он погас.
他伸出手，手在发抖。|Он протянул руку: она дрожала.
他的手很冷。|Рука у него была холодная.
他一转身，门就关上了。|Стоило обернуться, как дверь захлопнулась; она была тяжёлая.
她笑道：“这酒真香。”|— Какое душистое вино, — улыбнулась Ли Мэй, — и какой он, этот вкус!
她不说话。|Ли Мэй молчит, как он и ожидал.
她想，这个冬天真长。|Какая долгая зима, подумалось ей.
他想，这个冬天真长。|Какая долгая зима, подумалось ему. Она всё не кончалась.
他拿起剑。剑很沉。|Меч оказался тяжёлым.
他拿起刀，刀很快。|Взял саблю. Она была острой.
他看了看那本书，已经旧了。|Он взглянул на книгу: она уже истрепалась.
他打开信。|Письмо он вскрыл сразу.
他喝了口汤，太咸。|Отхлебнул супа: пересолен.
他等了一夜，那封信始终没来。|Всю ночь прождал письма.
她打开窗，风吹了进来。|За окном гулял ветер, и он ворвался в комнату.
她在这座城市住了十年。|Десять лет прожито в этом городе, и он стал родным.
他爱这座山。|Гора эта ему дорога, и она отвечает тем же.
“她走了？”|— Ушла?
“他来不来？”|— Придёт он или нет?
她终于明白了。|Наконец всё стало ясно.
他低声说：“疼。”|— Больно, — прозвучало тихо.
她是个好孩子。|Она хороший ребёнок.
她是我见过最聪明的学生。|Умнее ученика я не встречал.
她像一只猫。|Настоящая кошка, а не девушка.
他像一只狐狸。|Лиса, да и только! Хитра она.
他吹灭了蜡烛。|Свеча погасла: он задул её.
她的声音很轻。|Голос был тихим, он едва долетал.
她声音很轻。|Голос её едва долетал, он был тих.
她声音很低，几乎听不见。|Голос был почти не слышен, такой он был тихий.
他眼睛红了。|Глаза покраснели.
他脸色苍白。|Кровь отхлынула от лица, она стучала в висках.
她心跳得很快。|Пульс частил, он отдавался в ушах.
""".strip().splitlines():
            with self.subTest(line):
                self.assertIsNone(pronoun_doubt(*line.split("|")))
