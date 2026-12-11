"""Шрыфты іншых пісьменстваў у EPUB (fonts/embed.py, writers/epub.py).

    python -X utf8 -m unittest discover -s tests
"""
import datetime as dt
import importlib.util
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))
sys.path.insert(0, os.path.dirname(__file__))

from belloc import documents  # noqa: E402
from belloc.documents import writers  # noqa: E402
from belloc.documents.writers import epub  # noqa: E402
from belloc.fonts import embed  # noqa: E402

DATE = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.timezone.utc)
HEBREW = "".join(chr(c) for c in range(0x05D0, 0x05EB)) + "׳"
META = {"title": "Мястэчка", "original_title": "", "original_language": "en",
        "author": {"name": "John Doe", "be": "Джон Доў"}, "contributors": [], "source": {},
        "original": "book.pdf", "units": [{"id": "ch01"}]}
TEXT = "<!-- p1 -->\n# Глава\n\n<!-- p2 -->\nТэкст.[^a]\n\n[^a]: Заўвага.\n"
OFL = "This Font Software is licensed under the SIL Open Font License, Version 1.1."


def no_network(url):
    raise AssertionError(f"сетка ў тэсце: {url}")


@unittest.skipUnless(importlib.util.find_spec("fontTools"), "патрэбны fonttools")
class EmbedTest(unittest.TestCase):
    def setUp(self):
        from fontTools.ttLib import TTFont
        from test_font_coverage import make_font

        self.root = tempfile.mkdtemp()
        folder = embed.google.folder("Noto Serif Hebrew", self.root)
        os.makedirs(folder)
        for name in ("noto-serif-hebrew-400.ttf", "noto-serif-hebrew-700.ttf"):
            path = os.path.join(folder, name)
            make_font(path, HEBREW + "abc")
            font = TTFont(path)
            font["name"].setName(OFL, 13, 3, 1, 0x409)
            font.save(path)

    def tearDown(self):
        shutil.rmtree(self.root)

    def provide(self, chars):
        return embed.for_text(chars, None, root=self.root, get=no_network)

    def ms(self, meta=None, text=TEXT):
        return writers.Manuscript(meta or META, [("ch01", documents.parse(text))], self.root)

    def test_scripts(self):
        self.assertEqual(embed.scripts_in("Тэкст abc עיר ά"), {"greek": "ά", "hebrew": "יער"})
        self.assertEqual(embed.scripts_in("Толькі беларуская «ў» — і лацінка ž"), {})

    def test_regular_face(self):
        files = ["x/f-700.ttf", "x/f-400i.ttf", "x/f-400.ttf", "x/f-700i.ttf"]
        self.assertEqual(embed.regular(files), "x/f-400.ttf")
        self.assertEqual(embed.regular(["x/f-700.ttf", "x/f-300i.ttf"]), "x/f-700.ttf")

    def test_subset_only_used_chars(self):
        from fontTools.ttLib import TTFont
        import io

        [font] = self.provide("Тэкст עיר")
        self.assertEqual((font.family, font.file, font.license),
                         ("Noto Serif Hebrew", "noto-serif-hebrew.ttf", "SIL Open Font License 1.1"))
        with TTFont(io.BytesIO(font.data)) as f:
            self.assertEqual(set(f.getBestCmap()), {ord(c) for c in "עיר"})
            self.assertIn("Open Font License", f["name"].getDebugName(13))     # ліцэнзія ў файле
        self.assertEqual(font.data, self.provide("Тэкст עיר")[0].data)        # той жа ўваход — той жа файл

    def test_hebrew_in_epub(self):
        meta = dict(META, original_title="עיירתי", original_language="he", author={"name": "חיים", "be": "Хаім"})
        files = epub.render(self.ms(meta), modified=DATE, fonts=self.provide)
        self.assertIn("OEBPS/fonts/noto-serif-hebrew.ttf", files)
        opf = files["OEBPS/content.opf"].decode()
        self.assertIn('href="fonts/noto-serif-hebrew.ttf" media-type="font/ttf"', opf)
        css = files["OEBPS/style.css"].decode()
        self.assertIn('font-family: "Noto Serif Hebrew"; font-style: normal; font-weight: normal; '
                      'src: url(fonts/noto-serif-hebrew.ttf);', css)
        self.assertIn('body { font-family: serif, "Noto Serif Hebrew"; }', css)
        self.assertIn(':lang(he), :lang(yi), :lang(lad) { font-family: "Noto Serif Hebrew", serif; }', css)
        self.assertIn('lang="he" dir="rtl"', files["OEBPS/title.xhtml"].decode())
        self.assertIn("Noto Serif Hebrew (SIL Open Font License 1.1)", files["OEBPS/colophon.xhtml"].decode())

    def test_hebrew_only_in_notes(self):
        files = epub.render(self.ms(text="<!-- p1 -->\nТэкст.[^a]\n\n[^a]: Па-габрэйску מוטילי.\n"),
                            modified=DATE, fonts=self.provide)
        self.assertIn("OEBPS/fonts/noto-serif-hebrew.ttf", files)

    def test_no_other_scripts_no_font(self):
        files = epub.render(self.ms(), modified=DATE, fonts=self.provide)
        self.assertFalse([n for n in files if n.startswith("OEBPS/fonts/")])
        self.assertNotIn("font/ttf", files["OEBPS/content.opf"].decode())
        self.assertEqual(files["OEBPS/style.css"].decode(), epub.CSS)
        self.assertNotIn("Шрыфты", files["OEBPS/colophon.xhtml"].decode())

    def test_font_without_script(self):
        from test_font_coverage import make_font

        folder = embed.google.folder("Noto Serif", self.root)
        os.makedirs(folder)
        make_font(os.path.join(folder, "noto-serif-400.ttf"), "abc")              # без грэцкай
        with self.assertRaisesRegex(ValueError, "пісьменства greek.*Noto Serif Hebrew, Noto Serif"):
            embed.for_text("ά", {"extra": ["Noto Serif Hebrew"]}, root=self.root, get=no_network)

    def test_backlink_glyph(self):
        notes = epub.render(self.ms(), modified=DATE)["OEBPS/notes.xhtml"].decode()
        self.assertIn('role="doc-backlink" aria-label="назад да тэксту">↑</a>', notes)
        self.assertNotIn("↩", notes)


if __name__ == "__main__":
    unittest.main()
