"""Round 433: a translation made by anyone is checked against its original without a model."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import lxml.html

from ai_translator import ebook
from ai_translator.checking import Paragraph, matched, opened_chapter, other_translation, pair_up, read_paragraphs
from ai_translator.cli import main as cli
from ai_translator.comparison import Earlier
from ai_translator.learning import learned_glossary
from ai_translator.mcp_server import ServerError, Translator
from ai_translator.pipeline import load_glossary
from ai_translator.pairs import read_pairs, write_pairs

ORIGINAL = ["《雪夜》", "第一章 雪", "他推开了门，外面下着大雪，院子里一个人也没有。", "“谁？”他问道。", "他三十多岁，身材很高。", "第二章 夜", "她左手拿着一盏灯，慢慢走下楼来。", "屋里很冷。", "两个人谁也没有说话，只听见风在窗外呼呼地吹。"]
RIGHT = ["«Снежная ночь»", "Глава 1. Снег", "Он распахнул дверь: снаружи валил густой снег, и во дворе не было ни души.", "— Кто там? — спросил он.", "Ему было за тридцать, и роста он был высокого.",
         "Глава вторая. Ночь", "Она держала лампу в левой руке и медленно спускалась по лестнице.", "В доме было холодно.", "Оба молчали, и только слышно было, как ветер воет за окном."]


class _Checked(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.original, self.translation = self.folder / "книга.txt", self.folder / "перевод.txt"

    def check(self, translation, *arguments, code=0, original=ORIGINAL):
        self.original.write_text("\n".join(original), encoding="utf-8")
        self.translation.write_text("\n".join(translation), encoding="utf-8")
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["check", str(self.original), str(self.translation), *map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()


class CheckTests(_Checked):
    def events(self, translation):
        events = [json.loads(line) for line in self.check(translation, "--json-events").splitlines()]
        return [event for event in events if event["event"] == "check_item"], next(event for event in events if event["event"] == "checked")

    def test_a_good_translation_has_nothing_to_show(self):
        items, summary = self.events(RIGHT)
        self.assertEqual((items, summary["doubts"], summary["matched"]), ([], 0, 1.0))

    def test_mistakes_and_lost_paragraphs_are_named_with_their_places(self):
        wrong = [line.replace("в левой руке", "в правой руке").replace("за тридцать", "за сорок") for line in RIGHT]
        wrong.remove(RIGHT[2])
        items, summary = self.events(wrong)
        self.assertEqual([(item["chapter"], item["status"]) for item in items], [
            ("Глава 1. Снег", "not_translated"), ("Глава 1. Снег", "number_changed"), ("Глава вторая. Ночь", "meaning_changed")])
        self.assertEqual(items[2]["original"], ORIGINAL[6])
        self.assertEqual(summary["kinds"], {"not_translated": 1, "number_changed": 1, "meaning_changed": 1})

    def test_what_the_original_lacks_and_what_stayed_in_chinese(self):
        strange = [*RIGHT[:4], "Перевод выполнен для сайта «Лучшие новеллы», подписывайтесь на наш канал и поддержите переводчика.", RIGHT[4], RIGHT[5],
                   RIGHT[6].replace("лампу", "лампу 灯"), *RIGHT[7:]]
        items, summary = self.events(strange)
        self.assertEqual([(item["status"], item["paragraph"]) for item in items], [("not_in_original", 5), ("left_untranslated", 8)])
        self.assertIn("абзацы без оригинала 1", summary["message"])

    def test_two_paragraphs_for_one_stay_together(self):
        divided = [*RIGHT[:2], "Он распахнул дверь.", "Снаружи валил густой снег, и во дворе не было ни души.", *RIGHT[3:]]
        self.assertEqual(self.events(divided)[0], [])
        pairs = pair_up([Paragraph(line) for line in ORIGINAL[2:5]], [Paragraph(line) for line in divided[2:6]])
        self.assertEqual([pair.source for pair in pairs], ORIGINAL[2:5])
        self.assertEqual(matched(pairs), 1.0)

    def test_the_list_goes_to_a_file(self):
        target = self.folder / "места.txt"
        printed = self.check([line.replace("левой", "правой") for line in RIGHT], "-o", target)
        self.assertIn("Стоит проверить мест: 1 (смысл изменился 1).", printed)
        self.assertNotIn("правой руке", printed)
        self.assertIn("Глава вторая. Ночь · абзац 7\n    В оригинале 左手 (слева, левая рука), а в переводе «правой руке».", target.read_text(encoding="utf-8"))
        self.assertIn("уже существует", self.check(RIGHT, "-o", target, code=1))
        for suffix in (".xlsx", ".csv"):
            table = self.folder / f"места{suffix}"
            self.check([line.replace("левой", "правой") for line in RIGHT], "-o", table)
            [(chapter, original, translation)] = read_pairs(table)
            self.assertEqual((chapter, original[:5], "правой" in translation), ("Глава вторая. Ночь", "她左手拿着", True))
        self.assertIn("Список мест сохраняется в файл .txt, .html, .xlsx, .csv.", self.check(RIGHT, "-o", self.folder / "места.pdf", code=2))

    def test_the_list_is_a_page_to_tick_off(self):
        target = self.folder / "места.html"
        self.check([line.replace("левой", "правой") + (" <…>&" if "левой" in line else "") for line in RIGHT], "-o", target)
        page = lxml.html.fromstring(target.read_bytes())
        [place] = page.findall(".//article")
        where, reason, translation, original = [item.text_content().strip() for item in place.findall("p")]
        self.assertEqual((where, reason), ("Глава вторая. Ночь · абзац 7", "В оригинале 左手 (слева, левая рука), а в переводе «правой руке»."))
        self.assertIn(" <…>&", translation)
        self.assertTrue(original.startswith("她左手拿着"))
        self.assertEqual([box.get("data-kind") for box in page.findall(".//form//input")], [place.get("data-of"), None])
        # A list made again keeps the ticks.
        before = place.get("id")
        self.check([line.replace("левой", "правой") + (" <…>&" if "левой" in line else "") for line in RIGHT], "-o", target, "--force")
        self.assertEqual(lxml.html.fromstring(target.read_bytes()).find(".//article").get("id"), before)

    def test_what_does_not_fit_is_said(self):
        self.assertIn("нет китайского текста", self.check(RIGHT, code=1, original=RIGHT))
        self.assertIn("нет русского текста", self.check(ORIGINAL, code=1))
        self.assertIn("похоже, это другая книга", self.check(["Глава 1. Снег", "Конец."]))

    def test_books_of_any_format(self):
        moment = datetime(2026, 1, 2, tzinfo=timezone.utc)
        for lines, stem in ((ORIGINAL, "zh"), (RIGHT, "ru")):
            book = ebook.Novel(lines[0], "", [ebook.Section(lines[1], 1, lines[2:5]), ebook.Section(lines[5], 1, lines[6:])], moment)
            for suffix in (".epub", ".fb2", ".fb2.zip", ".docx", ".html"):
                path = self.folder / (stem + suffix)
                ebook.writer(path, lambda name, book=book: book)(path)
                found = read_paragraphs(path)
                # A page and a document of Word begin with the title of the book.
                found = found[1:] if found[0].text == lines[0] else found
                self.assertEqual([item.text.replace("\u00a0", " ") for item in found], lines[1:])
                self.assertEqual([item.opens for item in found if item.opens is not None], [1, 2])

    def test_the_chapters_with_the_most_places_are_named(self):
        original, translation = [], []
        for number in range(1, 9):
            original += [f"第{number}章 雪", *["他左手拿着灯。"] * 6]
            translation += [f"Глава {number}. Снег", *[f"В {'правой' if number == 5 or number == 2 and step == 0 else 'левой'} руке он держал лампу." for step in range(6)]]
        self.assertNotIn("Больше всего мест", self.check(translation, original=original))
        for number in (3, 7):
            translation[7 * number - 1] = "В правой руке он держал лампу."
        self.assertIn("Больше всего мест: Глава 5. Снег (6).", self.check(translation, original=original))

    def test_a_translation_that_stopped_halfway(self):
        original = [line for number in range(1, 7) for line in (f"第{number}章 雪", *ORIGINAL[2:5], *ORIGINAL[6:])]
        translation = [line for number in range(1, 4) for line in (f"Глава {number}. Снег", *RIGHT[2:5], *RIGHT[6:])]
        names = self.folder / "имена.json"
        printed = self.check([*translation, "Продолжение следует, подписывайтесь на канал."], "--save-glossary", names, original=original)
        self.assertIn("Отсюда подряд 21 абзац без перевода.", printed)
        self.assertEqual(printed.count("без перевода"), 2)
        self.assertIn(f'Перевод кончается перед главой «第4章 雪», это 4 из 6. Готовые главы возьмёт, а остальное переведёт translate "{self.original}" --ready "{self.translation}" --glossary "{names}".', printed)
        books = [str(path.resolve()) for path in (self.original, self.translation)]
        self.assertEqual(Translator().check_translation(*books)["from_chapter"], 4)
        # A chapter lost in the middle is named, and the book goes on.
        printed = self.check([*translation[:7], *translation[14:]], original=original[:21])
        self.assertIn("абзацы без перевода 7", printed)
        self.assertNotIn("Перевод кончается", printed)
        self.assertNotIn("Перевод кончается", self.check(translation, original=original[:21]))

    def test_only_new_places_after_a_list(self):
        lines = [line.replace("левой", "правой") for line in RIGHT]
        for suffix in (".txt", ".xlsx", ".csv"):
            seen = self.folder / f"места{suffix}"
            self.check(lines, "-o", seen)
            text = self.check(lines, "--seen", seen)
            self.assertIn("Новых мест, которые стоит проверить: 0. Из прежнего списка осталось 1, ушло 0.", text)
            # A paragraph more moves the places, and the old one is still known.
            text = self.check([lines[0], "Эту строку вставил сайт с пиратскими книгами.", *lines[1:]], "--seen", seen)
            self.assertIn("Новых мест, которые стоит проверить: 1", text)
            self.assertIn("пиратскими книгами", text)
            self.assertNotIn("правой", text)
            self.assertIn("Из прежнего списка осталось 0, ушло 1.", self.check(RIGHT, "--seen", seen, "--force", "-o", seen))
            self.assertIn("В файле" if suffix == ".txt" else "нет мест", self.check(RIGHT, "--seen", seen, code=1))
        self.assertIn("не найден", self.check(RIGHT, "--seen", self.folder / "нет.txt", code=2))
        self.check(lines, "-o", self.folder / "места.html")
        self.assertIn("читается из файла .txt, .xlsx или .csv", self.check(lines, "--seen", self.folder / "места.html", code=1))

    def test_an_agent_asks_for_the_same(self):
        self.check([line.replace("левой", "правой") for line in RIGHT])
        original, translation = str(self.original.resolve()), str(self.translation.resolve())
        result = Translator().check_translation(original, translation)
        self.assertEqual((result["items_total"], result["items"][0]["chapter"], result["matched"]), (1, "Глава вторая. Ночь", 1.0))
        self.assertIn("Стоит проверить мест: 1", result["summary"])
        self.assertEqual(Translator().check_translation(original, translation, since=1)["items"], [])
        names, table = self.folder.resolve() / "имена.json", self.folder.resolve() / "пары.csv"
        result = Translator().check_translation(original, translation, save_glossary=str(names), save_pairs=str(table))
        self.assertEqual((result["glossary"], result["pairs"], result["names"]), (str(names), str(table), {}))
        with self.assertRaisesRegex(ServerError, "уже существует.*overwrite=true"):
            Translator().check_translation(original, translation, save_glossary=str(names))
        places = self.folder.resolve() / "места.txt"
        Translator().check_translation(original, translation, save_places=str(places))
        result = Translator().check_translation(original, translation, seen=str(places))
        self.assertEqual((result["items_total"], result["known"], result["gone"]), (0, 1, 0))
        with self.assertRaisesRegex(ServerError, "Первым укажите оригинал"):
            Translator().check_translation(translation, original)


# Every scene has one or two of the people, so that no other characters stand beside a name everywhere.
PEOPLE = (("徐峰", "Сюй Фэн", "Сюй Фэна"), ("李青云", "Ли Цинъюнь", "Ли Цинъюня"), ("林雪", "Линь Сюэ", "Линь Сюэ"), ("赵敏", "Чжао Минь", "Чжао Минь"))
SCENES = (("{0}笑了笑，没有说话。", "{0} улыбается и молчит."), ("他看见{0}站在门口。", "Он увидел {1} у дверей."), ("“{0}，你来了！”老人很高兴。", "— {0}, ты пришёл! — обрадовался старик."),
          ("大家都在等{0}。", "Все ждали {1}."), ("只有{0}知道这件事。", "Об этом знал один человек, и это {0}."), ("雪下了一夜，路上没有人。", "Снег шёл всю ночь, и на дороге никого не было."))


class LearnedGlossaryTests(_Checked):
    def book(self, traditional=False):
        source, translation = [], []
        for number in range(4):
            source.append(f"第{number + 1}章 雪")
            translation.append(f"Глава {number + 1}. Снег")
            for place in range(24):
                person, (original, text) = PEOPLE[(place + place // 6 + number) % 4], SCENES[place % 6]
                source.append(original.format(person[0]))
                translation.append(text.format(*person[1:]))
        if traditional:
            source = [line.replace("赵", "趙").replace("云", "雲") for line in source]
        return source, translation

    def test_names_of_a_ready_translation_become_a_glossary(self):
        for traditional, wanted in ((False, {term: name for term, name, _ in PEOPLE}),
                                    (True, {"徐峰": "Сюй Фэн", "李青雲": "Ли Цинъюнь", "林雪": "Линь Сюэ", "趙敏": "Чжао Минь"})):
            source, translation = self.book(traditional)
            target = self.folder / f"имена{traditional}.json"
            printed = self.check(translation, "--save-glossary", target, original=source)
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), wanted)
            self.assertIn("Найдено имён и названий: 4 (", printed)

    def test_what_stands_in_brackets_is_learned_too(self):
        source, translation = self.book()
        for place, (original, text) in enumerate((("他在读《九阳真经》。", "Он читал «Канон Девяти Солнц»."), ("【叮！获得经验值】", "[Дзинь! Получен опыт]"), ("【新手村】", "[Деревня новичков]"), ("【获得经验10点】", "[Получено 10 очков опыта]"))):
            for step in range(4):
                source.insert(5 + 6 * step + place, original)
                translation.insert(5 + 6 * step + place, text)
        target = self.folder / "имена.json"
        self.check(translation, "--save-glossary", target, original=source)
        found = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual({term: found[term] for term in found if term not in {name for name, *_ in PEOPLE}},
                         {"九阳真经": "Канон Девяти Солнц", "新手村": "Деревня новичков"})

    def test_the_glossary_says_who_is_a_woman(self):
        source, translation = self.book()
        for _ in range(4):
            source += ["徐峰笑了。", "林雪点了点头。", "赵敏走了。"]
            translation += ["Сюй Фэн улыбнулся.", "Линь Сюэ кивнула.", "Чжао Минь ушёл."]
        translation[-1] = "Чжао Минь ушла."
        target = self.folder / "имена.json"
        self.check(translation, "--save-glossary", target, original=source)
        found = load_glossary(target)
        self.assertEqual([found[term] if isinstance(found[term], str) else found[term]["note"] for term in ("徐峰", "林雪", "赵敏", "李青云")],
                         ["мужчина", "женщина", "Чжао Минь", "Ли Цинъюнь"])
        self.assertIn("в мужском роде («ушёл»), а пояснение в глоссарии требует женского",
                      self.check(["Линь Сюэ ушёл."], "--glossary", target, original=["林雪走了。"]))

    def test_the_given_glossary_stays_and_checks_the_names(self):
        source, translation = self.book()
        given, target = self.folder / "свой.json", self.folder / "имена.json"
        given.write_text(json.dumps({"徐峰": {"ru": "Сюй Фын", "note": "Мужчина."}}, ensure_ascii=False), encoding="utf-8")
        printed = self.check(translation, "--glossary", given, "--save-glossary", target, original=source)
        found = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual((found["徐峰"]["ru"], found["徐峰"]["note"], len(found)), ("Сюй Фын", "Мужчина.", 4))
        self.assertIn("Вместо «Сюй Фын» (徐峰) в переводе «Сюй Фэн»", printed)

    def test_a_name_written_otherwise_once(self):
        source, translation = self.book()
        place = next(place for place, line in enumerate(translation) if line.startswith("Сюй Фэн улыбается"))
        translation[place] = translation[place].replace("Фэн", "Фэнь")
        self.assertIn("в книге обычно пишется «Сюй Фэн»", self.check(translation, original=source))

    def test_the_pairs_go_to_a_table(self):
        table = self.folder / "пары.tmx"
        self.check([*RIGHT[:3], *RIGHT[4:]], "--save-pairs", table)
        rows = read_pairs(table)
        self.assertEqual((len(rows), rows[2][1:]), (8, (ORIGINAL[2], RIGHT[2])))
        self.assertIn("--save-pairs сохраняет таблицу", self.check(RIGHT, "--save-pairs", self.folder / "пары.txt", code=2))

    def test_ordinary_words_are_no_names(self):
        self.assertEqual(learned_glossary([("天亮了。", "На рассвете."), ("天亮了。", "Но утро. На"), ("天亮了。", "На Лу")] * 3, {}), {})


class OtherTranslationTests(_Checked):
    """Another translation of the whole book stands beside this one, wherever a table of pairs does."""

    def rival(self, suffix, lines=RIGHT):
        path = self.folder.resolve() / f"другой{suffix}"
        if suffix == ".txt":
            path.write_text("\n".join(lines), encoding="utf-8")
        else:
            book = ebook.Novel(lines[0], "", [ebook.Section(lines[1], 1, lines[2:5]), ebook.Section(lines[5], 1, lines[6:])],
                               datetime(2026, 1, 2, tzinfo=timezone.utc))
            ebook.writer(path, lambda name: book)(path)
        return path

    def test_paragraphs_find_their_translation_in_a_book(self):
        for suffix in (".txt", ".epub", ".fb2", ".fb2.zip"):
            found = other_translation(self.rival(suffix), ORIGINAL[1:])
            self.assertEqual([(original, text.replace("\u00a0", " ")) for _, original, text in found], list(zip(ORIGINAL, RIGHT))[1:], suffix)
        joined = [*RIGHT[:3], " ".join(RIGHT[3:5]), *RIGHT[5:]]
        self.assertEqual([original for _, original, _ in other_translation(self.rival(".txt", joined), ORIGINAL)], [*ORIGINAL[:4], *ORIGINAL[5:]])
        with self.assertRaisesRegex(ValueError, "не похож на перевод этой книги"):
            other_translation(self.rival(".txt", ["Глава 1. Снег", "Конец."]), ORIGINAL)
        with self.assertRaisesRegex(ValueError, "нет русского текста"):
            other_translation(self.rival(".txt", ORIGINAL), ORIGINAL)

    def test_a_sample_is_compared_with_a_book(self):
        sample = self.folder / "проба.txt"
        sample.write_text("他走了。\nОн ушёл.\n", encoding="utf-8")
        self.assertEqual(Earlier(sample, lambda: ORIGINAL).of("他走了。"), ["[проба] Он ушёл."])
        for suffix in (".txt", ".epub"):
            self.assertEqual(Earlier(self.rival(suffix), lambda: ORIGINAL).of(ORIGINAL[7]), [f"[другой] {RIGHT[7]}"])

    def test_an_agent_sees_what_differs(self):
        table = self.folder.resolve() / "пары.csv"
        mine = [*RIGHT[:7], "Комнату давно не топили.", RIGHT[8]]
        write_pairs(table, iter(("", original, text) for original, text in zip(ORIGINAL, mine)), ".csv")
        result = Translator().read_pairs(str(table), other=str(self.rival(".txt")))
        self.assertEqual([(row["translation"], row["other"]) for row in result["pairs"]], [(mine[7], RIGHT[7])])
        with self.assertRaisesRegex(ServerError, "не похож на перевод"):
            Translator().read_pairs(str(table), other=str(self.rival(".txt", ["Глава 1", "Да."])))


class HeadingTests(TestCase):
    def test_the_ways_to_number_a_chapter(self):
        for line, number in (("Глава 5. Снег", 5), ("Глава двадцать первая: Снег", 21), ("Том 2. Глава 5", 5), ("Книга первая, глава 5", 5), ("Гл. 5 Снег", 5), ("Ch. 5 Snow", 5),
                             ("5-я глава", 5), ("Двадцать пятая глава", 25), ("ГЛАВА IV. СНЕГ", 4), ("Глава XLIX", 49), ("Эпизод 5", 5), ("第2卷 第5章 雪", 5),
                             ("5. Снег", 5), ("5、雪", 5), ("005 雪", 5), ("Глава семьи вошёл в дом.", None), ("Глава клана сказал: пять лет назад", None),
                             ("Пятая глава была скучной.", None), ("5 лет назад", None), ("Том Сойер", None), ("Глава Ли", None), ("В пятой главе", None)):
            with self.subTest(line):
                self.assertEqual(opened_chapter(line), number)

    def test_bare_numbers_in_a_txt(self):
        story = ["Он вошёл.", "Она молчала.", "Шёл снег.", "Стемнело."]
        with TemporaryDirectory() as folder:
            book = Path(folder) / "book.txt"
            book.write_text("\n".join([*("1. Снег", *story), *("2. Ночь", *story), *("3. Дорога", *story)]), encoding="utf-8")
            self.assertEqual([item.opens for item in read_paragraphs(book) if item.opens], [1, 2, 3])
            book.write_text("\n".join([*story, "1. Рис", "2. Чай", "3. Соль", *story]), encoding="utf-8")
            self.assertEqual([item.opens for item in read_paragraphs(book) if item.opens], [])
