"""Round 459: a PDF with a text becomes paragraphs, without the numbers of pages and the running heads."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import io
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.checking import read_paragraphs
from ai_translator.cli import main as cli
from ai_translator.formats import unsupported_format
from ai_translator.mcp_server import _BY_JOINING, ServerError, Translator
from ai_translator.pdf import pdf_lines
from ai_translator.webpage import DOCUMENTS

LONG = "他推开了门，雪落在肩上。她抬起头，看见远处的灯火，心里忽然安静下来，一句话也没有说。"
BOOK = ["第一章 雪", LONG + LONG, "“走！”", "老人说：“天冷，进来坐吧。”", LONG + "他走了。", "第二章 夜", LONG, "她笑了。", LONG + LONG + LONG]
WIDTH = 20


def typeset(paragraphs, indent=2, head="", height=12):
    """The lines of every page as a printer sets them: where a line begins, its height on the page and the text."""
    lines = []
    for text in paragraphs:
        chapter = text.startswith("第")
        shift = 0 if chapter else indent
        first = WIDTH - shift
        parts = [text[:first], *(text[start:start + WIDTH] for start in range(first, len(text), WIDTH))]
        lines += [(50 + 10 * (shift if number == 0 else 0), part) for number, part in enumerate(parts) if part]
    pages = []
    for start in range(0, len(lines), height):
        number = start // height + 1
        page = [(50, 560, head)] if head else []
        page += [(x, 530 - 16 * row, text) for row, (x, text) in enumerate(lines[start:start + height])]
        pages.append([*page, (140, 20, f"- {number} -")])
    return pages


def pdf(pages, encoding=None, packed=False, wrap=None, tail="", scale=False, box="[0 0 300 595]", twice=False):
    """A PDF with one font. ``encoding`` is the name of a Chinese one instead of a table of its own."""
    letters = sorted({character for page in pages for _, _, text in page for character in text})
    codes = {character: number for number, character in enumerate(letters, 1)}
    objects = {}

    def stream(data, entries=""):
        kind = ""
        if wrap == "flate":
            data, kind = zlib.compress(data), "/Filter /FlateDecode"
        elif wrap == "ascii":
            data, kind = base64.a85encode(zlib.compress(data)) + b"~>", "/Filter [/ASCII85Decode /FlateDecode]"
        return f"<< /Length {len(data)} {kind} {entries} >>\nstream\n".encode() + data + b"\nendstream"

    def coded(text):
        if encoding is None:
            return "".join(f"{codes[character]:04X}" for character in text)
        return text.encode("gb18030" if encoding.startswith("GB") else "utf-16-be").hex()

    chars = "".join(f"<{code:04X}> <{character.encode('utf-16-be').hex()}>\n" for character, code in codes.items())
    objects[4] = stream(f"begincmap 1 begincodespacerange <0000> <FFFF> endcodespacerange {len(codes)} beginbfchar\n{chars}endbfchar endcmap".encode())
    table = "/Encoding /Identity-H /ToUnicode 4 0 R" if encoding is None else f"/Encoding /{encoding}"
    objects[3] = f"<< /Type /Font /Subtype /Type0 /BaseFont /A#20B {table} >>".encode()
    kids = []
    for number, page in enumerate(pages):
        where = "1 0 0 1 {} {} Tm" if not scale else "10 0 0 10 {} {} Tm"
        text = "".join(f"BT /F1 {1 if scale else 10} Tf {where.format(x, y)} <{coded(line)}> Tj ET\n" * (2 if twice else 1) for x, y, line in page)
        objects[10 + 2 * number] = stream(text.encode())
        objects[11 + 2 * number] = f"<< /Type /Page /Parent 2 0 R /Contents {10 + 2 * number} 0 R >>".encode()
        kids.append(f"{11 + 2 * number} 0 R")
    objects[2] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} /MediaBox {box} /Resources << /Font << /F1 3 0 R >> >> >>".encode()
    objects[1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    out = b"%PDF-1.7\n"
    if packed:
        plain = {number: data for number, data in objects.items() if b"stream" not in data}
        places, body = [], b""
        for number, data in plain.items():
            places.append(f"{number} {len(body)}")
            body += data + b" "
        first = " ".join(places).encode() + b" "
        # The rows of the table, each told by its difference from the row above.
        rows = (first + body).ljust((len(first + body) + 7) // 8 * 8)
        data, above = b"", bytes(8)
        for start in range(0, len(rows), 8):
            row = rows[start:start + 8]
            data += b"\x02" + bytes(one - other & 0xFF for one, other in zip(row, above))
            above = row
        data = zlib.compress(data)
        objects = {number: data for number, data in objects.items() if number not in plain}
        objects[90] = (f"<< /Type /ObjStm /N {len(plain)} /First {len(first)} /Length {len(data)} /Filter /FlateDecode "
                       "/DecodeParms << /Predictor 12 /Columns 8 >> >>\nstream\n").encode() + data + b"\nendstream"
        objects[91] = f"<< /Type /XRef /Root 1 0 R {tail} /Length 0 >>\nstream\n\nendstream".encode()
    for number, data in objects.items():
        out += f"{number} 0 obj\n".encode() + data + b"\nendobj\n"
    return out if packed else out + f"trailer\n<< /Root 1 0 R {tail} >>\nstartxref\n0\n%%EOF".encode()


class PdfTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()

    def write(self, *arguments, name="雪夜.pdf", **options):
        path = self.folder / name
        path.write_bytes(pdf(*arguments, **options))
        return path

    def run_cli(self, *arguments, code=0):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli([*map(str, arguments)]) or 0, code, output.getvalue())
        return output.getvalue()

    def test_lines_become_paragraphs(self):
        for options in ({}, {"wrap": "flate"}, {"wrap": "ascii"}, {"packed": True}, {"packed": True, "wrap": "flate"}, {"encoding": "GBK-EUC-H"},
                        {"encoding": "UniGB-UCS2-H"}, {"scale": True}, {"twice": True}, {"tail": "/Encrypt null"}):
            with self.subTest(options):
                self.assertEqual(pdf_lines(self.write(typeset(BOOK), **options)), BOOK)

    def test_heads_and_numbers_are_left_out(self):
        self.assertEqual(pdf_lines(self.write(typeset(BOOK * 4, head="雪夜行 · 林某 著"))), BOOK * 4)
        # The heading of the chapter stands above every page of it, and the numbers of the pages change.
        pages = [[(50, 560, f"第{number}章 雪"), (140, 20, f"第 {number} 页"), (50, 530, LONG[:WIDTH]), (50, 514, LONG[WIDTH:2 * WIDTH])] for number in (1, 1, 2, 2, 3)]
        self.assertEqual([line for line in pdf_lines(self.write(pages)) if "章" in line], ["第1章 雪", "第2章 雪", "第3章 雪"])

    def test_paragraphs_set_apart_by_a_gap(self):
        whole = LONG[:WIDTH - 1] + "。"
        pages = [[(50, 500, whole), (50, 470, whole), (50, 440, LONG[:WIDTH]), (50, 424, LONG[WIDTH:]), (50, 394, whole), (50, 378, LONG[:9])]]
        self.assertEqual(pdf_lines(self.write(pages)), [whole, whole, LONG, whole + LONG[:9]])

    def test_what_lies_beyond_the_paper_is_not_read(self):
        pages = [[(50, 500, "他来了。"), (50, -20, "她走了。")], [(50, 700, "他来了。"), (50, 500, "她走了。"), (50, 484, LONG[:WIDTH])]]
        self.assertEqual(pdf_lines(self.write(pages)), ["他来了。", "她走了。", LONG[:WIDTH]])

    def test_the_number_of_a_footnote_is_left_out(self):
        path = self.write([[(50, 500, LONG[:WIDTH]), (250, 503, "[1]"), (50, 484, LONG[WIDTH:])]])
        data = path.read_bytes()
        path.write_bytes(data.replace(b"BT /F1 10 Tf 1 0 0 1 250 503 Tm", b"BT /F1  6 Tf 1 0 0 1 250 503 Tm"))
        self.assertEqual(pdf_lines(path), [LONG])
        path.write_bytes(data)
        self.assertEqual(pdf_lines(path), [LONG[:WIDTH] + "[1]" + LONG[WIDTH:]])

    def test_a_little_room_parts_paragraphs(self):
        # LibreOffice and Word: no indent, and a third of a line between paragraphs whose last line may be full.
        full = LONG[:WIDTH]
        page, height, expected = [], 560, []
        for number in range(8):
            lines = [full] * (number % 3 + 1)
            expected.append("".join(lines))
            for text in lines:
                page.append((50, height, text))
                height -= 16
            height -= 6
        self.assertEqual(pdf_lines(self.write([page])), expected)

    def test_a_book_printed_in_columns(self):
        """From the top to the bottom and from the right to the left, as in Taiwan."""
        columns = [[(400 - 20 * row, 540 - 10 * round((x - 50) / 10), text) for row, (x, _, text) in enumerate(page[:-1])] for page in typeset(BOOK, height=14)]
        whole = [[*page, (200, 20, f"- {number} -")] for number, page in enumerate(columns, 1)]
        self.assertEqual(BOOK, pdf_lines(self.write([page[:-1] for page in whole], encoding="UniGB-UTF16-V", box="[0 0 500 595]")))
        # Other programs draw every character by itself, a little higher or lower.
        apart = [[(x, y - 10 * place - (ord(character) % 3) / 2, character) for x, y, text in page[:-1] for place, character in enumerate(text)] + page[-1:] for page in whole]
        self.assertEqual(BOOK, pdf_lines(self.write(apart, box="[0 0 500 595]")))

    def test_the_contents_are_left_out(self):
        pages = [[(120, 560, "目录"), (50, 540, "第一章 雪…………3"), (50, 524, "第二章 夜 . . . . . . 15")], [(50, 500, "第一章 雪"), (70, 484, "他说：“一……二……3。”")]]
        self.assertEqual(pdf_lines(self.write(pages)), ["第一章 雪", "他说：“一……二……3。”"])

    def test_a_translation_in_russian(self):
        pages = [[(50, 500, "Глава 1. Снег"), (70, 480, "Он толкнул дверь, и снег упал ему на пле-"), (50, 464, "чи. Она подняла голову и увидела вдалеке"),
                  (50, 448, "огни."), (70, 432, "— Идём, — сказал старик.")]]
        self.assertEqual([(item.text, item.opens) for item in read_paragraphs(self.write(pages))],
                         [("Глава 1. Снег", 1), ("Он толкнул дверь, и снег упал ему на плечи. Она подняла голову и увидела вдалеке огни.", None), ("— Идём, — сказал старик.", None)])

    def test_the_book_becomes_a_txt(self):
        self.assertIn("Текст взят из файла «雪夜.pdf»", self.run_cli("join", self.write(typeset(BOOK))))
        self.assertEqual((self.folder / "雪夜.txt").read_text(encoding="utf-8").split(), " ".join(BOOK).split())

    def test_a_translation_that_stopped_goes_on(self):
        ready = self.folder / "перевод.txt"
        ready.write_text("Глава 1. Снег\n" + "Он толкнул дверь, и снег упал ему на плечи. Она подняла голову и увидела вдалеке огни; на сердце вдруг стало спокойно, и она молчала. " * 2
                         + "\n— Идём!\nСтарик сказал: «Холодно, заходите, посидите».\nОн толкнул дверь, и снег упал ему на плечи. Она подняла голову, увидела вдалеке огни и молчала. Он ушёл.\n", encoding="utf-8")
        path = self.write(typeset([*BOOK, *[line.replace("雪", "风") for line in BOOK[1:]]]))
        printed = self.run_cli("check", path, ready)
        self.assertIn(f'Перевод кончается перед главой «第二章 夜», это 2 из 3. Готовые главы возьмёт, а остальное переведёт translate "{path}" --ready "{ready}".', printed)

    def test_the_book_is_translated_at_once(self):
        path, text = self.write(typeset(BOOK)), self.folder / "雪夜.txt"
        printed = self.run_cli("inspect", path)
        self.assertIn("Текст взят из файла «雪夜.pdf» и сохранён рядом: 雪夜.txt. Переводиться будет он.", printed)
        self.assertIn("Абзацев с китайским текстом", printed)
        # The reader corrected the text by hand: it is not taken from the PDF again.
        text.write_text("第一章\n他走了。\n", encoding="utf-8")
        printed = self.run_cli("inspect", path)
        self.assertIn("Взят текст, сохранённый раньше: 雪夜.txt.", printed)
        self.assertIn("Абзацев с китайским текстом: 2.", printed)
        self.assertEqual(text.read_text(encoding="utf-8"), "第一章\n他走了。\n")
        text.write_text("Перевод этой книги.\n", encoding="utf-8")
        self.assertIn("рядом уже лежит другой с этим именем", self.run_cli("inspect", path, code=1))
        self.assertEqual(text.read_text(encoding="utf-8"), "Перевод этой книги.\n")
        with self.assertRaisesRegex(ServerError, "join_chapters"):
            Translator().estimate(str(path.resolve()))
        self.assertEqual(set(_BY_JOINING), DOCUMENTS)

    def test_what_cannot_be_read_is_said(self):
        self.assertIn("закрыт паролем", self.run_cli("join", self.write(typeset(BOOK), tail="/Encrypt << /Filter /Standard >>"), code=1))
        self.assertIn("картинки страниц", self.run_cli("join", self.write([[]]), code=1))
        self.assertIn("какие это иероглифы", self.run_cli("join", self.write(typeset(BOOK), encoding="Identity-H"), code=1))
        broken = self.write(typeset(BOOK))
        broken.write_bytes(broken.read_bytes().replace(b"/Kids", b"/Kinds"))
        self.assertIn("какие это иероглифы", self.run_cli("join", broken, code=1))
        broken.write_bytes(broken.read_bytes().replace(b"/Type /Page ", b"/Type /Page /Resources << /Font << /F1 3 0 R >> >> "))
        self.assertEqual(pdf_lines(broken), BOOK)
        (self.folder / "a.pdf").write_bytes(b"<book>")
        self.assertIn("не похож на PDF", self.run_cli("join", self.folder / "a.pdf", code=1))
        self.assertIn("ai-translator join", unsupported_format(Path("book.pdf")))
