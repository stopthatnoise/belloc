"""Пара «арыгінал — пераклад» дакумента: праверкі і пары для лінтэра.

    python -X utf8 -m unittest discover -s tests
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import documents  # noqa: E402
from belloc.documents import translation  # noqa: E402

SOURCE = documents.parse("""<!-- p1: 1 -->
# Chapter one

<!-- p2: 1 -->
The river was wide.[^1]

[^1]: Near the mill.

<!-- p3: 2 -->
![](images/mill.png)
""")

GOOD = """<!-- p1 -->
# Глава першая

<!-- p2 -->
Рака была шырокая.[^1][^t1]

[^1]: Зноска аўтара. Каля млына.
[^t1]: Зноска перакладчыка. Млын стаяў на поўначы.

<!-- p3 -->
![Драўляны млын на беразе ракі](images/mill.png)
"""


def found(text, **kw):
    return [str(f) for f in translation.check(SOURCE, documents.parse(text), **kw)]


class CheckTest(unittest.TestCase):
    def test_good_translation(self):
        self.assertEqual(found(GOOD), [])

    def test_missing_extra_and_order(self):
        text = GOOD.replace("<!-- p1 -->\n# Глава першая\n", "<!-- p9 -->\n# Глава першая\n")
        self.assertEqual(found(text), ["p1: няма перакладу блока", "p9: блока няма ў арыгінале"])
        swapped = "<!-- p2 -->\nА.\n\n<!-- p1 -->\n# Б\n\n<!-- p3 -->\n![Драўляны млын на беразе](a.png)\n"
        self.assertIn("блокі перакладу ідуць не ў парадку арыгінала", found(swapped))

    def test_empty_and_kind(self):
        self.assertIn("p1: пусты пераклад", found(GOOD.replace("# Глава першая", "")))
        self.assertIn("p1: від блока «heading 2», а ў арыгінале «heading 1»",
                      found(GOOD.replace("# Глава першая", "## Глава першая")))
        self.assertIn("p1: від блока «paragraph», а ў арыгінале «heading 1»",
                      found(GOOD.replace("# Глава першая", "Глава першая")))

    def test_notes(self):
        self.assertIn("p2: зноска арыгінала [^1] не перакладзена",
                      found(GOOD.replace("[^1][^t1]", "[^t1]").replace("[^1]: Зноска аўтара. Каля млына.\n", "")))
        self.assertIn("p2: зноска [^t1] не з арыгінала — пачні яе з «Зноска перакладчыка»",
                      found(GOOD.replace("Зноска перакладчыка. ", "")))

    def test_note_marks_when_several_kinds(self):
        kinds = {"1": "editor"}
        source = documents.parse("<!-- p1 -->\nA.[^1] B.[^2]\n\n[^1]: x\n[^2]: y\n")
        text = "<!-- p1 -->\nА.[^1] Б.[^2]\n\n[^1]: Зноска рэдактара. Ікс.\n[^2]: Ігрэк.\n"
        marks = {"author": "Зноска аўтара"}
        found_ = [str(f) for f in translation.check(source, documents.parse(text), kinds, marks)]
        self.assertEqual(found_, ["p1: зноска [^2] мусіць пачынацца з «Зноска аўтара»"])

    def test_alt_text_is_checked(self):
        self.assertIn("p3: няма апісання выявы (alt)",
                      found(GOOD.replace("Драўляны млын на беразе ракі", "")))

    def test_stale_and_untranslated(self):
        blocks = documents.parse(GOOD)
        self.assertEqual(translation.stamp(SOURCE, blocks), 3)
        stamped = documents.dump(blocks, anchors=False)
        self.assertIn(f"<!-- p2 #{translation.short_hash(SOURCE[1])} -->", stamped)
        self.assertEqual(found(stamped), [])
        changed = stamped.replace(translation.short_hash(SOURCE[1]), "00000000")
        self.assertEqual(found(changed), ["p2: арыгінал змяніўся пасля перакладу — правер блок"])
        self.assertIn("p1: тэкст арыгінала без перакладу",
                      found(GOOD.replace("# Глава першая", "# Chapter one")))

    def test_roman_numeral_heading_is_not_untranslated(self):
        source = documents.parse("<!-- p1: 1 -->\n## IV\n\n<!-- p2: 1 -->\n## IV.\n")
        same = documents.parse("<!-- p1 -->\n## IV\n\n<!-- p2 -->\n## IV.\n")
        self.assertEqual([str(f) for f in translation.check(source, same)], [])
        word = documents.parse("<!-- p1: 1 -->\n## IVY\n")
        self.assertEqual([str(f) for f in translation.check(word, documents.parse("<!-- p1 -->\n## IVY\n"))],
                         ["p1: тэкст арыгінала без перакладу"])

    def test_skeleton(self):
        sk = translation.skeleton(SOURCE)
        text = documents.dump(sk, anchors=False)
        self.assertEqual(documents.parse(text)[0].orig_hash, translation.short_hash(SOURCE[0]))
        self.assertEqual(found(text).count("p1: пусты пераклад"), 1)


class ReviewCasesTest(unittest.TestCase):
    def test_malformed_hash_is_an_error_not_text(self):
        with self.assertRaises(documents.DocumentError) as cm:
            documents.parse("<!-- p1 -->\nА.\n\n<!-- p2 #3f2a9c1d0a1b2c3d -->\nБ.\n")
        self.assertIn("хэш у пазнацы p2", str(cm.exception))

    def test_stamp_keeps_stale_hash_unless_reviewed(self):
        blocks = documents.parse(GOOD)
        translation.stamp(SOURCE, blocks)
        blocks[1].orig_hash = "00000000"
        self.assertEqual(translation.stamp(SOURCE, blocks), 0)
        self.assertEqual(blocks[1].orig_hash, "00000000")
        self.assertEqual(translation.stamp(SOURCE, blocks, ids={"p2"}), 1)
        self.assertEqual(blocks[1].orig_hash, translation.short_hash(SOURCE[1]))

    def test_author_note_needs_mark_when_translator_notes_exist(self):
        self.assertIn("p2: зноска [^1] мусіць пачынацца з «Зноска аўтара»",
                      found(GOOD.replace("Зноска аўтара. ", "")))
        # без зносак перакладчыка і з адным відам — метка не патрэбна
        plain = GOOD.replace("[^t1]: Зноска перакладчыка. Млын стаяў на поўначы.\n", "")
        plain = plain.replace("[^t1]", "").replace("Зноска аўтара. ", "")
        self.assertEqual(found(plain), [])
        # віды ўсёй кнігі
        self.assertIn("p2: зноска [^1] мусіць пачынацца з «Зноска аўтара»",
                      found(plain, book_kinds={"author", "editor"}))

    def test_body_where_source_has_only_notes(self):
        source = documents.parse("<!-- p1 -->\n[^n1]: Orphan note.\n")
        text = "<!-- p1 -->\nНейкі тэкст.[^n1]\n\n[^n1]: Зноска.\n"
        self.assertEqual([str(f) for f in translation.check(source, documents.parse(text))],
                         ["p1: у арыгінале ў блоку толькі зноскі — тэкст перанясі ў іншы блок"])

    def test_empty_block_reported_once(self):
        text = documents.dump(translation.skeleton(SOURCE), anchors=False)
        self.assertEqual(found(text).count("p2: пусты пераклад"), 1)
        self.assertNotIn("p2: пусты блок", found(text))
        self.assertNotIn("p2: зноска арыгінала [^1] не перакладзена", found(text))

    def test_untranslated_note(self):
        self.assertIn("p2: зноска [^1] без перакладу",
                      found(GOOD.replace("Зноска аўтара. Каля млына.", "Near the mill.").replace(
                          "[^t1]: Зноска перакладчыка. Млын стаяў на поўначы.\n", "").replace("[^t1]", "")))


class PairsTest(unittest.TestCase):
    def test_same_source_text_twice(self):
        source = documents.parse("<!-- p1 -->\nChapter one\n\n<!-- p2 -->\nChapter one\n")
        dst = documents.parse("<!-- p1 -->\nГлава першая\n\n<!-- p2 -->\nГлава першэя\n")
        paired, _ = translation.pairs(source, dst)
        self.assertEqual(sorted(paired.values()), ["Глава першая", "Глава першэя"])

    def test_image_without_source_alt(self):
        source = documents.parse("<!-- p1 -->\n![](images/mill.png)\n")
        dst = documents.parse("<!-- p1 -->\n![Драўляны млын на беразе](images/mill.png)\n")
        self.assertEqual(translation.pairs(source, dst, "ch01"),
                         ({}, {"ch01/p1/alt": "Драўляны млын на беразе"}))

    def test_pairs_and_translator_notes(self):
        paired, mono = translation.pairs(SOURCE, documents.parse(GOOD), "ch01")
        self.assertEqual(paired, {"Chapter one": "Глава першая",
                                  "The river was wide.": "Рака была шырокая.",
                                  "Near the mill.": "Зноска аўтара. Каля млына."})
        self.assertEqual(mono, {"ch01/p2/^t1": "Зноска перакладчыка. Млын стаяў на поўначы.",
                                "ch01/p3/alt": "Драўляны млын на беразе ракі"})


if __name__ == "__main__":
    unittest.main()
