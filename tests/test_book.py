"""Рухавік book на выдуманых кнігах: extract → sync → пераклад → patch.

    python -X utf8 -m unittest discover -s tests
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from unittest import mock
from xml.dom import minidom

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import config, tables  # noqa: E402
from belloc.engines import base, book  # noqa: E402
from belloc.engines.book import convert, xhtml  # noqa: E402

CONTAINER = ('<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
             '<rootfiles><rootfile full-path="OPS/content.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')
PAGE = ('<?xml version="1.0" encoding="utf-8"?>\n<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="en" lang="en"><head><title>Orig</title></head>'
        '<body>%s</body></html>')
NAV = ('<nav epub:type="toc"><h2>Contents</h2><ol><li><a href="c1.xhtml">One</a></li>'
       '<li><a href="c2.xhtml">Second part</a></li></ol></nav>')
NCX = ('<?xml version="1.0"?><ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1"><head>'
       '<meta name="dtb:uid" content="orig-id"/></head><docTitle><text>Orig</text></docTitle><navMap>'
       '<navPoint id="n1" playOrder="1"><navLabel><text>One</text></navLabel><content src="c1.xhtml"/></navPoint>'
       '<navPoint id="n2" playOrder="2"><navLabel><text>Second part</text></navLabel><content src="c2.xhtml"/>'
       '</navPoint></navMap></ncx>')


def write_epub(path, pages, *, version="3.0", nav=NAV, extra=(), raw=False):
    """Кніга з раздзелаў: {"c1.xhtml": "<h1>…"}; extra — [(імя, байты, радок manifest)]."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    items = "".join(f'<item id="{n[:-6]}" href="{n}" media-type="application/xhtml+xml"/>' for n in pages)
    spine = "".join(f'<itemref idref="{n[:-6]}"/>' for n in pages)
    if nav:
        items += '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
    items += '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>' + "".join(x[2] for x in extra)
    opf = (f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="{version}" '
           'unique-identifier="uid"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
           '<dc:identifier id="uid">orig-id</dc:identifier><dc:title>Orig</dc:title><dc:creator>A. Writer</dc:creator>'
           '<dc:language>en</dc:language><dc:publisher>Orig House</dc:publisher></metadata>'
           f'<manifest>{items}</manifest><spine toc="ncx">{spine}</spine></package>')
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", CONTAINER)
        z.writestr("OPS/content.opf", opf)
        z.writestr("OPS/toc.ncx", NCX)
        if nav:
            z.writestr("OPS/nav.xhtml", PAGE % nav)
        for n, body in pages.items():
            z.writestr("OPS/" + n, body if raw else PAGE % body)
        for n, data, _ in extra:
            z.writestr("OPS/" + n, data)


class BookCase(unittest.TestCase):
    PAGES = {"c1.xhtml": "<h1>One</h1><p>Hello <i>dear</i> world.</p>", "c2.xhtml": "<h1>Two</h1><p>Bye.</p>"}

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        self.addCleanup(os.environ.pop, "BELLOC_LOCAL", None)

    def book(self, pages=None, section=None, name="orig.epub", credits="Нейрапераклад: мадэль", **kw):
        """Канфіг кнігі і яе арыгінал; name=None — арыгінал тэст пакладзе сам."""
        self.folder = os.path.join(self.tmp, "original")
        os.makedirs(self.folder, exist_ok=True)
        d = os.path.join(self.tmp, "books", "demo")
        os.makedirs(d, exist_ok=True)
        if name:
            write_epub(os.path.join(self.folder, name), pages or self.PAGES, **kw)
        with open(os.path.join(d, "game.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "Кніга", "engine": "book", "hint_lang": None, "credits": credits,
                       "book": {"file": name or "orig.epub", "title": "Кніга", "author": "А. Пісьменнік",
                                **(section or {})}}, f)
        os.makedirs(os.path.join(self.tmp, "local", "demo"), exist_ok=True)
        with open(os.path.join(self.tmp, "local", "demo", "local.json"), "w", encoding="utf-8") as f:
            json.dump({"game_dir": self.folder}, f)
        self.loc = config.load(d)
        return self.loc

    def extract(self):
        with redirect_stdout(io.StringIO()) as log:
            book.extract(self.loc)
            tables.sync(self.loc)
        self.log = log.getvalue()
        return {t: {r["key"]: r["en"] for r in rows} for t, rows in tables.load_all(self.loc).items()}

    def translate(self, by_text):
        """{арыгінал: пераклад}; функцыя — для ўсіх радкоў."""
        for t, rows in tables.load_all(self.loc).items():
            for r in rows:
                r["bel"] = by_text(r["en"]) if callable(by_text) else by_text.get(r["en"], r["bel"])
            tables.save(self.loc, t, rows)

    def patch(self):
        out = os.path.join(self.tmp, "out")
        with redirect_stdout(io.StringIO()) as log:
            self.result = base.patch(self.loc, book, out)
        self.log = log.getvalue()
        name, = os.listdir(out)
        self.out = os.path.join(out, name)
        with zipfile.ZipFile(self.out) as z:
            self.assertEqual(z.namelist()[0], "mimetype")
            files = {n: z.read(n) for n in z.namelist()}
        for n, b in files.items():
            if n.endswith((".xhtml", ".opf", ".ncx")):
                minidom.parseString(b)                      # разметка цэлая
        return {n: b.decode() for n, b in files.items() if n.endswith((".xhtml", ".opf", ".ncx"))}


