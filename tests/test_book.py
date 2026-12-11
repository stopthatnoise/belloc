"""Кнігі: book.json, часткі, назвы файлаў лацінкай.

    python -X utf8 -m unittest discover -s tests
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import book, documents  # noqa: E402

VALID = {
    "title": "Маё мястэчка Моталь",
    "original_title": "Original title",
    "english_title": "My Town",
    "original_language": "he",
    "author": {"name": "Original Name", "be": "Хаім Чамярынскі", "file_as": "Tshemerinsky, Hayim"},
    "contributors": [{"name": "Рэдактар", "role": "editor"}, {"name": "Мадэль", "role": "translator"}],
    "source": {"edition": "Выданне 1927 года", "url": "https://example.org/book"},
    "original": "book.pdf",
    "units": [{"id": "ch01", "pages": [1, 2]}, {"id": "ch02", "pages": [3, 9]}],
    "notes": {"marks": {"editor": "Зноска рэдактара Р."}, "kinds": {"ch01/n1-1": "editor", "n9-2": "editor"}},
}


class LacinkaTest(unittest.TestCase):
    def test_words(self):
        cases = {
            "Маё мястэчка Моталь": "Majo miastečka Motal",
            "Хаім Чамярынскі": "Chajim Čamiarynski",
            "Беларусь": "Biełaruś", "сям’я": "siamja", "Лявон": "Lavon", "Вільня": "Vilnia",
            "дзень": "dzień", "Ўладзімір": "Ŭładzimir", "Ян": "Jan", "лён": "lon", "ЧАХ": "ČACH",
            "Пётр": "Piotr", "Слуцак": "Słucak", "Minsk 1927!": "Minsk 1927!",
            "ДЗЕНЬ": "DZIEŃ", "Дзень": "Dzień", "сям’і": "siamji", "краіна": "krajina", "КРАІНА": "KRAJINA",
            "Іван": "Ivan", "‘слова’": "‘słova’", "словы’ і": "słovy’ i", "аб’ём'": "abjom'",
        }
        for cyr, lat in cases.items():
            with self.subTest(cyr=cyr):
                self.assertEqual(book.lacinka(cyr), lat)

    def test_slug_and_file_name(self):
        self.assertEqual(book.ascii_slug("Čamiarynski Łuck"), "camiarynski-luck")
        self.assertEqual(book.safe_file_name('A: "B"? / C. '), "A B C")


class ValidateTest(unittest.TestCase):
    def errors(self, **change):
        raw = {**VALID, **change}
        return book.validate({k: v for k, v in raw.items() if v is not None})

    def test_valid(self):
        self.assertEqual(self.errors(), [])

    def test_required(self):
        self.assertTrue(self.errors(title=None))
        self.assertTrue(self.errors(english_title=None))
        self.assertEqual(self.errors(english_title=None, original_language="en"), [])
        self.assertTrue(self.errors(author={"name": "X"}))
        self.assertTrue(self.errors(original=None))

    def test_translator_required(self):
        self.assertTrue(self.errors(contributors=[{"name": "Рэдактар", "role": "editor"}]))
        self.assertTrue(self.errors(contributors=[{"name": "X", "role": "boss"}]))

    def test_source(self):
        self.assertTrue(self.errors(source={"url": "https://x.org"}))
        self.assertTrue(self.errors(source={"edition": "E", "url": "http://x.org"}))

    def test_units(self):
        self.assertTrue(self.errors(units=[]))
        self.assertTrue(self.errors(units=[{"id": "Ch 1"}]))
        self.assertTrue(self.errors(units=[{"id": "a", "pages": [3, 1]}]))
        self.assertTrue(self.errors(units=[{"id": "a", "pages": [1, 2]}, {"id": "a", "pages": [3, 4]}]))
        self.assertTrue(self.errors(units=[{"id": "a", "pages": [1, 2], "start": "p1"}]))
        self.assertTrue(self.errors(units=[{"id": "a", "start": "p1"}, {"id": "b"}]))
        self.assertEqual(self.errors(units=[{"id": "text"}]), [])
        self.assertTrue(self.errors(units=[{"id": "a", "pages": [1, 2]}, {"id": "b", "start": "p9"}]))
        self.assertTrue(self.errors(units=[{"id": "a", "start": "p9"}, {"id": "b", "start": "p3"}]))
        self.assertEqual(self.errors(units=[{"id": "a", "start": "p3"}, {"id": "b", "start": "p9"}]), [])

    def test_note_kinds(self):
        self.assertTrue(self.errors(notes={"kinds": {"n1": "boss"}}))
        self.assertTrue(self.errors(notes={"marks": ["editor"]}))
        self.assertTrue(self.errors(notes={"kinds": "editor"}))

    def test_original_url(self):
        self.assertEqual(self.errors(original="https://x.org/b.pdf"), [])
        self.assertTrue(self.errors(original="http://x.org/b.pdf"))

    def test_book_id(self):
        self.assertIsNone(book.check_id("tshemerinsky-motele"))
        self.assertTrue(book.check_id("Motele"))
        self.assertTrue(book.check_id("motele"))


class BookTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.dir = os.path.join(self.root, "tshemerinsky-motele")
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "book.json"), "w", encoding="utf-8") as f:
            json.dump(VALID, f, ensure_ascii=False)
        self.book = book.load(self.dir)

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_paths(self):
        b = self.book
        self.assertEqual(b.id, "tshemerinsky-motele")
        self.assertEqual(b.translation("ch01"), os.path.join(self.dir, "translation", "ch01.md"))
        self.assertTrue(b.source("ch01").endswith(os.path.join("books", "tshemerinsky-motele", "source", "ch01.md")))
        self.assertTrue(b.original.endswith(os.path.join("original", "book.pdf")))

    def test_original_cannot_leave_the_folder(self):
        self.book.raw["original"] = "../../secret.pdf"
        with self.assertRaises(BaseException):
            self.book.original

    def test_original_https_only(self):
        self.book.raw["original"] = "https://x.org/b.pdf"
        self.assertEqual(self.book.original, "https://x.org/b.pdf")
        self.book.raw["original"] = "http://x.org/b.pdf"
        with self.assertRaises(ValueError):
            self.book.original

    def test_file_stem(self):
        self.assertEqual(self.book.file_stem, "Majo miastečka Motal — Chajim Čamiarynski")
        self.book.raw["file_name"] = "Свая назва"
        self.assertEqual(self.book.file_stem, "Свая назва")

    def test_notes(self):
        self.assertEqual(self.book.note_marks["editor"], "Зноска рэдактара Р.")
        self.assertEqual(self.book.note_kinds("ch01"), {"n1-1": "editor", "n9-2": "editor"})
        self.assertEqual(self.book.note_kinds("ch02"), {"n9-2": "editor"})


class SplitTest(unittest.TestCase):
    def flow(self):
        return documents.parse("<!-- p1: 1 -->\nTitle page.\n\n<!-- p2: 3 -->\n# One\n\n<!-- p3: 3-4 -->\nA.\n\n"
                               "<!-- p4: 6 -->\n# Two\n\n<!-- p5: 7 -->\nB.\n")

    def test_by_pages(self):
        parts = book.split(self.flow(), [{"id": "ch01", "pages": [3, 5]}, {"id": "ch02", "pages": [6, 9]}])
        self.assertEqual({k: [(b.id, b.body) for b in v] for k, v in parts.items()},
                         {"ch01": [("p1", "# One"), ("p2", "A.")], "ch02": [("p1", "# Two"), ("p2", "B.")]})

    def test_by_start(self):
        parts = book.split(self.flow(), [{"id": "ch01", "start": "p2"}, {"id": "ch02", "start": "p4"}])
        self.assertEqual([b.body for b in parts["ch01"]], ["# One", "A."])
        self.assertEqual([b.anchor for b in parts["ch02"]], ["6", "7"])

    def test_single_unit(self):
        self.assertEqual(len(book.split(self.flow(), [{"id": "text"}])["text"]), 5)

    def test_pages_null_is_no_pages(self):
        parts = book.split(self.flow(), [{"id": "text", "pages": None}])
        self.assertEqual(len(parts["text"]), 5)

    def test_mixed_units(self):
        with self.assertRaises(ValueError):
            book.split(self.flow(), [{"id": "a", "pages": [1, 3]}, {"id": "b", "start": "p4"}])

    def test_start_out_of_order(self):
        with self.assertRaises(ValueError):
            book.split(self.flow(), [{"id": "a", "start": "p4"}, {"id": "b", "start": "p2"}])

    def test_caller_blocks_untouched(self):
        flow = self.flow()
        book.split(flow, [{"id": "ch01", "start": "p2"}, {"id": "ch02", "start": "p4"}])
        self.assertEqual([b.id for b in flow], ["p1", "p2", "p3", "p4", "p5"])

    def test_unknown_start(self):
        with self.assertRaises(ValueError):
            book.split(self.flow(), [{"id": "ch01", "start": "p99"}])


if __name__ == "__main__":
    unittest.main()
