"""Рэдактура кнігі (bookedit): export → праўкі → apply на маленькай кнізе з test_bookcmd.

    python -X utf8 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))
sys.path.insert(0, os.path.dirname(__file__))

from belloc import bookcmd, bookedit  # noqa: E402
import test_bookcmd as base  # noqa: E402
from test_bookcmd import quiet, read  # noqa: E402


def write(path, text):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


class BookEditTest(unittest.TestCase):
    setUp = base.BookCmdTest.setUp
    tearDown = base.BookCmdTest.tearDown
    translate = base.BookCmdTest.translate

    def ready(self):
        quiet(bookcmd.extract, self.book)
        self.translate()
        code, out = quiet(bookedit.export, self.book, ["ch1"])
        self.assertEqual(code, 0, out)
        self.path = bookedit.edit_path(self.book, "ch1")
        return read(self.path)

    def test_export_has_no_original(self):
        text = self.ready()
        self.assertEqual(text, read(self.book.translation("ch1")))
        self.assertNotIn("First paragraph", text)
        with self.assertRaises(SystemExit):
            quiet(bookedit.export, self.book, ["ch9"])

    def test_apply_changes_and_report(self):
        text = self.ready()
        write(self.path, text.replace("Другі абзац.", "Другі абзац, крыху лепшы.")
                             .replace("Першы абзац.[^1]", "Першы, вельмі доўгі і цяжкі абзац.[^1]"))
        code, out = quiet(bookedit.apply, self.book, ["ch1"], True)                # --dry-run
        self.assertEqual(code, 0, out)
        self.assertIn("змененых блокаў 2", out)
        self.assertNotIn("лепшы", read(self.book.translation("ch1")))
        code, out = quiet(bookedit.apply, self.book, ["ch1"])
        self.assertEqual(code, 0, out)
        tr = read(self.book.translation("ch1"))
        self.assertIn("Другі абзац, крыху лепшы.", tr)
        self.assertIn("[^1]: Заўвага.", tr)
        code, out = quiet(bookcmd.check, self.book)
        self.assertEqual(code, 0, out)
        rep = read(bookedit.edit_path(self.book, "ch1", ".changes.md"))
        self.assertIn("ch1/p3", rep)
        self.assertIn("Было:", rep)
        self.assertNotIn("<!--", rep)

    def test_apply_allows_new_translator_note(self):
        text = self.ready()
        write(self.path, text.replace("Другі абзац.", "Другі абзац.[^t-1]\n\n[^t-1]: Зноска перакладчыка. Тлумачэнне."))
        code, out = quiet(bookedit.apply, self.book, ["ch1"])
        self.assertEqual(code, 0, out)
        self.assertIn("[^t-1]: Зноска перакладчыка.", read(self.book.translation("ch1")))
        self.assertFalse(os.path.exists(self.path))                         # праўкі перанесены — файлы прыбраны
        code, out = quiet(bookedit.export, self.book, ["ch1"])               # наступны круг — з новага тэксту
        self.assertIn("[^t-1]", read(self.path))
        write(self.path, read(self.path).replace("[^t-1]: Зноска перакладчыка. Тлумачэнне.", "")
              .replace("[^t-1]", ""))
        code, out = quiet(bookedit.apply, self.book, ["ch1"])
        self.assertEqual(code, 1, out)
        self.assertIn("знікла зноска перакладчыка t-1", out)

    def test_apply_flags_shortened(self):
        text = self.ready()
        write(self.path, text.replace("Першы абзац.[^1]", "Першы.[^1]"))
        code, out = quiet(bookedit.apply, self.book, ["ch1"])
        self.assertEqual(code, 0, out)
        self.assertIn("скарочаных больш чым на 30%: 1", out)
        self.assertIn("**скарочана**", read(bookedit.edit_path(self.book, "ch1", ".changes.md")))

    def test_apply_refuses_dropped_or_emptied_blocks(self):
        text = self.ready()
        before = read(self.book.translation("ch1"))
        for bad, msg in ((text.replace("Другі абзац.", ""), "абзацы не выкідаюцца"),
                         (text[:text.index("<!-- p3")], "зніклі p3"),
                         (text.replace("[^1]: Заўвага.", "").replace("[^1]", ""), "зноскі"),
                         (text.replace("# Раздзел першы", "Раздзел першы"), "від блока"),
                         (text.replace("Другі абзац.", "Другі абзац, лепшы.").replace("# Раздзел першы", ""),
                          "абзацы не выкідаюцца")):
            with self.subTest(msg=msg):
                write(self.path, bad)
                code, out = quiet(bookedit.apply, self.book, ["ch1"])
                self.assertEqual(code, 1, out)
                self.assertIn(msg, out)
                self.assertEqual(read(self.book.translation("ch1")), before)   # нічога не перанесена

    def test_apply_skips_blocks_changed_since_export(self):
        text = self.ready()
        tr = read(self.book.translation("ch1"))
        write(self.book.translation("ch1"), tr.replace("Другі абзац.", "Другі абзац (каардынатар)."))
        write(self.path, text.replace("Другі абзац.", "Другі абзац рэдактара."))
        code, out = quiet(bookedit.apply, self.book, ["ch1"])
        self.assertIn("p3 — у translation/ блок змянілі пасля export", out)
        self.assertIn("(каардынатар)", read(self.book.translation("ch1")))


if __name__ == "__main__":
    unittest.main()
