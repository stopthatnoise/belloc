"""Дакументы: разбор Markdown з пазнакамі блокаў, зноскі, выявы.

    python -X utf8 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import documents  # noqa: E402
from belloc.documents import Block, DocumentError, Note  # noqa: E402

SOURCE = """<!-- p01: 6 -->

# Chapter one

<!-- p02: 6-7 -->

The river was wide.[^1] We crossed it twice.[^2]

[^1]: Near the mill.
[^2]: In spring and
    again in autumn.

<!-- p03: 7 -->

![A wooden mill by the river](images/mill.png)

<!-- p04: epub:ch1.xhtml#q -->

> A short saying.
"""


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.blocks = documents.parse(SOURCE)

    def test_ids_anchors_kinds(self):
        self.assertEqual([b.id for b in self.blocks], ["p01", "p02", "p03", "p04"])
        self.assertEqual([b.anchor for b in self.blocks], ["6", "6-7", "7", "epub:ch1.xhtml#q"])
        self.assertEqual([b.kind for b in self.blocks], ["heading", "paragraph", "image", "quote"])
        self.assertEqual(self.blocks[0].level, 1)

    def test_notes_split_from_body(self):
        b = self.blocks[1]
        self.assertEqual(b.body, "The river was wide.[^1] We crossed it twice.[^2]")
        self.assertEqual([(n.label, n.text) for n in b.notes],
                         [("1", "Near the mill."), ("2", "In spring and\nagain in autumn.")])
        self.assertEqual(b.refs, ["1", "2"])

    def test_plain_text(self):
        self.assertEqual(self.blocks[0].text, "Chapter one")
        self.assertEqual(self.blocks[1].text, "The river was wide. We crossed it twice.")
        self.assertEqual(self.blocks[3].text, "A short saying.")

    def test_image(self):
        self.assertEqual(self.blocks[2].image, ("A wooden mill by the river", "images/mill.png", ""))

    def test_pages(self):
        self.assertEqual(documents.pages("6"), (6, 6))
        self.assertEqual(documents.pages("6-7"), (6, 7))
        self.assertIsNone(documents.pages("epub:ch1.xhtml#q"))

    def test_round_trip(self):
        again = documents.parse(documents.dump(self.blocks))
        self.assertEqual(again, [Block(b.id, b.body, b.anchor, b.notes, again[i].line)
                                 for i, b in enumerate(self.blocks)])

    def test_dump_without_anchors(self):
        text = documents.dump(self.blocks, anchors=False)
        self.assertIn("<!-- p02 -->", text)
        self.assertNotIn("6-7", text)

    def test_hash_covers_notes(self):
        changed = documents.parse(SOURCE.replace("Near the mill.", "Near the bridge."))
        self.assertEqual(changed[0].hash, self.blocks[0].hash)
        self.assertNotEqual(changed[1].hash, self.blocks[1].hash)

    def test_crlf_and_bom(self):
        blocks = documents.parse("﻿" + SOURCE.replace("\n", "\r\n"))
        self.assertEqual(blocks[1].notes[1].text, "In spring and\nagain in autumn.")

    def test_ordinary_comment_is_not_a_mark(self):
        blocks = documents.parse("<!-- p01 -->\n\nText.\n<!-- a note to self -->\n")
        self.assertEqual(len(blocks), 1)


class ParseErrorsTest(unittest.TestCase):
    def assertFails(self, text, fragment):
        with self.assertRaises(DocumentError) as cm:
            documents.parse(text)
        self.assertIn(fragment, str(cm.exception))

    def test_text_before_first_mark(self):
        self.assertFails("Stray.\n\n<!-- p01 -->\n\nText.\n", "перад першай")

    def test_no_marks(self):
        self.assertFails("Just text.\n", "няма ніводнай")
        self.assertEqual(documents.parse("  \n"), [])

    def test_duplicate_block(self):
        self.assertFails("<!-- p01 -->\nA.\n<!-- p01 -->\nB.\n", "паўторны блок p01")

    def test_duplicate_note_label(self):
        self.assertFails("<!-- p01 -->\nA.[^1]\n\n[^1]: x\n<!-- p02 -->\nB.[^1]\n\n[^1]: y\n",
                         "[^1] азначана")

    def test_text_after_notes(self):
        self.assertFails("<!-- p01 -->\nA.[^1]\n\n[^1]: x\n\nMore text.\n", "пасля зносак")


class ProblemsTest(unittest.TestCase):
    def probs(self, body, notes=()):
        return documents.problems([Block("p01", body, notes=list(notes))])

    def test_clean_block(self):
        self.assertEqual(self.probs("Text.[^1]", [Note("1", "A note.")]), [])

    def test_reference_before_colon(self):
        # «[^1]:» унутры радка — спасылка, а не азначэнне (азначэнне — толькі з пачатку радка)
        self.assertEqual(self.probs("A field[^1]: we measure it.", [Note("1", "A note.")]), [])
        from belloc.documents import NOTE_REF_RE
        self.assertEqual(NOTE_REF_RE.findall("[^1]: def\nText[^2]: more [^3]"), ["2", "3"])

    def test_missing_definition_and_reference(self):
        self.assertEqual(len(self.probs("Text.[^1]")), 1)
        self.assertEqual(len(self.probs("Text.", [Note("1", "A note.")])), 1)

    def test_empty_note_and_block(self):
        self.assertTrue(self.probs("Text.[^1]", [Note("1", "")]))
        self.assertTrue(self.probs(""))

    def test_alt_text(self):
        good = "Драўляны млын на беразе ракі"
        self.assertEqual(self.probs(f"![{good}](images/mill.png)"), [])
        for alt in ("", "Выява", "фота.", "mill.png", "mill", "Млын"):
            with self.subTest(alt=alt):
                self.assertEqual(len(self.probs(f"![{alt}](images/mill.png)")), 1)


class ReviewCasesTest(unittest.TestCase):
    def test_note_kind_from_text(self):
        blocks = documents.parse("<!-- p01 -->\nA.[^1] B.[^2] C.[^3]\n\n"
                                 "[^1]: Зноска перакладчыка. Тлумачэнне.\n"
                                 "[^2]: Зноска рэдактара. Іначай.\n[^3]: Звычайная.\n")
        self.assertEqual([n.kind for n in blocks[0].notes], ["translator", "editor", "author"])
        marks = dict(documents.NOTE_MARKS, editor="Зноска Альтэра")
        self.assertEqual(documents.note_kind("Зноска Альтэра. Так.", marks), "editor")

    def test_other_comments_and_code_fences_are_not_marks(self):
        text = "<!-- p01 -->\nA.\n<!-- fig1 -->\n```\n<!-- p02 -->\n```\n<!-- p03 -->\nB.\n"
        self.assertEqual([b.id for b in documents.parse(text)], ["p01", "p03"])

    def test_image_paths(self):
        for body in ("![Стары млын на рацэ](<images/old mill.png>)",
                     "![Стары млын на рацэ](images/Mill(1).png)"):
            with self.subTest(body=body):
                self.assertEqual(Block("p01", body).kind, "image")
        self.assertEqual(Block("p01", "![Стары млын](<images/old mill.png>)").image[1], "images/old mill.png")
        self.assertEqual(len(documents.problems([Block("p01", "![фота](images/a b.png)")])), 1)

    def test_plain_keeps_underscores_and_comparisons(self):
        self.assertEqual(documents.plain("file_name_here"), "file_name_here")
        self.assertEqual(documents.plain("a < b and c > d"), "a < b and c > d")
        self.assertEqual(documents.plain("_слова_ і <em>вось</em>"), "слова і вось")

    def test_error_line_numbers(self):
        with self.assertRaises(DocumentError) as cm:
            documents.parse("<!-- p01 -->\n\nA.[^1]\n\n[^1]: x\n\nStray.\n")
        self.assertIn("радок 7", str(cm.exception))

    def test_note_continuation_keeps_inner_indent(self):
        text = "<!-- p01 -->\nA.[^1]\n\n[^1]: Code:\n\n        x = 1\n"
        note = documents.parse(text)[0].notes[0]
        self.assertEqual(note.text, "Code:\n\n    x = 1")
        again = documents.parse(documents.dump(documents.parse(text)))
        self.assertEqual(again[0].notes[0].text, note.text)

    def test_problems_once_and_in_order(self):
        found = documents.problems([Block("p01", "A[^2] B[^1] C[^1]")])
        self.assertEqual(found, ["p01: спасылка [^2] без азначэння ў гэтым блоку",
                                 "p01: спасылка [^1] без азначэння ў гэтым блоку",
                                 "p01: спасылка [^1] некалькі разоў"])

    def test_short_real_alt(self):
        self.assertIsNone(documents.alt_problem("Мапа Мінска", "map.png"))

    def test_hash_sign_alone_is_not_a_heading(self):
        self.assertEqual(Block("p01", "#\nSome text").kind, "paragraph")

    def test_reversed_page_range(self):
        self.assertIsNone(documents.pages("12-8"))


if __name__ == "__main__":
    unittest.main()