class TextTest(BookCase):
    """Што бачыць перакладчык і што застаецца ў кнізе."""

    def test_book_goes_the_way_of_a_game(self):
        self.book()
        src = self.extract()
        self.assertEqual(src["ch01"], {"p001": "One", "p002": "Hello <i>dear</i> world."})
        self.assertEqual(src["ch02"], {"p001": "Two", "p002": "Bye."})
        self.translate({"Hello <i>dear</i> world.": "Вітаю, <i>дарагі</i> свет."})
        c1 = self.patch()["OPS/c1.xhtml"]
        self.assertIn("<h1>One</h1><p>Вітаю, <i>дарагі</i> свет.</p>", c1)
        self.assertEqual(self.result["strings"], 1)

    def test_attributes_stay_in_the_book(self):
        self.book({"c1.xhtml": '<p class="x">See <a class="r" href="c2.xhtml">the <b>next</b></a> part.</p>',
                   "c2.xhtml": "<p>End.</p>"}, nav=None)
        self.assertEqual(self.extract()["ch01"]["p001"], "See <a1>the <b>next</b></a1> part.")
        self.translate({"See <a1>the <b>next</b></a1> part.": "Глядзі <a1><b>наступную</b></a1> частку."})
        self.assertIn('<p class="x">Глядзі <a class="r" href="c2.xhtml"><b>наступную</b></a> частку.</p>',
                      self.patch()["OPS/c1.xhtml"])

    def test_text_beside_a_block(self):
        self.book({"c1.xhtml": "<ul><li>Outer <b>one</b><ol><li>Inner</li></ol>tail</li></ul>Loose"}, nav=None)
        self.assertEqual(list(self.extract()["ch01"].values()), ["Outer <b>one</b>", "Inner", "tail", "Loose"])
        self.translate(lambda s: s.replace("Outer", "Знешні").replace("Loose", "Асобна"))
        self.assertIn("<ul><li>Знешні <b>one</b><ol><li>Inner</li></ol>tail</li></ul>Асобна</body>",
                      self.patch()["OPS/c1.xhtml"])

    def test_wrapper_of_a_whole_paragraph_is_not_shown(self):
        self.book({"c1.xhtml": '<p><span class="a"><span class="b">All of it.</span></span></p>'}, nav=None)
        self.assertEqual(self.extract()["ch01"]["p001"], "All of it.")
        self.translate({"All of it.": "Усё."})
        self.assertIn('<p><span class="a"><span class="b">Усё.</span></span></p>', self.patch()["OPS/c1.xhtml"])

    def test_page_anchor_inside_a_word(self):
        anchor = '<span class="n"><a id="p7"></a></span>'
        self.book({"c1.xhtml": f"<p>Some wo{anchor}rd.</p>"}, nav=None)
        self.assertEqual(self.extract()["ch01"]["p001"], "Some word.")
        self.translate({"Some word.": "Слова."})
        self.assertIn(f"<p>{anchor}Слова.</p>", self.patch()["OPS/c1.xhtml"])

    def test_signs_of_markup_in_text(self):
        self.book({"c1.xhtml": "<p>Tom &amp; Co&nbsp;&lt;i&gt; 1 &lt; 2<!-- note --> <![CDATA[a<b]]></p>"}, nav=None)
        text = self.extract()["ch01"]["p001"]
        self.assertEqual(text, "Tom & Co\u00a0&lt;i> 1 &lt; 2 a&lt;b")
        self.translate(lambda s: s.replace("Tom", "Том"))
        self.assertIn("<p>Том &amp; Co\u00a0&lt;i&gt; 1 &lt; 2 a&lt;b</p>", self.patch()["OPS/c1.xhtml"])

    def test_preformatted_lines_stay(self):
        self.book({"c1.xhtml": "<pre>a line\n  next line</pre>"}, nav=None)
        self.assertEqual(self.extract()["ch01"]["p001"], "a line\n  next line")

    def test_pictures_and_formulas_are_not_opened(self):
        page = '<p>[5]</p><div><svg><title>Map</title><path/></svg></div><p><math x="1"><mi>E</mi></math></p><p>Text <svg><text>Sea</text></svg></p>'
        self.book({"c1.xhtml": page.replace("<p>[5]", '<p class="pn">[5]'), "c2.xhtml": '<p class="pn">[6]</p><svg><path/></svg>'},
                  {"drop": ["pn"]})
        self.assertEqual(self.extract()["ch01"], {"p001": "Text <x1/>"})
        for x in ("Map", "Sea"):
            self.assertIn(x, self.log)
        out = self.patch()
        self.assertIn("<title>Map</title>", out["OPS/c1.xhtml"])
        self.assertIn("<path/>", out["OPS/c2.xhtml"])           # старонка з адным малюнкам не выкідаецца

    def test_formula_in_a_list_item(self):
        self.book({"c1.xhtml": "<ul><li>Let <math><mi>x</mi></math> be:<ol><li>a one</li></ol></li></ul>"}, nav=None)
        self.assertEqual(list(self.extract()["ch01"].values()), ["Let <x1/> be:", "a one"])

    def test_language_inside_a_paragraph(self):
        self.book({"c1.xhtml": '<p>He said <span lang="en" class="q">hello</span> and <span lang="fr">oui</span>.</p>'})
        self.extract()
        self.translate({"He said <span1>hello</span1> and <span2>oui</span2>.": "Сказаў <span1>гэй</span1> і <span2>oui</span2>."})
        self.assertIn('<span lang="be" class="q">гэй</span> і <span lang="fr">oui</span>', self.patch()["OPS/c1.xhtml"])

    def test_shown_entity_stays(self):
        self.book({"c1.xhtml": "<p>Write &amp;lt; for a &lt; b.</p>"})
        row, = self.extract()["ch01"].values()
        self.assertEqual(row, "Write &amp;lt; for a &lt; b.")
        self.translate(lambda s: s.replace("Write", "Пішы"))
        self.assertIn("<p>Пішы &amp;lt; for a &lt; b.</p>", self.patch()["OPS/c1.xhtml"])

    def test_note_or_tag_in_the_wrong_place(self):
        self.book({"c1.xhtml": '<p><img src="a.png" alt="Tree"/></p><p>A <a href="c2.xhtml">link</a>.</p><a href="c2.xhtml"><h3>Whole</h3></a>', "c2.xhtml": "<h1>Two</h1>"})
        for text, bel, message in (("Tree", "Дрэва[^яно^]", "ch01/p001.alt1"), ("Whole", "Уся[^яна^]", "увесь радок"),
                                   ("A <a1>link</a1>.", "Тут <a1>спасылка[^яна^]</a1>.", "зноска ўнутры спасылкі")):
            self.extract()
            self.translate({text: bel})
            with self.assertRaisesRegex(SystemExit, message):
                self.patch()
            self.translate({text: "" })

    def test_text_not_taken_is_named(self):
        self.book({"c1.xhtml": "<p>Text</p><p>* * *</p><svg xmlns='http://www.w3.org/2000/svg'><text>Map</text></svg>"},
                  nav=None)
        self.extract()
        self.assertIn("* * *", self.log)
        self.assertIn("Map", self.log)

    def test_broken_markup_in_translation_stops_the_build(self):
        self.book({"c1.xhtml": '<p>A <i>b</i> <a href="c1.xhtml">c</a>.</p><p>Fine.</p>'}, nav=None)
        self.extract()
        for bad in ("А <i>б <a2>в</a2>.", "А <i>б</i> в.", "А <i>б</i> <a1>в</a1> <a1>в</a1>.",
                    "А <i>б</i> <a1>в</a1> <script>x</script>."):
            with self.subTest(bad):
                self.translate({"A <i>b</i> <a1>c</a1>.": bad})
                with self.assertRaisesRegex(SystemExit, "ch01/p001"):
                    self.patch()

    def test_changed_original_is_not_overwritten(self):
        self.book()
        self.extract()
        self.translate({"Bye.": "Бывай."})
        write_epub(os.path.join(self.folder, "orig.epub"),
                   {**self.PAGES, "c2.xhtml": "<h1>Two</h1><p>See you.</p>"})
        self.assertIn("<p>See you.</p>", self.patch()["OPS/c2.xhtml"])
        self.assertEqual(self.result["stale"], 1)


