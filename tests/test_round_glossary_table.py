"""Round 230: a glossary may be a plain table from a spreadsheet or lines of a text file."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import json
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.mcp_server import ServerError, Translator
from ai_translator.pipeline import load_glossary

WANTED = {"林黛玉": {"ru": "Линь Дайюй", "strict": False, "forms": [], "note": "девушка, говорит язвительно"}, "贾宝玉": "Цзя Баоюй"}


def write_xlsx(path, sheet, shared=()):
    main = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    relation = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("xl/workbook.xml", f'<workbook {main} {relation}><sheets><sheet name="A" sheetId="1" r:id="rId7"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId7" Type="x" Target="worksheets/first.xml"/></Relationships>')
        if shared:
            archive.writestr("xl/sharedStrings.xml", f"<sst {main}>{''.join(f'<si>{item}</si>' for item in shared)}</sst>")
        archive.writestr("xl/worksheets/first.xml", f"<worksheet {main}><sheetData>{sheet}</sheetData></worksheet>")


class GlossaryTableTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def load(self, name, content, encoding="utf-8"):
        path = self.folder / name
        path.write_bytes(content.encode(encoding))
        return load_glossary(path)

    def test_every_usual_way_to_write_a_table(self):
        for name, content, encoding in (
            ("a.txt", "# имена\n林黛玉 = Линь Дайюй = девушка, говорит язвительно\n\n贾宝玉=Цзя Баоюй\n", "utf-8"),
            ("b.txt", "林黛玉 — Линь Дайюй — девушка, говорит язвительно\r\n贾宝玉 — Цзя Баоюй\r\n", "utf-8-sig"),
            ("c.txt", "林黛玉 → Линь Дайюй: девушка, говорит язвительно\n贾宝玉 -> Цзя Баоюй", "utf-8"),
            ("d.csv", 'Термин;Пиньинь;Перевод;Кто это\n林黛玉;Lín Dàiyù;Линь Дайюй;"девушка, говорит язвительно"\n贾宝玉;Jiǎ Bǎoyù;Цзя Баоюй;\n薛宝钗;;;\n', "utf-8"),
            ("e.csv", 'Линь Дайюй,林黛玉,"девушка, говорит язвительно"\nЦзя Баоюй,贾宝玉,\n', "utf-8-sig"),
            ("f.txt", "林黛玉\tЛинь Дайюй\tдевушка, говорит язвительно\r\n贾宝玉\tЦзя Баоюй\r\n", "utf-16"),
        ):
            with self.subTest(name):
                self.assertEqual(self.load(name, content, encoding), WANTED)

    def test_an_xlsx(self):
        path = self.folder / "names.xlsx"
        shared = ("<t>Оригинал</t>", "<t>Перевод</t>", "<r><t>林</t></r><r><t>黛玉</t></r><rPh sb='0' eb='1'><t>リン</t></rPh>", "<t>Линь Дайюй</t>")
        write_xlsx(path, '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="C1" t="s"><v>1</v></c></row>'
                         '<row r="3"><c r="A3" t="s"><v>2</v></c><c r="B3"><v>7</v></c><c r="C3" t="s"><v>3</v></c>'
                         '<c r="E3" t="inlineStr"><is><t>девушка, говорит язвительно</t></is></c></row>'
                         '<row r="4"><c r="A4" t="inlineStr"><is><t>贾宝玉 </t></is></c><c r="C4" t="str"><v>Цзя Баоюй</v></c></row>', shared)
        self.assertEqual(load_glossary(path), WANTED)
        self.assertEqual(Translator.read_glossary(str(path))["count"], 2)
        with self.assertRaisesRegex(ServerError, "только прочитать"):
            Translator.update_glossary(str(path), {"王": "Ван"})
        path.write_bytes(b"PK\x03\x04broken")
        with self.assertRaisesRegex(ValueError, "Не удалось прочитать таблицу XLSX"):
            load_glossary(path)

    def test_what_is_wrong_is_named(self):
        for content, words in (("просто текст\n", "не нашлось столбца"), ("", "не нашлось столбца"),
                               ("林黛玉 = Линь Дайюй\n贾宝玉 = Цзя Баоюй\n林黛玉 = Лин Дайюй", "по-разному в строках 1 и 3")):
            with self.subTest(content), self.assertRaisesRegex(ValueError, words):
                self.load("x.txt", content)
        # The same line twice is no mistake, and a JSON stays a JSON under any name.
        self.assertEqual(self.load("x.txt", "林黛玉 = Линь Дайюй\n林黛玉 = Линь Дайюй"), {"林黛玉": "Линь Дайюй"})
        self.assertEqual(self.load("x.txt", json.dumps({"王": "Ван"})), {"王": "Ван"})
        with self.assertRaisesRegex(ValueError, "Глоссарий"):
            self.load("x.json", "林黛玉 = Линь Дайюй")
