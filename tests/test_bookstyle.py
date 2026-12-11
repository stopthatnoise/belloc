"""Сігналы стылю кнігі (bookstyle): лічбы па тэксце і `book style` на маленькай кнізе з test_bookcmd.

    python -X utf8 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))
sys.path.insert(0, os.path.dirname(__file__))

from belloc import bookcmd, bookstyle, documents  # noqa: E402
import test_bookcmd as base  # noqa: E402
from test_bookcmd import quiet, read  # noqa: E402


class SignalsTest(unittest.TestCase):
    def test_sentences_and_counts(self):
        text = ("Ён прыйшоў дадому. Ці была яна там? Не — яе не было… «Дзе ж яна?» — спытаў ён.\n\n"
                "— Пайшла, — сказала суседка: яна ўсё бачыла (праз акно).")
        self.assertEqual(len(bookstyle.sentences(text)), 5)
        sig = bookstyle.signals([text])
        self.assertEqual(sig["words"], 24)
        self.assertEqual(sig["sentences"], 5)
        self.assertAlmostEqual(sig["colon"], 1000 / 24)
        self.assertAlmostEqual(sig["bracket"], 1000 / 24)
        # «— Пайшла» у пачатку абзаца — рэпліка, не лічыцца; «Не — яе», «?» — спытаў», «Пайшла, — сказала» — лічацца
        self.assertAlmostEqual(sig["dash"], 3 * 1000 / 24)
        self.assertEqual(sig["pair"], 0)
        long_one = " ".join(["слова"] * 45) + "."
        self.assertEqual(bookstyle.signals([long_one])["long"], 100.0)
        self.assertEqual(bookstyle.signals([])["words"], 0)

    def test_text_skips_headings_images_and_note_marks(self):
        self.assertEqual(bookstyle._text(documents.Block("p1", "# Раздзел")), "")
        self.assertEqual(bookstyle._text(documents.Block("p2", "![выява](a.png)")), "")
        self.assertEqual(bookstyle._text(documents.Block("p3", "Абзац[^n1] *тут*.")), "Абзац тут.")

    def test_flags(self):
        heavy = {"mean": 18.6, "long": 6.6, "colon": 18.4, "bracket": 4.2, "semicolon": 1.0, "dash": 30.2,
                 "pair": 5.0, "words": 1000}
        src = {"mean": 13.0, "long": 1.0, "colon": 18.2, "bracket": 4.4, "semicolon": 1.0, "dash": 1.0,
               "pair": 0.1, "words": 830}
        row = bookstyle._row("x", heavy, src)
        self.assertIn("↑", row[2])                                        # сказ
        self.assertIn("18.4 ↑ / 18.2", row[5])                            # двукроп'і скапіяваныя
        self.assertNotIn("↑", row[7])                                     # «;» ніжэй за арыенцір
        light = dict(heavy, mean=11.0, long=0.2, colon=3.3, bracket=0.5, dash=6.6, pair=0.5)
        self.assertNotIn("↑", " ".join(bookstyle._row("y", light, src)))


class BookStyleTest(unittest.TestCase):
    setUp = base.BookCmdTest.setUp
    tearDown = base.BookCmdTest.tearDown
    translate = base.BookCmdTest.translate

    def test_run(self):
        quiet(bookcmd.extract, self.book)
        code, out = quiet(bookstyle.run, self.book)
        self.assertEqual(code, 1)                                          # перакладу яшчэ няма
        self.translate()
        code, out = quiet(bookstyle.run, self.book, 2)
        self.assertEqual(code, 0, out)
        self.assertIn("| ch1 |", out)
        self.assertIn("| **усё** |", out)
        report = read(os.path.join(self.book.build, "style.md"))
        self.assertIn("Самыя доўгія сказы", report)
        self.assertIn("`ch1/p", report)
        self.assertNotIn("paragraph", report)                              # арыгінал у справаздачу не трапляе


if __name__ == "__main__":
    unittest.main()
