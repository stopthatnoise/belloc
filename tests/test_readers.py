"""Чытальнікі дакументаў: HTML, EPUB, DOCX, Markdown, TXT, PDF.

Усе ўзоры ствараюцца ў тэстах; PDF — праз Typst (extra `books`).

    python -X utf8 -m unittest discover -s tests
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import documents  # noqa: E402
from belloc.documents import readers  # noqa: E402
from belloc.documents.readers.html import parse_html  # noqa: E402

HAS_PDF = all(importlib.util.find_spec(m) for m in ("pdfminer", "pypdf", "typst"))


class TempDir(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.dir)

    def path(self, name):
        return os.path.join(self.dir, name)


class BidiTest(unittest.TestCase):
    def test_hebrew_line(self):
        # радок, сабраны па x злева направа: словы і літары ў адваротным парадку
        self.assertEqual(readers.visual_to_logical("ילטומ יתריע"), "עירתי מוטלי")

    def test_numbers_and_brackets(self):
        # OCR запісвае дужку такой, якой яна надрукавана: «(» злева ад 1927
        self.assertEqual(readers.visual_to_logical("(1927) הנש"), "שנה (1927)")
        self.assertEqual(readers.visual_to_logical("Minsk ךרד"), "דרך Minsk")

    def test_is_rtl(self):
        self.assertTrue(readers.is_rtl("שנה 1927"))
        self.assertFalse(readers.is_rtl("Year 1927"))

    def test_join_lines(self):
        self.assertEqual(readers.join_lines(["A long sen-", "tence here."]), "A long sentence here.")
        self.assertEqual(readers.join_lines(["Minsk-", "Pinsk"]), "Minsk- Pinsk")


class HtmlTest(unittest.TestCase):
    HTML = """<html><head><title>Test book</title><style>p{}</style></head><body>
    <nav><p>Menu</p></nav>
    <h1 id="c1">Chapter one</h1>
    <p>A <i>quiet</i> town by the river.<a epub:type="noteref" href="#n1">1</a></p>
    <blockquote><p>An old saying.</p></blockquote>
    <ul><li>First</li><li>Second</li></ul>
    <p>See <a href="#c1">1</a> above.</p>
    <table><tr><th>Year</th><th>Event</th></tr><tr><td>1900</td><td>Fair</td></tr></table>
    <img src="mill.png" alt="A wooden mill">
    <aside epub:type="footnote" id="n1"><p>1. Near the mill. <a href="#r1">↩</a></p></aside>
    <aside epub:type="footnote" id="n2"><p>An orphan note.</p></aside>
    </body></html>"""

    def setUp(self):
        self.src = parse_html(self.HTML, "ch1.xhtml", lambda src: b"PNG" if src == "mill.png" else None)
        self.bodies = [b.body for b in self.src.blocks]

    def test_blocks(self):
        self.assertEqual(self.bodies[:6], [
            "# Chapter one", "A *quiet* town by the river.[^n1]", "> An old saying.",
            "- First", "- Second", "See 1 above."])
        self.assertNotIn("Menu", " ".join(self.bodies))
        self.assertEqual(self.src.meta["title"], "Test book")

    def test_anchor(self):
        self.assertEqual(self.src.blocks[0].anchor, "ch1.xhtml#c1")

    def test_note_attached_and_cleaned(self):
        note = self.src.blocks[1].notes[0]
        self.assertEqual((note.label, note.text), ("n1", "Near the mill."))

    def test_orphan_note_is_own_block(self):
        last = self.src.blocks[-1]
        self.assertEqual((last.body, last.notes[0].text), ("", "An orphan note."))

    def test_table_and_image(self):
        self.assertIn("| Year | Event |\n|---|---|\n| 1900 | Fair |", self.bodies)
        self.assertIn("![A wooden mill](images/mill.png)", self.bodies)
        self.assertEqual(self.src.images, {"mill.png": b"PNG"})

    def test_blocks_parse_back(self):
        readers.renumber(self.src.blocks)
        again = documents.parse(documents.dump(self.src.blocks))
        self.assertEqual([b.body for b in again], self.bodies)


class EpubTest(TempDir):
    def make(self):
        path = self.path("book.epub")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("mimetype", "application/epub+zip")
            z.writestr("META-INF/container.xml", """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles></container>""")
            z.writestr("OEBPS/content.opf", """<?xml version="1.0"?>