class KeysTest(BookCase):
    def test_new_paragraph_leaves_finished_translation_alone(self):
        pages = {"c1.xhtml": "<h1>One</h1>" + "".join(f"<p>Line {c}.</p>" for c in "abcdef"), "c2.xhtml": "<p>End.</p>"}
        self.book(pages)
        self.extract()
        self.translate(lambda s: "Бел " + s)
        write_epub(os.path.join(self.folder, "orig.epub"),
                   {**pages, "c1.xhtml": pages["c1.xhtml"].replace("<h1>One</h1>", "<h1>One</h1><p>New.</p>")})
        out = self.patch()                                     # яшчэ да extract
        self.assertEqual(self.result["stale"], 0)
        self.assertIn("<p>New.</p><p>Бел Line a.</p>", out["OPS/c1.xhtml"])
        src = self.extract()
        self.assertNotIn("састарэла", self.log)
        self.assertEqual(src["ch01"]["p001+1"], "New.")
        self.assertEqual([k for k in src["ch01"]][:3], ["p001", "p001+1", "p002"])

    def test_edited_paragraph_next_to_a_new_one_is_not_lost(self):
        self.book({"c1.xhtml": "<p>Aaa</p><p>Bbb</p><p>Ccc</p>"}, nav=None)
        self.extract()
        self.translate({"Bbb": "Пер"})
        write_epub(os.path.join(self.folder, "orig.epub"), {"c1.xhtml": "<p>Aaa</p><p>Bbb fixed</p><p>New</p><p>Ccc</p>"}, nav=None)
        self.extract()
        self.assertIn("Пер", " ".join(r["note"] for r in tables.load_all(self.loc)["ch01"]))

    def test_edited_paragraph_becomes_stale(self):
        self.book()
        self.extract()
        self.translate(lambda s: "Бел " + s)
        write_epub(os.path.join(self.folder, "orig.epub"), {**self.PAGES, "c2.xhtml": "<h1>Two</h1><p>Bye, all.</p>"})
        self.assertEqual(self.extract()["ch02"], {"p001": "Two", "p002": "Bye, all."})
        self.assertEqual(tables.load_repo(self.loc)["ch02"][1]["note"], "stale: Бел Bye.")

    def test_a_hundred_chapters_in_order(self):
        pages = {f"c{i}.xhtml": f"<h1>T{i}</h1><p>x{i} a</p>" for i in range(1, 121)}
        self.book(pages, nav=None)
        self.extract()
        self.translate(lambda s: "Б" + s)
        self.extract()
        self.assertNotIn("састарэла", self.log)

    def test_title_under_chapter_number_is_one_chapter(self):
        self.book({"c1.xhtml": "<h2>Chapter I</h2><h2>The Road</h2><p>Text a.</p><h2>Chapter II</h2><p>Text b.</p>"},
                  nav=None)
        src = self.extract()
        self.assertEqual(list(src["ch01"].values()), ["Chapter I", "The Road", "Text a."])
        self.assertEqual(list(src["ch02"].values()), ["Chapter II", "Text b."])


