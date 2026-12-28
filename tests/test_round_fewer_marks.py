from unittest import TestCase

from lxml import etree

from ai_translator.formats import ANCHOR, _xml_units

LINE = "他走了很久，天色暗了。"


def units_of(markup):
    root = etree.fromstring(f'<body xmlns="http://www.w3.org/1999/xhtml">{markup}</body>')
    return root, _xml_units([root], xhtml=True)


class FewerMarksTests(TestCase):
    def check(self, markup, source, translation, expected):
        root, units = units_of(markup)
        self.assertEqual([unit.source for unit in units], [source])
        units[0].replace(translation)
        text = etree.tostring(root, encoding="unicode")
        self.assertEqual(text[text.index(">") + 1:text.rindex("<")], expected)
        return units[0]

    def test_a_paragraph_in_a_span_of_its_own_is_plain(self):
        self.check(f'<p>\n<span class="t">　　{LINE}</span>\n</p>', LINE, "Он шёл долго.", '<p>\n<span class="t">　　Он шёл долго.</span>\n</p>')

    def test_what_stands_at_the_ends_stays_there(self):
        self.check(f'<p><img src="a.png"/>{LINE}<a href="#n" id="r"><img src="n.png"/></a></p>', LINE, "Он шёл долго.",
                   '<p><img src="a.png"/>Он шёл долго.<a href="#n" id="r"><img src="n.png"/></a></p>')

    def test_a_note_has_one_mark_on_each_side(self):
        unit = self.check('<p>他走了<sup><a href="#n">[1]</a></sup>，天黑了。</p>', "他走了⟦A1⟧[1]⟦A2⟧，天黑了。", "Он ушёл⟦A1⟧[1]⟦A2⟧, стемнело.",
                          '<p>Он ушёл<sup><a href="#n">[1]</a></sup>, стемнело.</p>')
        self.assertEqual(unit.link_labels, (("⟦A1⟧", "⟦A2⟧"),))

    def test_a_break_beside_a_tag_is_still_a_break(self):
        for markup in ("<h2><span>第一章</span><br/><b>初见</b></h2>", "<h2>第一章<br/><b>初见</b></h2>", "<h2><b>第一章</b><br/>初见</h2>"):
            with self.subTest(markup=markup):
                unit = units_of(markup)[1][0]
                self.assertEqual((unit.source, unit.line_breaks), ("第一章⟦A1⟧初见", {"⟦A1⟧"}))
                self.assertEqual(unit.visible_text(unit.source), "第一章\n初见")

    def test_a_space_between_two_words_keeps_its_place(self):
        self.check("<p><b>李梅</b> <i>走了</i></p>", "李梅⟦A1⟧ ⟦A2⟧走了", "Ли Мэй⟦A1⟧ ⟦A2⟧ушла", "<p><b>Ли Мэй</b> <i>ушла</i></p>")

    def test_no_mark_stands_at_an_end_or_beside_another(self):
        for markup in (f"<p><b><i>{LINE}</i></b></p>", "<p><b>他<i>走</i></b><u><s>了</s></u></p>", "<p><a href='#x'><b>雪</b></a></p>"):
            source = units_of(markup)[1][0].source
            self.assertNotRegex(source, r"^⟦|⟧$|⟧⟦")
            self.assertEqual(ANCHOR.sub("", source), "".join(etree.fromstring(markup).itertext()))