<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:title>Test</dc:title><dc:creator>A. Author</dc:creator><dc:language>en</dc:language></metadata>
<manifest><item id="a" href="text/ch1.xhtml" media-type="application/xhtml+xml"/>
<item id="b" href="text/notes.xhtml" media-type="application/xhtml+xml"/>
<item id="i" href="img/pic.png" media-type="image/png"/></manifest>
<spine><itemref idref="a"/><itemref idref="b"/></spine></package>""")
            z.writestr("OEBPS/text/ch1.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<h1>One</h1><p>Text.<a epub:type="noteref" href="notes.xhtml#fn1">1</a></p>
<img src="../img/pic.png" alt="A picture of a horse"/></body></html>""")
            z.writestr("OEBPS/text/notes.xhtml", """<html xmlns="http://www.w3.org/1999/xhtml"><body>
<aside epub:type="endnote" id="fn1"><p>A note from another file.</p></aside></body></html>""")
            z.writestr("OEBPS/img/pic.png", b"PNGDATA")
        return path

    def test_read(self):
        src = readers.read(self.make())
        self.assertEqual(src.meta, {"title": "Test", "author": "A. Author", "language": "en"})
        self.assertEqual([b.body for b in src.blocks],
                         ["# One", "Text.[^notes-fn1]", "![A picture of a horse](images/pic.png)"])
        self.assertEqual(src.blocks[1].notes[0].text, "A note from another file.")
        self.assertEqual(src.images, {"pic.png": b"PNGDATA"})
        self.assertEqual([b.id for b in src.blocks], ["p1", "p2", "p3"])