class ReadyBookTest(BookCase):
    """Тое, што робіць файл беларускай кнігай."""

    def test_contents_follow_the_headings(self):
        self.book()
        src = self.extract()
        self.assertEqual(src["toc"], {"t001": "Contents", "t002": "Second part"})   # One — ужо загаловак
        self.translate({"One": "Раздзел адзін", "Second part": "Другая частка", "Contents": "Змест"})
        out = self.patch()
        for f in ("OPS/nav.xhtml", "OPS/toc.ncx"):
            self.assertIn("Раздзел адзін", out[f])
            self.assertIn("Другая частка", out[f])
        self.assertIn('<h2>Змест</h2><ol><li><a href="c1.xhtml">', out["OPS/nav.xhtml"])

    def test_translators_note(self):
        self.book({"c1.xhtml": "<h1>One</h1><p>Eat <i>matzo</i>.</p>", "c2.xhtml": "<p>End.</p>"})
        self.extract()
        self.translate({"Eat <i>matzo</i>.": "Еш <i>мацу</i>[^Праснак & <i>хлеб</i>.^].",
                        "One": "Адзін[^Лік.^]"})
        out = self.patch()
        self.assertIn('<i>мацу</i><sup><a xmlns:epub="http://www.idpf.org/2007/ops" epub:type="noteref" '
                      'id="belloc-ref2" href="belloc-notes.xhtml#belloc-note2">2</a></sup>.', out["OPS/c1.xhtml"])
        self.assertIn('<p id="belloc-note2">2. Праснак &amp; <i>хлеб</i>. <a href="c1.xhtml#belloc-ref2">↩</a></p>',
                      out["OPS/belloc-notes.xhtml"])
        self.assertIn("Адзін</a>", out["OPS/nav.xhtml"])                       # у змесце зноскі няма
        self.assertTrue(out["OPS/content.opf"].index("belloc-notes") > 0)

    def test_about_page_and_metadata(self):
        self.book()
        self.extract()
        out = self.patch()
        about, opf = out["OPS/belloc-about.xhtml"], out["OPS/content.opf"]
        for x in ("<h1>Кніга</h1>", "А. Пісьменнік", "Арыгінал: A. Writer, Orig", "чалавекам цалкам не вычытаны",
                  "Нейрапераклад: мадэль"):
            self.assertIn(x, about)
        for x in (">Кніга</dc:title>", ">А. Пісьменнік</dc:creator>", ">be</dc:language>", ">Нейрапераклад: мадэль</"):
            self.assertIn(x, opf)
        for x in ("Orig House", "orig-id", "A. Writer", ">en<"):
            self.assertNotIn(x, opf + out["OPS/toc.ncx"])
        self.assertLess(opf.index('idref="belloc-about"'), opf.index('idref="c1"'))
        self.assertIn('xml:lang="be" lang="be"><head><title>Кніга</title>', out["OPS/c1.xhtml"])
        uid, = re.findall(r"urn:uuid:[0-9a-f-]+", opf)
        self.assertIn(uid, out["OPS/toc.ncx"])

    def test_human_translation_is_not_called_neural(self):
        self.book(credits="Пераклад: Янка Перакладчык")
        self.extract()
        self.assertNotIn("Нейра", self.patch()["OPS/belloc-about.xhtml"])

    def test_dropped_parts_leave_no_trace(self):
        nav = NAV.replace("</ol>", '<li><a href="c2.xhtml#lic">License</a></li><li><a href="lic.xhtml">Terms</a></li></ol>')
        self.book({"c1.xhtml": '<h1>One</h1><p>Some <span class="pn" id="p5">[5]</span>text.</p>'
                               '<p>Other <span class="pn" id="p6">[6]</span>text.</p>',
                   "c2.xhtml": '<h1>Two</h1><p>Bye.</p><section class="lic" id="lic"><h2>License</h2><p>Terms here</p></section>',
                   "lic.xhtml": '<div class="lic"><p>More terms</p></div>'},
                  {"drop": ["pn", "lic"]}, nav=nav)
        src = self.extract()
        self.assertEqual(list(src["ch01"].values()), ["One", "Some text.", "Other text."])
        self.translate({"Some text.": "Нейкі тэкст."})
        out = self.patch()
        self.assertNotIn("OPS/lic.xhtml", out)
        for f, text in out.items():
            for x in ("License", "Terms", "terms", "lic.xhtml", "[5]", "[6]"):
                self.assertNotIn(x, text, f)
        self.assertIn('<p><span id="p5"></span>Нейкі тэкст.</p>', out["OPS/c1.xhtml"])
        self.assertIn('<p>Other <span id="p6"></span>text.</p>', out["OPS/c1.xhtml"])

    def test_order_of_contents_has_no_gaps(self):
        self.book({"c1.xhtml": '<p class="lic">Terms</p>', "c2.xhtml": "<h1>Two</h1>"}, {"drop": ["lic"]})
        self.extract()
        ncx = self.patch()["OPS/toc.ncx"]
        self.assertNotIn('id="n1"', ncx)
        self.assertIn('id="n2" playOrder="1"', ncx)

    def test_contents_stay_whole_without_dropped_parts(self):
        nav = ('<nav epub:type="toc"><ol><li><a href="c1.xhtml">Terms</a><ol><li><a href="c2.xhtml">Two</a></li></ol></li></ol></nav>'
               '<nav epub:type="landmarks"><h2>Guide</h2><ol><li><a href="c1.xhtml">Terms</a></li></ol></nav>')
        self.book({"c1.xhtml": '<p class="lic">Terms</p>', "c2.xhtml": "<h1>Two</h1>"}, {"drop": ["lic"]}, nav=nav)
        self.extract()
        nav = self.patch()["OPS/nav.xhtml"]
        self.assertNotIn("landmarks", nav)                      # пусты спіс — памылка EPUB
        self.assertNotIn("c1.xhtml", nav)                       # раздзел з жывымі пунктамі вядзе ў першы з іх
        self.assertEqual(nav.count('href="c2.xhtml"'), 2)

    def test_link_in_text_to_a_dropped_page(self):
        self.book({"c1.xhtml": '<p>See <a href="lic.xhtml">licence</a>, <a href="c2.xhtml">two</a>.</p><p>And <a href="lic.xhtml">it</a>.</p>',
                   "c2.xhtml": "<h1>Two</h1>", "lic.xhtml": "<p>No class here</p>"}, {"drop": ["lic.xhtml"]})
        self.extract()
        self.translate({"See <a1>licence</a1>, <a2>two</a2>.": "Гл. <a1>умовы</a1>, <a2>два</a2>."})
        out = self.patch()
        self.assertNotIn("OPS/lic.xhtml", out)
        self.assertIn('Гл. <a>умовы</a>, <a href="c2.xhtml">два</a>.</p><p>And <a>it</a>.', out["OPS/c1.xhtml"])

    def test_contents_follow_their_own_chapter(self):
        nav = NAV.replace("Second part", "One")
        self.book({"c1.xhtml": "<h1>One</h1><p>A.</p>", "c2.xhtml": "<h1>One</h1><p>B.</p>"}, nav=nav)
        self.extract()
        for t, bel in (("ch01", "Адзін"), ("ch02", "Адна")):
            rows = tables.load_all(self.loc)[t]
            rows[0]["bel"] = bel
            tables.save(self.loc, t, rows)
        nav = self.patch()["OPS/nav.xhtml"]
        self.assertIn('"c1.xhtml">Адзін<', nav)
        self.assertIn('"c2.xhtml">Адна<', nav)

    def test_cover_with_a_name_stays_first(self):
        nav = NAV.replace("One", "Cover")
        self.book({"c1.xhtml": '<div><img src="a.png" alt="Cover"/></div>', "c2.xhtml": "<h1>Two</h1>"}, nav=nav)
        src = self.extract()
        self.assertIn("Cover", src["toc"].values())             # апісанне малюнка — не загаловак
        self.assertRegex(self.patch()["OPS/content.opf"], r'idref="c1"/><itemref idref="belloc-about"')

    def test_contents_take_the_heading_not_the_printed_contents(self):
        self.book({"c1.xhtml": "<p>One</p><h1>One</h1><p>A.</p>"}, nav='<nav epub:type="toc"><ol><li><a href="c1.xhtml">One</a></li></ol></nav>')
        self.extract()
        rows = tables.load_all(self.loc)
        for t in rows:
            for r in rows[t]:
                r["bel"] = {"p001": "З друку", "p002": "Адзін"}.get(r["key"], "") if t == "ch01" else "Загаловак"
            tables.save(self.loc, t, rows[t])
        self.assertIn(">Загаловак<", self.patch()["OPS/nav.xhtml"])

    def test_page_number_that_is_a_block_keeps_its_place(self):
        nav = NAV.replace("c1.xhtml", "c1.xhtml#p5")
        self.book({"c1.xhtml": '<p class="pn" id="p5">5</p><h1>One</h1><p>See <a href="c1.xhtml#p5">here</a>.</p>',
                   "c2.xhtml": "<h1>Two</h1>"}, {"drop": ["pn"]}, nav=nav)
        self.extract()
        out = self.patch()
        self.assertIn('<p class="pn" id="p5"></p>', out["OPS/c1.xhtml"])
        self.assertIn('href="c1.xhtml#p5">here', out["OPS/c1.xhtml"])
        self.assertIn('c1.xhtml#p5">One', out["OPS/nav.xhtml"])

    def test_program_that_made_the_original_is_not_named(self):
        page = PAGE.replace("</head>", '<meta name="generator" content="Maker"/></head>') % "<h1>One</h1>"
        self.book({"c1.xhtml": page, "c2.xhtml": page}, raw=True)
        self.extract()
        self.assertNotIn("Maker", self.patch()["OPS/c1.xhtml"])

    def test_no_list_of_paper_pages(self):
        pages = '<nav epub:type="landmarks"><ol><li><a href="c1.xhtml">[Pg 5]</a></li></ol></nav>'
        numbers = '<nav epub:type="toc"><ol><li><a href="c1.xhtml">I</a></li><li><a href="c2.xhtml">II</a></li></ol></nav>'
        self.book(nav=numbers + pages)
        self.assertEqual(self.extract()["toc"], {"t001": "I", "t002": "II", "t003": "Second part"})
        nav = self.patch()["OPS/nav.xhtml"]
        self.assertNotIn("Pg", nav)
        self.assertIn(">II<", nav)

    def test_picture_description(self):
        self.book({"c1.xhtml": '<p>See <img src="a.png" alt="A cat &amp; dog"/> it.</p><div><img alt="Tree" src="b.png"/></div>'},
                  nav=None)
        src = self.extract()["ch01"]
        self.assertEqual(src, {"p001": "See <x1/> it.", "p001.alt1": "A cat & dog", "p002.alt1": "Tree"})
        self.translate({"See <x1/> it.": "Глядзі <x1/>.", "A cat & dog": 'Кот & «пёс»', "Tree": "Дрэва"})
        c1 = self.patch()["OPS/c1.xhtml"]
        self.assertIn('Глядзі <img src="a.png" alt="Кот &amp; «пёс»"/>.', c1)
        self.assertIn('<img alt="Дрэва" src="b.png"/>', c1)

    def test_own_cover(self):
        item = '<item id="cov" href="cov.png" media-type="image/png" properties="cover-image"/>'
        self.book(section={"cover": "cover.png"}, extra=[("cov.png", b"old", item)])
        with open(self.loc.path("cover.png"), "wb") as f:
            f.write(b"new")
        self.extract()
        self.patch()
        with zipfile.ZipFile(self.out) as z:
            self.assertEqual(z.read("OPS/cov.png"), b"new")
        self.loc.raw["book"]["cover"] = "cover.jpg"
        with self.assertRaisesRegex(SystemExit, "image/png"):
            self.patch()

    def test_same_file_every_time(self):
        self.book()
        self.extract()
        self.patch()
        with open(self.out, "rb") as f:
            first = f.read()
        self.patch()
        with open(self.out, "rb") as f:
            self.assertEqual(f.read(), first)

    def test_epub2_with_names_from_dtd(self):
        page = ('<?xml version="1.0" encoding="iso-8859-1"?><!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.1//EN" '
                '"http://www.w3.org/TR/xhtml11/DTD/xhtml11.dtd"><html xmlns="http://www.w3.org/1999/xhtml" dir="rtl">'
                '<head><title>x</title></head><body><p>Caf\u00e9&nbsp;one.</p><p>Tail &mdash; \u00e9.</p></body></html>')
        self.book({"c1.xhtml": page.encode("latin-1")}, nav=None, version="2.0", raw=True)
        self.assertEqual(self.extract()["ch01"], {"p001": "Café\u00a0one.", "p002": "Tail — é."})
        self.translate({"Café\u00a0one.": "Кавярня."})
        c1 = self.patch()["OPS/c1.xhtml"]
        self.assertIn("<p>Кавярня.</p><p>Tail &mdash; é.</p>", c1)
        self.assertNotIn("rtl", c1)

    def test_into_the_book_folder_and_back(self):
        self.book()
        self.extract()
        with redirect_stdout(io.StringIO()):
            base.patch(self.loc, book)
            p = base.build_payload(self.loc, book)
            self.assertTrue(book.installed(self.loc.game_dir, p))
            base.restore(self.loc, book)
        self.assertEqual(os.listdir(self.folder), ["orig.epub"])


