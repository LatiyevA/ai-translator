"""Round 510: a DOC of Word 97 is read without a converter."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import io
import zlib
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from struct import pack, pack_into
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.cli import main as cli
from ai_translator.old_word import SIGNATURE, old_word_lines
from ai_translator.webpage import story_lines

# Saved by LibreOffice: two headings, a link, a line break, a table.
SAMPLE = zlib.decompress(base64.b85decode(
    'c-rlnYfMx}6vxlpU6#8bxGbPnv8=d)qQZ)RVq4`UBI*L7BK1Le3Mwq+QNcD1v1x1KBQ|aIOJk$a#y(=`<CAGxzqCm|w6$p@F=-n6t(vA)V?U5aw*NDC7FNW1Sxj5oJ?6)qd+*MiGc)JR>w4+ixT~i='
    'ocR-tktfJP!+ty2f}RQB2;3l{sb|A}zd!KUAC^Z-?x-vGp%wiX0l3d2fe!2-3Pgh`AO^&OsjA=O)HN)Rrfei1{&ka!R#Q8!ozzDYk!kRl;PTAm88-Plvl7-Hy8giU9ZLN3T)^?~1o0pNBubwknhs`w'
    '$G}W53nYQr;Bk-)TwspUKNnZGN~hwQrqT;=O$Q6XBCr@_fK1>4OF$M_3bH{C$OX&5a*zjB$oY)uN$?a{308r8Pyh-+5hw<$K?zs`O2JxC2G)V~U<2@ia!>&(!A4L8Hi6Ax3#bNLK@E5sYy;cD4zLr{'
    'f@f46>;J(qR6w&O%J3nZU6Vd>(Qu6t?!OJK4V}I&Uvsys+Sl2*xY)O+r>&{ITl&O?Dt=b%YmlD6=?vV+_ZiFScHT$NKG+w9v5W{=oba?Ll(J2Fq#<Z;$4$Q`+uerV@?lhKqdMBF{CJ6*(%quK&0bWP'
    'PUU45ssu%4GpMc9ZtVgUWmal0wd&nqXITW*;azQMo)vvA96~rng^Z0-YC^e<)QYil7yNmNj1WQjsT6<a1|^*7Wp5u<;GrB{aM?zg9@?&p``0alHal+lZ%Th>U47I6eVwQW>)RtEvM}A=(L&TuE7L^@'
    '4JQk7iV_*WciYBxIYx}Kxdo!Lyvzo>Y_KbdMvY2B92GjaoNTGL5bf6p-7ffd6ZK+_;K+|7XJdj8C=qdg=CF+BOh=qZ5ggT4#7Zl5$=_<|BQ84<@s@&evqZkMuL#z4;1{hZzg^lFkJ5UjeN$kcQ+7zM'
    'E;uW<{|;TG${H4mR5?<uMZQL96W=AsT!yAx`MZrGSB_Sjps60M)&v`iq_%FP`EQpT<r3K=I5S3u;p9qDFIGx>g7b}S&1j5r7PqK#3(jccepP*0E9)-@Nf}i<jDD&cBP*vr(~S{!jvA3xsXXyp6a0z&'
    'ff87>z+$`B7;JP^0<D>LOqdCdO)$3&hIgR?UR?L#$`d{Z12=gN$}tmtRp|aUG=)!w(9%?M+6&;Stt#wV+2Xhd=V7<0mrh<c;u<dKZ<1v-o2b(|n>p*Mr3+M2kIYwtQe7A@nxsDN>{gyUOqNvw>zeSd'
    'N|wb=RmE-O2)(|6a)R41&mF2Yg>XorAHjJ31-iRMj57$UX*5sX>C%N?I;P+AR989DEOPdio*tG-OkbXdU*?#IcA4y?30u<tFpNE<)?Jg5OJ7~@8@ljK+~EWC9<6&fnp?mEu8w)m3(*$DSvMx06`1@p'
    '5g{3fzf5WfRrRo+Lqi*HT|-x2e*4x?d5h!y*K}H#_VE>N;TP2UTB!A@U9Cf-)cP`7ts8l*-Kf^v9ja5W-7(hAn(D3mAbn=i<H;{)h1lS-!$WR3KM!^UHB-e>QJrsZUHkHJ+{132Mwzjr_q7k)r%aWz'
    'pipUBP<pH!lz)$^hCOOxmg3(eOrYmZYep-dSJ!~t#C<lnpcy-vkexEbb?rPfQGHO}A2efE6_)>|TpHtlf0t-<CEWO73CsUl7CleitNUFvd*k)vG1OOcu7PTQeshX{T21|lXm9?$>&G?Ep!d{X`>r3i'
    'H0{znF_h%$IFhzW^UQV)dT$@nJn?eFRD%ubYHY;TV^{8_b$FI?-=$UxX8i;je&cLIBGxx-!TN*IxE{vUCHLG7$bSv*vU(z^#v4hI@-5q$R1-rBYQ8)9ikEE(%cKQsJU2)M=^z6Xf@1I-=mq=1i=bbf'
    'WY8V@gNEql(62+`_WKu$)l-Ir^;FAlzOm_Ivo17USa7lAf*f67;lXQskOdBali)OX2b=?+sC~fi!3F<j?&hwK%HIdy><hlR>y&ucq-q=$M;15LxkrvA3*2NA>KW48v7~p4>29&MnKvH#poce8t>T8('
    'Z*qfcAC#ME=OAx2{ECrO$Alhd586lwOOlb$0tss%p(D|pO_pqI0~6VB!)l{8#*rl-V*kZETij^fqr^zt7>B@|*S?sZ^iX~Ug1$nd<beYju7NKL<_xr3QwEl4bB`_4++Zo*&(ES*kNN#CKhZ9Kefh17'
    'S&r9FVE?;l=sfT9BgQ=AZz40)J}~hA3j%xH`#lfK!;^>k{g?Y`>^G$G^6=5j#TkKfk|KF{+d<`+_jgbH01aNj8Y4)ZwwsjQBj+^b@`OL+5eM2?uVn)I+1|iO#gd?}453IYO0&}FH()b)*w$AgjdZa*'
    'c&?jt{U@S7MV<SR?6)fFLI3mdJ^LPi(`g?0VmJDA=zcOE`UBsq&FY^AK2YgusjCs~;KQo3M}Aspm*1_-$;=SyKOY3n%_8p6JhApz9)f=E?LZCx1c<s?bN'
))
STORY = ["第一章 初雪", "她推开门，外面下着雪。他没有回来。", "“走吧。”他说。链接", "第一行", "第二行 abc é", "甲", "乙", "", "第二章 夜", "天黑了。"]


def of_word_95(text, codec, language):
    """The oldest kind: the text in one piece and in the encoding of the system."""
    main = bytearray(4096)
    data = text.encode(codec)
    pack_into("<HHHHHH", main, 0, 0xA5EC, 104, 0, language, 0, 0)
    pack_into("<2I", main, 24, 1024, 1024 + len(data))
    main[1024:1024 + len(data)] = data
    head = bytearray(512)
    head[:8] = SIGNATURE
    pack_into("<HH", head, 30, 9, 6)
    pack_into("<IIIIIIIII", head, 44, 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0, 0)
    pack_into("<108I", head, 80, *[0xFFFFFFFF] * 108)

    def entry(name, start, size):
        raw = name.encode("utf-16-le")
        return raw.ljust(64, b"\0") + pack("<H", len(raw) + 2) + bytes(50) + pack("<III", start, size, 0)

    table = pack("<128I", 0xFFFFFFFD, 0xFFFFFFFE, *range(3, 10), 0xFFFFFFFE, *[0xFFFFFFFF] * 118)
    return bytes(head) + table + (entry("Root Entry", 0xFFFFFFFE, 0) + entry("WordDocument", 2, 4096)).ljust(512, b"\0") + bytes(main)


class OldWordTests(TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())).resolve() / "雪夜.doc"

    def lines(self, data):
        self.path.write_bytes(data)
        return old_word_lines(self.path)

    def test_the_story_is_read(self):
        self.assertEqual(self.lines(SAMPLE), STORY)
        # A file cut short after its last used sector is still whole.
        self.assertEqual(self.lines(SAMPLE.rstrip(b"\0")), STORY)

    def test_a_document_of_word_95(self):
        self.assertEqual(self.lines(of_word_95("第一章 雪\r她走了。\r", "gb18030", 0x0804)), ["第一章 雪", "她走了。"])
        self.assertEqual(self.lines(of_word_95("第一章 雪\r她走了。\r", "cp950", 0x0404)), ["第一章 雪", "她走了。"])
        self.assertEqual(self.lines(of_word_95("Он ушёл.\r", "cp1251", 0x0419)), ["Он ушёл."])

    def test_a_locked_and_a_broken_one(self):
        locked = bytearray(of_word_95("雪", "gb18030", 0x0804))
        locked[512 * 3 + 11] |= 1
        with self.assertRaisesRegex(ValueError, "закрыт паролем"):
            self.lines(bytes(locked))
        for data in (b"", SIGNATURE, SAMPLE[:3000], SAMPLE[:1024], b"\0" * 9000, SAMPLE.replace(b"W\0o\0r\0d\0", b"V\0o\0r\0d\0")):
            with self.subTest(len(data)), self.assertRaisesRegex(ValueError, "повреждён или не похож"):
                self.lines(data)

    def test_the_name_may_lie_about_the_kind(self):
        for name, data, first in (("a.docx", SAMPLE, STORY[0]), ("a.wps", SAMPLE, STORY[0]), ("a.doc", b"{\\rtf1\\ansi abc}", "abc"),
                                  ("a.doc", "<html><body><p>第一章 雪</p></body></html>".encode(), "第一章 雪")):
            path = self.path.with_name(name)
            path.write_bytes(data)
            with self.subTest(name):
                self.assertEqual(next(line for line in story_lines(path) if line), first)

    def test_it_is_translated_at_once(self):
        self.path.write_bytes(SAMPLE)
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            self.assertEqual(cli(["inspect", str(self.path)]), 0, output.getvalue())
        self.assertIn("Текст взят из файла «雪夜.doc» и сохранён рядом: 雪夜.txt.", output.getvalue())