class DocxTest(TempDir):
    def make(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        path = self.path("doc.docx")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/styles.xml", f"""<w:styles {W}>
<w:style w:styleId="Zagolovok1"><w:name w:val="heading 1"/></w:style></w:styles>""")
            z.writestr("word/document.xml", f"""<w:document {W}><w:body>
<w:p><w:pPr><w:pStyle w:val="Zagolovok1"/></w:pPr><w:r><w:t>Title here</w:t></w:r></w:p>
<w:p><w:r><w:t xml:space="preserve">Plain </w:t></w:r><w:r><w:rPr><w:i/></w:rPr><w:t>slanted</w:t></w:r>
<w:r><w:rPr><w:i/></w:rPr><w:t xml:space="preserve"> words</w:t></w:r><w:r><w:t>.</w:t></w:r>
<w:r><w:footnoteReference w:id="2"/></w:r></w:p>
<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/></w:numPr></w:pPr><w:r><w:t>Item</w:t></w:r></w:p>
<w:tbl><w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
</w:body></w:document>""")
            z.writestr("word/footnotes.xml", f"""<w:footnotes {W}>
<w:footnote w:type="separator" w:id="0"><w:p><w:r><w:t>---</w:t></w:r></w:p></w:footnote>
<w:footnote w:id="2"><w:p><w:r><w:t>The footnote.</w:t></w:r></w:p></w:footnote></w:footnotes>""")
        return path

    def test_read(self):
        src = readers.read(self.make())
        self.assertEqual([b.body for b in src.blocks],
                         ["# Title here", "Plain *slanted words*.[^f2]", "- Item", "| a | b |\n|---|---|"])
        self.assertEqual(src.blocks[1].notes[0].text, "The footnote.")


class TextTest(TempDir):
    def test_txt(self):
        with open(self.path("a.txt"), "w", encoding="utf-8") as f:
            f.write("First line\nof a paragraph.\n\n\nSecond.\n")
        src = readers.read(self.path("a.txt"))
        self.assertEqual([b.body for b in src.blocks], ["First line of a paragraph.", "Second."])

    def test_markdown(self):
        with open(self.path("a.md"), "w", encoding="utf-8") as f:
            f.write("---\ntitle: Test\nlang: en\n---\n\n# Head\n\nText.[^x]\n\n```\ncode\n\nmore\n```\n\n"
                    "[^x]: A note.\n\n    Its second paragraph.\n")
        src = readers.read(self.path("a.md"))
        self.assertEqual(src.meta, {"title": "Test", "language": "en"})
        self.assertEqual([b.body for b in src.blocks], ["# Head", "Text.[^x]", "```\ncode\n\nmore\n```"])
        self.assertEqual(src.blocks[1].notes[0].text, "A note.\n\nIts second paragraph.")

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            readers.read(self.path("a.odt"))


class ReviewCasesTest(TempDir):
    def test_ltr_run_of_several_words(self):
        self.assertEqual(readers.visual_to_logical("New York ךרד"), "דרך New York")
        self.assertEqual(readers.visual_to_logical("5 May 1927 םויב"), "ביום 5 May 1927")

    def test_markdown_consecutive_definitions(self):
        with open(self.path("a.md"), "w", encoding="utf-8") as f:
            f.write("A[^1] B[^2]\n\n[^1]: one\n[^2]: two\nwrapped\n")
        src = readers.read(self.path("a.md"))
        self.assertEqual([(n.label, n.text) for n in src.blocks[0].notes],
                         [("1", "one"), ("2", "two\nwrapped")])
        self.assertEqual(len(src.blocks), 1)

    def test_html_text_after_blocks_gets_own_kind(self):
        bodies = [b.body for b in parse_html(
            "<h1>Ch</h1><blockquote>Old saying</blockquote><ul><li>x</li></ul>tail").blocks]
        self.assertEqual(bodies, ["# Ch", "> Old saying", "- x", "tail"])

    def test_html_blocks_inside_cells_and_items(self):
        bodies = [b.body for b in parse_html(
            "<table><tr><td><p>1900</p></td><td><p>Fair</p></td></tr></table>"
            "<ul><li><p>First</p></li></ul>").blocks]
        self.assertEqual(bodies, ["| 1900 | Fair |\n|---|---|", "- First"])

    def test_aside_without_id_is_text(self):
        bodies = [b.body for b in parse_html("<aside><p>Important sidebar text</p></aside>").blocks]
        self.assertEqual(bodies, ["Important sidebar text"])

    def make_epub(self, chapters):
        path = self.path("b.epub")
        items = "".join(f'<item id="c{i}" href="{href}" media-type="application/xhtml+xml"/>'
                        for i, (href, _, _) in enumerate(chapters))
        spine = "".join(f'<itemref idref="c{i}"/>' for i in range(len(chapters)))
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("META-INF/container.xml", '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
                       '<rootfiles><rootfile full-path="content.opf"/></rootfiles></container>')
            z.writestr("content.opf", f'<package xmlns="http://www.idpf.org/2007/opf"><metadata/>'
                       f'<manifest>{items}</manifest><spine>{spine}</spine></package>')
            for _, name, body in chapters:
                z.writestr(name, f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>')
        return path

    def test_epub_notes_with_same_id_in_each_chapter(self):
        note = '<p>{0}<a epub:type="noteref" href="#fn1">1</a></p><aside epub:type="footnote" id="fn1">{1}</aside>'
        src = readers.read(self.make_epub([
            ("c1.xhtml", "c1.xhtml", note.format("One.", "First note.")),
            ("Chapter%202.xhtml", "Chapter 2.xhtml", note.format("Two.", "Second note."))]))
        self.assertEqual([(b.body, [n.text for n in b.notes]) for b in src.blocks],
                         [("One.[^c1-fn1]", ["First note."]), ("Two.[^Chapter-2-fn1]", ["Second note."])])
        self.assertEqual(documents.problems(src.blocks), [])

    def test_docx_content_controls(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        path = self.path("c.docx")
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("word/document.xml", f"<w:document {W}><w:body><w:sdt><w:sdtContent>"
                       "<w:p><w:r><w:t>Inside a control.</w:t></w:r></w:p>"
                       "</w:sdtContent></w:sdt></w:body></w:document>")
        self.assertEqual([b.body for b in readers.read(path).blocks], ["Inside a control."])


class RunningHeadsTest(unittest.TestCase):
    def test_only_outer_lines(self):
        from belloc.documents.readers.pdf import Line, strip_running

        def page(n):
            return [Line(f"{n} Book title", 0, 100, 950, 9, False), Line("Body text.", 0, 100, 500, 10, False),
                    Line("3 Ibid.", 0, 100, 60, 8, False), Line(str(n), 0, 10, 20, 9, False)]
        pages = {n: page(n) for n in range(1, 5)}
        strip_running(pages, {n: 1000 for n in pages})
        self.assertEqual([ln.text for ln in pages[2]], ["Body text.", "3 Ibid."])


class ScanHeadingsTest(unittest.TestCase):
    """Кегль на скане плыве: кароткі радок або верш з большым кеглем — не загаловак."""

    def test_drift_and_verse(self):
        from belloc.documents.readers.pdf import Line, page_paras
        y = [800]

        def line(text, x0, x1, size, gap=15):
            y[0] -= gap
            return Line(text, x0, x1, y[0], size, False)
        lines = [line("Body " * 12, 0, 300, 10) for _ in range(4)]
        lines += [line("Drifted " * 10, 0, 300, 11.8) for _ in range(3)]
        lines.append(line("end.", 0, 60, 11.8))                  # канец абзаца пасля дрэйфу
        lines += [line("verse line", 80, 220, 11.8) for _ in range(3)]   # верш тым жа кеглем
        lines.append(line("II", 140, 160, 14, gap=30))           # сапраўдны загаловак з прасторай
        lines += [line("Body " * 12, 0, 300, 10) for _ in range(3)]
        heads = [p.text for p in page_paras(1, lines, 10) if p.kind == "heading"]
        self.assertEqual(heads, ["II"])

    @staticmethod
    def heads(lines):
        from belloc.documents.readers.pdf import page_paras
        return [p.text for p in page_paras(1, lines, 10) if p.kind == "heading"]

    @staticmethod
    def make(spec):
        """[(тэкст, x0, x1, кегль, прастора)] → радкі зверху ўніз."""
        from belloc.documents.readers.pdf import Line
        y, out = 800, []
        for text, x0, x1, size, gap in spec:
            y -= gap
            out.append(Line(text, x0, x1, y, size, False))
        return out

    def test_top_of_page_heading_clean_pdf(self):
        body = [("Body " * 12, 0, 300, 10, 15)] * 5
        self.assertEqual(self.heads(self.make([("Section", 120, 180, 12, 0)] + body)), ["Section"])

    def test_two_line_heading(self):
        body = [("Body " * 12, 0, 300, 10, 15)] * 4
        spec = body + [("Long section", 100, 200, 14, 35), ("title here", 110, 190, 14, 17)] + body
        # кожны радок загалоўка — асобны блок (так было і да гэтай праўкі); абодва — загалоўкі
        self.assertEqual(self.heads(self.make(spec)), ["Long section", "title here"])

    def test_drifted_stanza_break_is_not_heading(self):
        body = [("Body " * 12, 0, 300, 10, 15)] * 3
        stanza = [("verse line", 80, 220, 11.8, 15)] * 4
        spec = body + stanza + [("verse line", 80, 220, 11.8, 30)] + stanza
        self.assertEqual(self.heads(self.make(spec)), [])

    def test_new_column_heading(self):
        col = [("Body " * 12, 0, 300, 10, 15)] * 5
        spec = col + [("Right", 120, 180, 12, -100)] + col
        self.assertEqual(self.heads(self.make(spec)), ["Right"])

    def test_large_full_width_title_does_not_raise_reference(self):
        body = [("Body " * 12, 0, 300, 10, 15)] * 5
        # радок на ўсю шырыню загалоўкам не бывае; але і мясцовы кегль ён не падымае
        spec = [("A big title across", 0, 300, 16, 0), ("Subtitle", 110, 190, 13, 25)] + body
        self.assertEqual(self.heads(self.make(spec)), ["Subtitle"])


@unittest.skipUnless(HAS_PDF, "патрэбны extra books: pdfminer.six, pypdf, typst")
class PdfTest(TempDir):
    def make(self):
        import typst
        lorem = "The river ran slowly past the mill and the fields of the little town in summer. " * 3
        src = f"""#set page(width: 150mm, height: 200mm, margin: 20mm,
  header: context [Running head #counter(page).display()])
#set par(first-line-indent: (amount: 2em, all: true), justify: true, spacing: 0.65em)
#set text(size: 10pt)
#text(size: 18pt)[Chapter One]

{lorem}

{lorem} {lorem} {lorem} {lorem} {lorem} {lorem} {lorem} {lorem} {lorem} {lorem} {lorem}

Last paragraph.#footnote[A small note.]
"""
        with open(self.path("a.typ"), "w", encoding="utf-8") as f:
            f.write(src)
        typst.compile(self.path("a.typ"), output=self.path("a.pdf"))
        return self.path("a.pdf")

    def test_read(self):
        src = readers.read(self.make())
        bodies = [b.body for b in src.blocks]
        self.assertEqual(bodies[0], "# Chapter One")
        self.assertTrue(bodies[1].startswith("The river ran slowly"))
        self.assertTrue(all("Running head" not in b for b in bodies))
        long = [b for b in src.blocks if len(b.body) > 1500]
        self.assertEqual(len(long), 1)
        self.assertEqual(long[0].anchor, "1-2")
        # знак зноскі (верхні індэкс шрыфту) звязаны з зноскай той жа старонкі
        last = next(b for b in src.blocks if b.body.startswith("Last paragraph."))
        self.assertEqual(last.body, "Last paragraph.[^n2-1]")
        self.assertEqual([(n.label, n.text) for n in last.notes], [("n2-1", "A small note.")])
        self.assertEqual(documents.problems(src.blocks), [])
        self.assertEqual(set(src.pages.values()), {"text"})


if __name__ == "__main__":
    unittest.main()
