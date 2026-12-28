import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from ai_translator.alone import OwnCheck
from ai_translator.cli import main as cli
from ai_translator.mcp_server import ServerError, Translator
from ai_translator.renaming import Renames


def book(extra: dict[int, list[str]] | None = None, numbers: tuple[int, ...] = (1, 2, 3)) -> str:
    """A novel in Russian; ``extra`` goes to the end of the chapter with this place."""
    lines = ["Снег", "Автор"]
    for place, number in enumerate(numbers):
        lines += [f"Глава {number}. Ночь {'первая вторая третья четвёртая пятая'.split()[place]}"]
        for hour in range(3):
            lines += [f"Сюй Фэн вышел из дома в {hour + place * 3 + 1} часу и долго смотрел на снег.", f"— Пойдём, — сказала Линь Юэ у ворот номер {hour + place * 3}.",
                      f"Сюй Фэн кивнул и поправил меч, уже {hour + place * 3} раз за день."]
        lines += (extra or {}).get(place, [])
    return "\n\n".join(lines) + "\n"


class AloneTests(unittest.TestCase):
    """A translation whose original nobody has still tells some of its slips."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "снег.ru.txt"

    def found(self, text: str) -> list[tuple[str, str]]:
        self.path.write_text(text, encoding="utf-8")
        return [(kind, reason) for _, kind, reason in OwnCheck(self.path).found]

    def test_a_clean_book(self) -> None:
        self.assertEqual([], self.found(book()))

    def test_names_of_an_english_translation(self) -> None:
        lines = ["Чен Лонг улыбнулся.", "Он не нашёл Чена Лонга.", "— Чен Лонг! — позвал Джон Ли.", "Чен Лонг ушёл.", "Кинг Конг спал.", "Джон Ли молчал.", "Джон Ли сел.", "Жанг Вей молчал."]
        self.assertEqual([("name_misspelled", "Имя «Чен Лонг» записано с английского, в русских книгах пишут «Чэнь Лун». Таких мест 3.")], self.found(book({1: lines})))
        self.assertEqual({"Чен Лонг": "Чэнь Лун"}, OwnCheck(self.path).renames)
        text = Renames({"Чен Лонг": "Чэнь Лун"}).apply("Чен Лонг не нашёл Чена Лонга, но говорил с Ченом Лонгом.")
        self.assertEqual("Чэнь Лун не нашёл Чэня Луна, но говорил с Чэнем Луном.", text)

    def test_slips(self) -> None:
        for lines, kind, reason in (
                (["Сюй Фен улыбнулся."], "name_misspelled", "В книге обычно «Сюй Фэн», а здесь «Сюй Фен»."),
                (["Он сказала, что придёт."], "grammar", "Слова не согласуются: «Он сказала»."),
                (["Она вошла и and села у окна."], "latin_left", "Слово латиницей: «and»."),
                (["Он достал 剑 и ушёл."], "left_untranslated", "В переводе остались иероглифы: 剑."),
                (["Он был был дома."], "unverified", "Слово написано дважды: «был был»."),
                (["«Он пришёл и сел у окна."], "unverified", "Кавычка открыта и не закрыта или наоборот."),
                (["Он долго смотрел на снег и думал о том, что скоро придётся уходить", "из этого города навсегда."], "unverified",
                 "Абзац разорван: фраза продолжается в следующем."),
                (["Он долго смотрел на снег и думал о том, что скоро придётся уходить"], "unverified", "Абзац обрывается посреди фразы."),
                (["Этот длинный абзац стоит в книге два раза."] * 2, "unverified", "Абзац повторяет соседний.")):
            with self.subTest(reason=reason):
                self.assertEqual([(kind, reason)], self.found(book({1: lines})))
        kinds = self.found(book({1: ["Сюй Фэн ушла домой."]}))
        self.assertEqual(["gender_changes"], [kind for kind, _ in kinds])

    def test_names_are_replaced_in_the_whole_book(self) -> None:
        self.found(book({1: ["Сюй Фен улыбнулся Линь Юэ.", "Она увидела Сюй Фена."]}))
        self.assertEqual({"Сюй Фен": "Сюй Фэн"}, OwnCheck(self.path).renames)
        target, said = self.path.with_name("новая.txt"), io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(said):
            self.assertEqual(0, cli(["check", str(self.path)]))
            self.assertEqual(0, cli(["unite", str(self.path), "-o", str(target), "--rename", "Сюй Фен=Сюй Фэн"]))
            self.assertEqual(1, cli(["unite", str(self.path), "-o", str(target), "--force", "--rename", "Чжан Вэй=Чжан Вэнь"]))
            self.assertEqual(2, cli(["unite", str(self.path), "-o", str(target), "--force", "--rename", "Чжан"]))
        self.assertIn('снег.new.epub" --rename "Сюй Фен=Сюй Фэн".', said.getvalue())
        self.assertIn("Заменены имена: «Сюй Фен» → «Сюй Фэн» (2).", said.getvalue())
        self.assertIn("В книге нет имени: «Чжан Вэй».", said.getvalue())
        text = target.read_text(encoding="utf-8")
        self.assertIn("Она увидела Сюй Фэна.", text)
        self.assertNotIn("Фен", text)
        target.unlink()
        Translator().unite_books([str(self.path)], str(target), rename={"Сюй Фен": "Сюй Фэн"})
        self.assertEqual(text, target.read_text(encoding="utf-8"))

    def test_a_speech_of_two_paragraphs(self) -> None:
        self.assertEqual([], self.found(book({1: ["«Первое: не выходить.", "Второе: не говорить ни с кем»."]})))

    def test_chapters(self) -> None:
        self.assertEqual([("chapters", "После главы 2 идёт глава 5: нет глав с 3 по 4."), ("chapters", "Две главы подряд под номером 5.")], self.found(book(numbers=(1, 2, 5, 5))))
        # The next volume counts from the first chapter again.
        self.assertEqual([], self.found(book(numbers=(1, 2, 1, 2))))

    def test_command_and_tool(self) -> None:
        self.found(book({0: ["Он сказала это тихо."]}))
        out, places = io.StringIO(), self.path.with_name("места.html")
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(0, cli(["check", str(self.path), "--json-events", "-o", str(places)]))
        rows = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(["grammar"], [row["status"] for row in rows if row["event"] == "check_item"])
        self.assertIn("оригинала нет, поэтому смысл не сверялся. Стоит проверить мест: 1 (согласование слов 1).", next(row["message"] for row in rows if row["event"] == "checked"))
        self.assertIn("Он сказала это тихо.", places.read_text(encoding="utf-8"))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as said:
            self.assertEqual(2, cli(["check", str(self.path), "--save-pairs", str(places.with_suffix(".csv"))]))
        self.assertIn("нужен оригинал: check ОРИГИНАЛ ПЕРЕВОД.", said.getvalue())
        self.assertEqual(1, Translator().check_translation(None, str(self.path))["items_total"])
        self.path.write_text("第一章 雪\n\n他推开了门。\n", encoding="utf-8")
        with self.assertRaisesRegex(ServerError, "нет русского текста"):
            Translator().check_translation(None, str(self.path))


if __name__ == "__main__":
    unittest.main()
