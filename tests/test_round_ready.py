"""Round 480: a translation that is already there begins the book, and the model is asked only for the rest."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from ai_translator import pipeline
from ai_translator.cli import main
from ai_translator.formats import read_book
from ai_translator.pairs import write_pairs
from ai_translator.provider import Usage

LINES = [
    ("第一章 初雪", "Глава 1. Первый снег"),
    ("那天夜里下了很大的雪，林雪独自站在桥上等人。", "В ту ночь шёл сильный снег, и Линь Сюэ одна стояла на мосту и кого-то ждала."),
    ("她问老人：“您看见我的弟弟了吗？”", "Она спросила старика: «Вы не видели моего брата?»"),
    ("老人对林雪摇了摇头，慢慢地走进了雾里。", "Старик покачал Линь Сюэ головой и медленно ушёл в туман."),
    ("第二章 旧信", "Глава 2. Старое письмо"),
    ("第二天早上，林雪在门口发现了一封旧信。", "На следующее утро Линь Сюэ нашла у порога старое письмо."),
    ("信里夹着三张旧照片，还写着：不要来。", "В письмо были вложены три старые фотографии и слова: «Не приходи сюда»."),
    ("第三章 归人", "Глава 3. Вернувшийся"),
    ("林雪把信收好，走向那座旧桥。", "Линь Сюэ спрятала письмо и пошла к старому мосту."),
    ("弟弟站在桥上，对她笑了笑。", "Брат стоял на мосту и улыбнулся ей."),
]
MODEL = dict(LINES)


class Backend:
    def __init__(self):
        self.usage, self.asked, self.payloads = Usage(), [], []

    def check(self):
        return True

    def complete(self, model, instructions, data, schema):
        payload = json.loads(data)
        self.payloads.append(payload)
        self.asked.append("".join(block["text"] for block in payload["blocks"]))
        # Only the model writes «ё» of its own: its paragraphs are told from the ready ones.
        return {"translations": [{"id": block["id"], "text": "Модель. " + MODEL[block["text"]] + (" Редактура." if "draft" in payload else "")} for block in payload["blocks"]]}


class ReadyTests(TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.directory = Path(self.folder.name)
        self.book, self.ready = self.directory / "book.txt", self.directory / "чужой.txt"
        self.book.write_text("\n".join(source for source, _ in LINES) + "\n", encoding="utf-8")
        self.write(LINES[:7])
        self.backend = Backend()

    def write(self, lines):
        self.ready.write_text("\n".join(text for _, text in lines) + "\n", encoding="utf-8")

    def run_cli(self, *arguments, command="translate"):
        self.backend.asked, self.backend.payloads, output = [], [], io.StringIO()
        with patch.object(pipeline, "provider_backend", lambda *_: self.backend), redirect_stdout(output), redirect_stderr(output):
            status = main([command, *map(str, arguments), "--no-auto-glossary", str(self.book)])
        return status, output.getvalue()

    def read(self):
        return (self.directory / "book.ru.txt").read_text(encoding="utf-8").split("\n")

    def test_the_model_is_asked_only_for_the_rest(self):
        status, text = self.run_cli("--ready", self.ready)
        self.assertEqual(status, 0, text)
        self.assertIn("Готовых абзацев взято: 7 из 10. Модель переведёт остальные. Имён взято из готовой части: 1.", text)
        self.assertEqual(self.backend.asked, ["第三章 归人林雪把信收好，走向那座旧桥。弟弟站在桥上，对她笑了笑。"])
        self.assertTrue(self.backend.payloads[0]["preceding"].endswith("«Не приходи сюда»."))
        self.assertEqual(self.backend.payloads[0]["glossary"], {"林雪": "Линь Сюэ"})
        self.assertEqual([line for line in self.read() if line], [russian for _, russian in LINES[:7]] + ["Модель. " + russian for _, russian in LINES[7:]])

    def test_the_model_knows_who_is_a_woman(self):
        more = [(f"林雪{verb}了。", f"Линь Сюэ {said}.") for verb, said in (("笑", "улыбнулась"), ("停", "остановилась"), ("哭", "заплакала"), ("走", "ушла"), ("答", "ответила"), ("坐", "села"))]
        self.book.write_text("\n".join(source for source, _ in [*LINES[:3], *more, *LINES[3:]]) + "\n", encoding="utf-8")
        self.write([*LINES[:3], *more, *LINES[3:7]])
        status, text = self.run_cli("--ready", self.ready)
        self.assertEqual(status, 0, text)
        self.assertEqual(self.backend.payloads[0]["term_notes"], {"林雪": "женщина"})

    def test_the_plan_counts_only_what_is_asked(self):
        status, text = self.run_cli("--ready", self.ready, command="inspect")
        self.assertEqual(status, 0, text)
        self.assertIn("Если начинать с нуля, запросов понадобится 1 (перевод: 1)", text)
        self.assertEqual(self.run_cli("--ready", self.ready)[0], 0)
        self.assertIn("Всё уже переведено: новых запросов не будет", self.run_cli("--ready", self.ready, command="inspect")[1])
        self.write(LINES)
        self.assertIn("Если начинать с нуля, запросов понадобится 0", self.run_cli("--ready", self.ready, command="inspect")[1])
        status, text = self.run_cli("--ready", self.ready, "--force")
        self.assertEqual((status, self.backend.asked), (0, []), text)
        self.assertIn("Переводить нечего.", text)

    def test_editing_leaves_the_ready_paragraphs_unless_asked(self):
        self.assertEqual(self.run_cli("--ready", self.ready, "--edit")[0], 0)
        lines = [line for line in self.read() if line]
        self.assertEqual(lines[:7], [russian for _, russian in LINES[:7]])
        self.assertTrue(all(line.endswith(" Редактура.") for line in lines[7:]))
        status, text = self.run_cli("--ready", self.ready, "--edit", "--edit-ready", "--force")
        self.assertEqual(status, 0, text)
        self.assertTrue(all(line.endswith(" Редактура.") for line in self.read() if line))
        self.assertEqual(self.run_cli("--ready", self.ready, "--edit-ready", "--force")[0], 2)
        self.assertEqual(self.run_cli("--edit", "--edit-ready", "--force")[0], 2)

    def test_a_whole_ready_batch_is_not_sent_to_the_editor(self):
        self.write(LINES)
        self.assertEqual(self.run_cli("--ready", self.ready, "--edit", "--review-edits")[0], 0)
        self.assertEqual(self.backend.asked, [])

    def test_a_gap_in_the_middle_is_filled(self):
        write_pairs(self.directory / "таблица.xlsx", [("", *LINES[number]) for number in (0, 1, 3, 4, 5, 6, 7, 9)], ".xlsx")
        status, text = self.run_cli("--ready", self.directory / "таблица.xlsx", "--proofreading")
        self.assertEqual(status, 0, text)
        self.assertEqual(self.backend.asked, [LINES[2][0], LINES[8][0]])
        self.assertEqual(self.backend.payloads[0]["following"][:12], LINES[3][0][:12])

    def test_what_is_wrong_in_the_ready_part_is_told_and_can_be_fixed(self):
        self.write([*LINES[:6], ("", "В письмо были вложены пять старых фотографий и слова: «Не приходи сюда».")])
        status, text = self.run_cli("--ready", self.ready, "--proofreading", "--edit")
        self.assertEqual(status, 0, text)
        self.assertIn("1/7/1 · Глава 2. Старое письмо · перевод\n    В оригинале «三张», а в переводе «пять фотографий».", text)
        self.assertEqual(self.run_cli("--ready", self.ready, "--edit", "--fix", "пять старых фотографий", "--fix-text", "Три снимка.", "--force")[0], 0)
        self.assertIn("Три снимка.", self.read())

    def test_only_the_doubtful_places_are_translated_again(self):
        self.write([*LINES[:6], ("", "В письмо были вложены пять старых фотографий и слова: «Не приходи сюда»."), *LINES[7:]])
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(main(["check", str(self.book), str(self.ready)]), 0)
        self.assertIn(f'Мест, где изменился смысл или число: 1. Модель переведёт заново только их, а остальное оставит как есть: translate "{self.book}" --ready "{self.ready}" '
                      "--mend-of meaning_changed,number_changed,speech_lost,unverified.", output.getvalue())
        status, text = self.run_cli("--ready", self.ready, "--mend-of", "meaning_changed,number_changed,speech_lost,unverified")
        self.assertEqual(status, 0, text)
        self.assertEqual(self.backend.asked, [LINES[6][0]])
        self.assertEqual(self.backend.payloads[0]["draft"][:32], "В письмо были вложены пять стары")
        lines = [line for line in self.read() if line]
        self.assertEqual(lines[:6] + lines[7:], [russian for number, (_, russian) in enumerate(LINES) if number != 6])
        self.assertEqual(lines[6], "Модель. " + LINES[6][1] + " Редактура.")
        # The new text is remembered, and nothing is asked again.
        self.assertEqual(self.run_cli("--ready", self.ready, "--force")[0], 0)
        self.assertEqual((self.backend.asked, [line for line in self.read() if line]), ([], lines))

    def test_the_marks_of_an_epub_are_kept(self):
        source = self.directory / "zh.epub"
        read_book(self.book, with_chapters=True).writer(source, self.book)(source)
        self.book = source
        status, text = self.run_cli("--ready", self.ready, "-o", self.directory / "book.ru.txt.epub")
        self.assertEqual(status, 0, text)
        self.assertNotIn(LINES[1][0], "".join(self.backend.asked))
        self.assertIn(LINES[8][0], "".join(self.backend.asked))

    def test_two_paragraphs_in_one_are_parted(self):
        joined = [*LINES[:2], ("", f"{LINES[2][1]} {LINES[3][1]}"), *LINES[4:7]]
        self.write(joined)
        status, text = self.run_cli("--ready", self.ready)
        self.assertEqual(status, 0, text)
        self.assertEqual([line for line in self.read() if line][2:4], [LINES[2][1], LINES[3][1]])

    def test_a_bilingual_book_and_an_unfinished_one(self):
        both = "\n".join(f"{russian}\n{source}" for source, russian in LINES[:7])
        for text in (both, both + "\n" + "\n".join(source for source, _ in LINES[7:]), "\n".join([*(russian for _, russian in LINES[:7]), *(source for source, _ in LINES[7:])])):
            self.ready.write_text(text + "\n", encoding="utf-8")
            status, printed = self.run_cli("--ready", self.ready, "--force")
            self.assertEqual(status, 0, printed)
            self.assertIn("взято: 7 из 10", printed)
            self.assertEqual([line for line in self.read() if line][:7], [russian for _, russian in LINES[:7]])

    def test_another_book_is_refused(self):
        self.ready.write_text("\n".join(f"Совсем другая книга, строка {number}, где говорится о море, рыбах и старом маяке на берегу залива. " * 6 for number in range(40)), encoding="utf-8")
        status, text = self.run_cli("--ready", self.ready)
        self.assertEqual(status, 1, text)
        self.assertIn("не похож на перевод этой книги", text)
        self.assertEqual(self.run_cli("--ready", self.ready, "--for", "sample", command="inspect")[0], 2)
        self.ready.write_text("第一章\n", encoding="utf-8")
        self.assertIn("нет русского текста", self.run_cli("--ready", self.ready)[1])

    def test_chapters_at_once_and_a_part_of_the_book(self):
        status, text = self.run_cli("--ready", self.ready, "--parallel", 2)
        self.assertEqual((status, len(self.backend.asked)), (0, 1), text)
        status, text = self.run_cli("--ready", self.ready, "--until-chapter", 2)
        self.assertEqual((status, self.backend.asked), (0, []), text)
        self.assertIn("взято: 7 из 7", text)
        self.assertEqual(self.run_cli("--ready", self.ready, "--partial", "--force")[0], 0)