class RefusalTest(BookCase):
    """Памылка мусіць казаць, што рабіць."""

    def refused(self, message):
        with self.assertRaisesRegex(SystemExit, message):
            self.extract()

    def test_path_outside_the_folder(self):
        self.book(section={"file": "../other.epub"})
        self.refused("па-за папкай|недапушчальны")

    def test_broken_page_is_named(self):
        self.book({"c1.xhtml": "<p>Open <b>tag</p>"}, nav=None)
        self.refused("c1.xhtml: бітая разметка")

    def test_locked_book(self):
        self.book(nav=None)
        lock = ('<encryption xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><EncryptedData><CipherData>'
                '<CipherReference URI="OPS/c1.xhtml"/></CipherData></EncryptedData></encryption>')
        with zipfile.ZipFile(os.path.join(self.folder, "orig.epub"), "a") as z:
            z.writestr("META-INF/encryption.xml", lock)
        self.refused("DRM")

    def test_not_an_epub_and_no_file(self):
        self.book(name=None)
        self.refused("няма арыгінала")
        with open(os.path.join(self.folder, "orig.epub"), "w") as f:
            f.write("<html>")
        self.refused("не EPUB")

    def test_formats_we_do_not_read(self):
        for name, message in (("a.pdf", "docs/new-book.md"), ("a.mobi", "Calibre"), ("a.xyz", "Markdown")):
            with self.subTest(name):
                self.book(name=None, section={"file": name})
                self.refused(message)

    def test_without_pandoc(self):
        self.book(name=None, section={"file": "a.docx"})
        with open(os.path.join(self.folder, "a.docx"), "w") as f:
            f.write("x")
        with mock.patch.dict(os.environ, PATH=""):
            self.refused("патрэбны Pandoc")


