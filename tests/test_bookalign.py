"""Арыгінал па блоках перакладу (bookalign): свежы extract → тыя ж блокі і хэшы, што ў перакладзе.

    python -X utf8 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import bookalign  # noqa: E402
from belloc.documents import Block, Note  # noqa: E402
from belloc.documents.translation import short_hash  # noqa: E402


def src(*bodies):
    """Свежы арыгінал: блокі p1…pN; зноска — (тэкст, [(метка, тэкст зноскі)])."""
    out = []
    for i, b in enumerate(bodies, 1):
        body, notes = b if isinstance(b, tuple) else (b, [])
        out.append(Block(f"p{i}", body, str(i), [Note(lab, text) for lab, text in notes]))
    return out


def tr(*fixed):
    """Пераклад: (id, выпраўлены арыгінал блока, тэкст перакладу)."""
    out = []
    for pid, body, text in fixed:
        body, notes = body if isinstance(body, tuple) else (body, [])
        orig = Block(pid, body, "", [Note(lab, t) for lab, t in notes])
        out.append(Block(pid, text, "", [], 0, short_hash(orig)))
    return out


class AlignTest(unittest.TestCase):
    def run_align(self, source, translation):
        out, rep = bookalign.align(source, translation)
        self.assertEqual([b.id for b in out], [t.id for t in translation])
        for b, t in zip(out, translation):
            self.assertEqual(short_hash(b), t.orig_hash, b.id)
        return out, rep

    def test_torn_paragraph_and_junk(self):
        s = src("Alpha one", "Running head", "two three.", "Beta.", "Page 7", "Gamma.")
        t = tr(("p1", "Alpha one two three.", "А1"), ("p4", "Beta.", "Б"), ("p5", "Gamma.", "Г"))
        out, rep = self.run_align(s, t)
        self.assertEqual(rep.unmatched, [])
        self.assertEqual(out[0].body, "Alpha one two three.")

    def test_numeral_heading_from_translation(self):
        s = src(".II", "Text.")
        t = tr(("p1", "## II", "## II"), ("p2", "Text.", "Тэкст."))
        self.run_align(s, t)

    def test_spaced_running_head_inside_sentence(self):
        s = src("one two r e s h u m o t. three")
        self.run_align(s, tr(("p1", "one two three", "раз")))

    def test_note_without_mark_is_text(self):
        s = src("Signed.", ("", [("n1", "Odessa, 1919.")]))
        t = tr(("p1", "Signed.", "Подпіс."), ("p2", "Odessa, 1919.", "Адэса, 1919."))
        out, _ = self.run_align(s, t)
        self.assertEqual(out[1].notes, [])

    def test_detached_note_block(self):
        s = src("Cups of silver", "*) note text", "gilded inside.", "Next.")
        t = [*tr(("p1", ("Cups of silver[^x1] gilded inside.", [("x1", "note text")]), "Кубкі[^x1]")),
             *tr(("p4", "Next.", "Далей."))]
        t[0].notes = [Note("x1", "Зноска аўтара. …")]
        out, rep = self.run_align(s, t)
        self.assertEqual(rep.unmatched, [])

    def test_note_on_wrong_block_moves(self):
        s = src(("Title (by M[^n1]).", [("n1", "Epitaph.")]), "He died *).")
        t = tr(("p1", 'Title (by M").', "Назва."),
               ("p2", ("He died [^n1].", [("n1", "Epitaph.")]), "Памёр[^n1]."))
        t[1].notes = [Note("n1", "Зноска рэдактара. …")]
        out, rep = self.run_align(s, t)
        self.assertEqual(rep.unmatched, [])
        self.assertEqual([n.label for n in out[1].notes], ["n1"])

    def test_translator_note_is_not_sought(self):
        s = src("Plain *) text.", "*) author")
        t = tr(("p1", ("Plain [^a1] text.", [("a1", "author")]), "Тэкст[^t-1][^a1]."))
        t[0].notes = [Note("t-1", "Зноска перакладчыка. Наша."), Note("a1", "Зноска аўтара. …")]
        self.run_align(s, t)

    def test_unmatched_takes_up_to_next(self):
        s = src("A.", "B changed.", "C.", "D.")
        t = tr(("p1", "A.", "А"), ("p2", "B. C.", "Б"), ("p4", "D.", "Д"))
        out, rep = bookalign.align(s, t)
        self.assertEqual(rep.unmatched, ["p2"])
        self.assertEqual(out[1].body, "B changed. C.")
        self.assertEqual(out[2].body, "D.")


if __name__ == "__main__":
    unittest.main()
