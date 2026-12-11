"""Вокладкі кніг: прэсэты Typst, тыпаграфія, праверка book.json.

    python -X utf8 -m unittest discover -s tests
"""
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import book, documents  # noqa: E402
from belloc.documents import writers  # noqa: E402
from belloc.documents.writers import cover  # noqa: E402
from test_book import VALID  # noqa: E402
from test_writers import DATE, META, tiny_png  # noqa: E402

HAS_TYPST = importlib.util.find_spec("typst") is not None


class TypographyTest(unittest.TestCase):
    def test_nbsp(self):
        self.assertEqual(cover.nbsp("Успаміны пра дзяцінства ў Палессі"),
                         "Успаміны пра дзяцінства ў Палессі")
        self.assertEqual(cover.nbsp("І ноч, і дзень"), "І ноч, і дзень")
        self.assertEqual(cover.nbsp("Маё мястэчка Моталь"), "Маё мястэчка Моталь")

    def test_caption(self):
        self.assertEqual(cover.caption("Фота: аўтар, CC0."), "Фота: аўтар, CC0")
        self.assertEqual(cover.caption("Фота…"), "Фота…")
        self.assertEqual(cover.caption("Фота..."), "Фота...")
        self.assertEqual(cover.caption("Рэшумот, т."), "Рэшумот, т.")
        self.assertEqual(cover.caption("."), "")

    def test_title_size(self):
        self.assertEqual(cover.title_size("Кароткая назва", 30), "30.0pt")
        self.assertLess(float(cover.title_size("Д" * 120, 30)[:-2]), 15)


class ProblemsTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(cover.problems(None), [])
        self.assertEqual(cover.problems({"preset": "swiss"}), [])
        self.assertEqual(cover.problems({"image": "images/a.jpg", "credit": "Фота: X", "accent": "#112233"}), [])

    def test_errors(self):
        for spec in ("classic", {"preset": "pop"}, {"preset": ["classic"]}, {"preset": {"a": 1}},
                     {"image": "https://x.org/a.jpg", "credit": "X"}, {"image": "../a.jpg", "credit": "X"},
                     {"image": "images\\..\\..\\a.jpg", "credit": "X"}, {"image": "images/a.jpg"},
                     {"image": "images/a.jpg", "credit": "."}, {"accent": "red"}, {"accent": "#112233\n"},
                     {"credit": 5}):
            with self.subTest(spec=spec):
                self.assertTrue(cover.problems(spec))

    def test_status_and_emblem(self):
        self.assertEqual(cover.problems({"status": "final", "emblem": "images/a.png", "credit": "X"}), [])
        for spec in ({"status": "done"}, {"status": None},
                     {"image": "images/a.png", "emblem": "images/b.png", "credit": "X"},
                     {"preset": "swiss", "emblem": "images/a.png", "credit": "X"},
                     {"emblem": "images/a.png"}, {"emblem": "../a.png", "credit": "X"}):
            with self.subTest(spec=spec):
                self.assertTrue(cover.problems(spec))

    def test_is_draft(self):
        self.assertTrue(cover.is_draft(None))
        self.assertTrue(cover.is_draft({"preset": "classic"}))
        self.assertTrue(cover.is_draft({"status": "draft"}))
        self.assertFalse(cover.is_draft({"status": "final"}))

    def test_book_validate(self):
        self.assertTrue(book.validate({**VALID, "cover": {"preset": "pop"}}))
        self.assertEqual(book.validate({**VALID, "cover": {"preset": "code"}}), [])


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "images"))
        with open(os.path.join(self.root, "images", "art.png"), "wb") as f:
            f.write(tiny_png())
        self.ms = writers.Manuscript(META, [("ch01", documents.parse("<!-- p1 -->\n# Глава\n\n<!-- p2 -->\nТэкст.\n"))],
                                     self.root)

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_markup_escaped(self):
        ms = writers.Manuscript({**META, "title": "Назва #1 [x] $5"}, self.ms.parts, self.root)
        c = cover.build(ms, {"preset": "code"})
        self.assertIn("Назва \\#1 \\[x\\] \\$5", c.markup)

    def test_image_files(self):
        c = cover.build(self.ms, {"image": "images/art.png", "credit": "Фота: X."})
        self.assertEqual(c.files, {"cover-art.png": os.path.join(self.root, "images", "art.png")})
        self.assertIn("rotate(-90deg", c.markup)
        self.assertIn("[Фота\\: X]", c.markup)
        with self.assertRaises(ValueError):
            cover.build(self.ms, {"image": "images/none.png", "credit": "X"})
        with self.assertRaises(ValueError):
            cover.build(self.ms, {"image": "../outside.png", "credit": "X"})

    def test_emblem_at_bottom(self):
        c = cover.build(self.ms, {"emblem": "images/art.png", "credit": "Экслібрыс."})
        self.assertEqual(c.files, {"cover-emblem.png": os.path.join(self.root, "images", "art.png")})
        # аўтар і назва ўверсе, потым пустое поле, эмблема малая апошняй
        body = c.markup
        self.assertLess(body.index("[Маё"), body.index("#v(1fr)"))
        self.assertLess(body.index("#v(1fr)"), body.index("cover-emblem.png"))
        self.assertIn(f"height: {cover.EMBLEM_HEIGHT})", body)
        self.assertIn("[Экслібрыс]", body)

    def test_original_title(self):
        ms = writers.Manuscript({**META, "original_title": "עיירתי מוטילי", "original_language": "he"},
                                self.ms.parts, self.root)
        markup = cover.build(ms, {"original": True}).markup
        self.assertIn("עיירתי", markup)
        self.assertIn('lang: "he"', markup)
        self.assertLess(markup.index("[Маё"), markup.index("עיירתי"))           # пад нашай назвай
        self.assertNotIn("עיירתי", cover.build(ms, {}).markup)
        self.assertNotIn("עיירתי", cover.build(ms, {"emblem": "images/art.png", "credit": "X"}).markup)
        self.assertIn("עיירתי", cover.build(ms, {"original": True, "emblem": "images/art.png",
                                                 "credit": "X"}).markup)
        for spec in ({"original": "так"}, {"original": True, "preset": "swiss"}):
            with self.subTest(spec=spec):
                self.assertTrue(cover.problems(spec))

    def test_ornament(self):
        from belloc.documents.writers import ornament
        self.assertEqual(cover.problems({"ornament": {"seed": 3}}), [])
        self.assertEqual(cover.problems({"ornament": {"seed": 3, "style": "flow"}}), [])
        self.assertEqual(cover.problems({"ornament": {}}), [])
        c = cover.build(self.ms, {"ornament": {"seed": 3}})
        self.assertEqual(c.files, {})                                            # толькі вектар, без файлаў
        self.assertIn(f"box(width: {ornament.SIDE:.2f}mm", c.markup)
        for spec in ({"ornament": "rings"}, {"ornament": {"seed": -1}}, {"ornament": {"seed": 1.5}},
                     {"ornament": {"seed": True}}, {"ornament": {"style": "star"}}, {"ornament": {"x": 1}},
                     {"ornament": {}, "image": "images/art.png", "credit": "X"},
                     {"ornament": {}, "emblem": "images/art.png", "credit": "X"}):
            with self.subTest(spec=spec):
                self.assertTrue(cover.problems(spec))

    def test_ornament_varies(self):
        # той жа кніга і seed — той жа ўзор; іншы seed або іншая кніга — іншы
        from belloc.documents.writers import ornament
        a = ornament.markup("Кніга\nАўтар", {"seed": 1}, "#7a2e1f", "#2b241d")
        self.assertEqual(a, ornament.markup("Кніга\nАўтар", {"seed": 1}, "#7a2e1f", "#2b241d"))
        self.assertNotEqual(a, ornament.markup("Кніга\nАўтар", {"seed": 2}, "#7a2e1f", "#2b241d"))
        self.assertNotEqual(a, ornament.markup("Іншая\nАўтар", {"seed": 1}, "#7a2e1f", "#2b241d"))
        styles = {ornament.pick("Кніга\nАўтар", {"seed": n})[0] for n in range(40)}
        self.assertEqual(styles, set(ornament.STYLES))                            # seed выбірае і стыль
        # той жа стыль з рознымі seed — розныя параметры
        for style in ornament.STYLES:
            with self.subTest(style=style):
                self.assertEqual(len({ornament.markup("К", {"seed": n, "style": style}, "#111111", "#222222")
                                      for n in range(5)}), 5)

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_ornament_render(self):
        import typst
        from belloc.documents.writers import ornament
        for preset in cover.PRESETS:
            for n, style in enumerate(ornament.STYLES):
                with self.subTest(preset=preset, style=style):
                    c = cover.build(self.ms, {"preset": preset, "ornament": {"seed": n, "style": style}})
                    pages, warnings = typst.compile_with_warnings(c.markup.encode(), format="png", ppi=10,
                                                                  ignore_system_fonts=True)
                    self.assertEqual(len(pages) if isinstance(pages, list) else 1, 1)
                    self.assertEqual(list(warnings or []), [])

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_emblem_render(self):
        data = cover.png(cover.build(self.ms, {"emblem": "images/art.png", "credit": "X"}), ppi=20)
        self.assertTrue(data.startswith(b"\x89PNG"))

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_presets_render(self):
        for preset in cover.PRESETS:
            for spec in ({"preset": preset}, {"preset": preset, "image": "images/art.png", "credit": "Фота: X"}):
                with self.subTest(spec=spec):
                    data = cover.png(cover.build(self.ms, spec), ppi=20)
                    self.assertTrue(data.startswith(b"\x89PNG"))

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_one_page_no_font_warnings(self):
        import typst
        long = writers.Manuscript({**META, "title": "Вельмі доўгая назва кнігі " * 8,
                                   "subtitle": "І яшчэ доўгі падзагаловак " * 6}, self.ms.parts, self.root)
        for preset in cover.PRESETS:
            with self.subTest(preset=preset):
                c = cover.build(long, {"preset": preset})
                pages, warnings = typst.compile_with_warnings(c.markup.encode(), format="png", ppi=10,
                                                              ignore_system_fonts=True)
                self.assertEqual(len(pages) if isinstance(pages, list) else 1, 1)
                self.assertEqual(list(warnings or []), [])

    def test_full_width_block(self):
        # без width: 100% блок сціскаўся да шырыні назвы і цэнтраваў адносна яе, а не старонкі
        for preset in ("classic", "code"):
            with self.subTest(preset=preset):
                self.assertIn("#block(width: 100%, height: 100%)[\n",
                              cover.build(self.ms, {"preset": preset}).markup.split("#block(width: 100%, height: 100%, clip")[1])

    def test_code_image_fills_rest(self):
        # выява ў code — усё вольнае месца пад тэкстам, а не 42 % унізе
        markup = cover.build(self.ms, {"preset": "code", "image": "images/art.png", "credit": "X"}).markup
        self.assertIn("#block(width: 100%, height: 1fr)[#image(", markup)

    def test_swiss_sizes_follow_title(self):
        # доўгая назва драбнее — аўтар і падзагаловак таксама; падзагаловак найменшы
        import re
        from belloc.documents.writers import Manuscript
        long = Manuscript({**self.ms.meta, "title": "Маё мястэчка Моталь: успаміны, людзі і звычаі старога жыцця",
                           "subtitle": "Успаміны"}, self.ms.parts, self.ms.base)
        sizes = [float(x) for x in re.findall(r"size: ([0-9.]+)pt", cover.build(long, {"preset": "swiss"}).markup)]
        author, title, sub = sizes[-3:]
        self.assertTrue(sub < author < title, sizes)
        self.assertLess(author, 15)

    def test_swiss_credit_in_colour_block(self):
        spec = {"preset": "swiss", "image": "images/art.png", "credit": "Фота: X"}
        markup = cover.build(self.ms, spec).markup
        self.assertIn("#place(top + left, block(width: 100%, height: 52%)[#place(right + bottom", markup)
        paper = cover.PRESETS["swiss"]["paper"]
        self.assertIn(f'fill: rgb("{paper}").transparentize(25%))[Фота', markup)    # светлы на чырвоным
        light = cover.build(self.ms, {**spec, "accent": "#f2e6b8"}).markup
        self.assertIn(f'fill: rgb("{cover.PRESETS["swiss"]["ink"]}").transparentize(25%))[Фота', light)
        long = cover.build(self.ms, {**spec, "credit": "Фота: " + "а" * cover.SWISS_CREDIT_MAX}).markup
        self.assertNotIn("height: 52%)[#place(right + bottom", long)                     # доўгі — унізе старонкі

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_swiss_credit_rendered(self):
        from pypdf import PdfReader
        from belloc.documents.writers import pdf
        c = cover.build(self.ms, {"preset": "swiss", "image": "images/art.png", "credit": "Фота: Прыклад"})
        data, _ = pdf.render(self.ms, cover_page=c, date=DATE)
        self.assertIn("Прыклад", PdfReader(io.BytesIO(data)).pages[0].extract_text())

    def test_swiss_author_close_to_title(self):
        # аўтар і назва — адна група: невялікі інтэрвал, а не 8 мм + інтэрвал абзаца
        markup = cover.build(self.ms, {"preset": "swiss"}).markup
        between = markup.split("Маё мястэчка")[0].rsplit("]", 1)[1]
        self.assertIn("#v(4mm, weak: true)", between)

    @unittest.skipUnless(HAS_TYPST, "typst не ўсталяваны")
    def test_pdf_page_one(self):
        from pypdf import PdfReader
        from belloc.documents.writers import pdf
        c = cover.build(self.ms, {"preset": "swiss", "image": "images/art.png", "credit": "Фота: X"})
        data, _ = pdf.render(self.ms, cover_page=c, date=DATE)
        reader = PdfReader(io.BytesIO(data))
        first = " ".join(reader.pages[0].extract_text().split())
        self.assertIn("Маё мястэчка", first)
        self.assertIn("Фота: X", first)
        self.assertNotIn("Глава", first)


if __name__ == "__main__":
    unittest.main()