@unittest.skipUnless(shutil.which("pandoc"), "няма Pandoc")
class FormatsTest(BookCase):
    TEXT = """# One

Hello *dear* world.

- item

# Two

Bye.
"""

    def make(self, name):
        self.book(name=None, section={"file": name})
        path = os.path.join(self.folder, name)
        if name.endswith((".md", ".txt")):
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.TEXT)
        else:
            subprocess.run(["pandoc", "-s", "-f", "markdown", "-o", path], input=self.TEXT.encode(), check=True,
                           stderr=subprocess.DEVNULL)

    def test_formats(self):
        def hello(src):
            return next(x for x in src if x.startswith("Hello"))
        for name in ("a.docx", "a.odt", "a.fb2", "a.html", "a.md"):
            with self.subTest(name):
                shutil.rmtree(os.path.join(self.tmp, "books"), ignore_errors=True)
                self.make(name)
                src = [v for t, rows in self.extract().items() for v in rows.values()]
                self.assertEqual([x.replace("•\u00a0", "") for x in src],         # у FB2 спісаў няма
                                 ["One", hello(src), "item", "Two", "Bye."])
                self.translate({"Bye.": "Бывай."})
                self.assertTrue(any("Бывай." in t for t in self.patch().values()))
                self.assertEqual(xhtml.plain(hello(src)), "Hello dear world.")
                shutil.rmtree(os.path.join(self.tmp, "out"))

    def test_plain_text_keeps_every_sign(self):
        self.TEXT = "# One\r\n\r\n1894. was *a* year\r\n   of $5 and [@x].\r\n\r\n# Two\n\nBye."
        self.make("a.txt")
        text = [v for rows in self.extract().values() for v in rows.values()]
        self.assertIn("1894. was *a* year of $5 and [@x].", text)
        self.assertIn("Two", text)

    def test_heading_line_in_plain_text(self):
        self.assertIn("<h1>One</h1>\n<p>It was dark.</p>", convert.txt_to_html("# One\nIt was\ndark."))

    def test_what_pandoc_could_not_take(self):
        self.book(name=None, section={"file": "k.md"})
        path = os.path.join(self.folder, "k.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# One\n\nSee ![Map](no.png) \\lost{words}.\n")
        src = self.extract()
        self.assertIn("no.png", self.log)
        self.assertIn("words", " ".join(src["ch01"].values()))
        with open(path, "a", encoding="utf-8") as f:
            f.write("\nMore.\n")
        with self.assertRaisesRegex(SystemExit, "extract"):
            self.patch()

    def test_converted_once(self):
        self.make("a.md")
        self.extract()
        self.translate({"Bye.": "Бывай."})
        ready = os.path.join(self.folder, "a.md.epub")
        before = os.stat(ready).st_mtime_ns
        self.extract()
        with mock.patch.dict(os.environ, PATH=""):          # patch Pandoc не кліча
            self.patch()
        self.assertEqual(os.stat(ready).st_mtime_ns, before)
        with open(os.path.join(self.folder, "a.md"), "a") as f:
            f.write("\nMore.\n")
        self.assertIn("More.", str(self.extract()))
        self.assertNotIn("састарэла", self.log)


if __name__ == "__main__":
    unittest.main()
