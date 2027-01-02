"""Праверка у/ў на мяжы слоў, у тым ліку праз двукоссе (§ 15)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc.lint import Segment, check_ushort  # noqa: E402


def msgs(text):
    return list(check_ushort(Segment("f", "k", None, text)))


class UShortTest(unittest.TestCase):
    def test_quotes_after_vowel(self):
        for left, right in [("«", "»"), ('"', '"'), ("„", "“"), ("“", "”")]:
            with self.subTest(left=left, right=right):
                self.assertEqual(msgs(f"{left}Вясна{right} ў горадзе"), [])
                self.assertEqual(msgs(f"крыкі {left}ўра{right}"), [])
                text = f"{left}Вясна{right} у горадзе"
                found = msgs(text)
                self.assertEqual(len(found), 1)
                self.assertIn(text, found[0])
                self.assertEqual(len(msgs(f"крыкі {left}ура{right}")), 1)

    def test_quotes_after_consonant(self):
        self.assertEqual(msgs("«Вецер» у полі"), [])
        self.assertEqual(msgs("крык «ура»"), [])
        self.assertEqual(len(msgs("«Вецер» ў полі")), 1)
        self.assertEqual(len(msgs("крык «ўра»")), 1)

    def test_punctuation_and_start(self):
        for prefix in ["", "слова: ", "«слова», ", "«слова!» ", "слова — "]:
            with self.subTest(prefix=prefix):
                self.assertEqual(msgs(prefix + "«ужо»"), [])
                self.assertEqual(len(msgs(prefix + "«ўжо»")), 1)

    def test_nested_quotes_and_markup(self):
        self.assertEqual(msgs("«Назва „Рака“»\u00a0<i>ўнізе</i>"), [])
        self.assertEqual(len(msgs("«Назва „Рака“»\u00a0<i>унізе</i>")), 1)

    def test_without_quotes(self):
        self.assertEqual(msgs("Сонца ўзімку, месяц узімку. Да Уладзіміра."), [])
        self.assertEqual(len(msgs("Сонца узімку, месяц ўзімку.")), 2)


if __name__ == "__main__":
    unittest.main()
