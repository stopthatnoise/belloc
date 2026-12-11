"""Неабавязковыя палі гласарыя: forms, aliases, status, sources.

    python -X utf8 -m unittest discover -s tests
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import glossary  # noqa: E402
from belloc.lint import Segment, check_glossary, compile_glossary, load_glossary  # noqa: E402


def msgs(entry, src, dst):
    d = tempfile.mkdtemp()
    try:
        path = os.path.join(d, "glossary.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"characters": entry}, f, ensure_ascii=False)
        terms, _ = load_glossary(path)
    finally:
        shutil.rmtree(d)
    return list(check_glossary(Segment("f", "k", src, dst), compile_glossary(terms)))


class FormsTest(unittest.TestCase):
    def test_stem_misses_vowel_alternation(self):
        entry = {"Peter": {"bel": "Пётр"}}
        self.assertEqual(len(msgs(entry, "Ask Peter.", "Спытай Пятра.")), 1)

    def test_forms_count_as_a_match(self):
        entry = {"Peter": {"bel": "Пётр", "forms": ["Пятра", "Пятру"]}}
        self.assertEqual(msgs(entry, "Ask Peter.", "Спытай Пятра."), [])

    def test_fleeting_vowel(self):
        entry = {"Slutsk": {"bel": "Слуцак", "forms": ["Слуцка"]}}
        self.assertEqual(msgs(entry, "Back to Slutsk.", "Назад да Слуцка."), [])
        self.assertEqual(len(msgs(entry, "Back to Slutsk.", "Назад дадому.")), 1)

    def test_old_three_field_terms_still_compile(self):
        compiled = compile_glossary([("Corodiz", "Кародзіз", [])])
        seg = Segment("f", "k", "Go to Corodiz.", "Ляці туды.")
        self.assertEqual(len(list(check_glossary(seg, compiled))), 1)


class AliasesTest(unittest.TestCase):
    entry = {"Motele": {"bel": "Моталь", "aliases": ["Motol", "Motal"]}}

    def test_alias_in_source_requires_the_term(self):
        self.assertEqual(len(msgs(self.entry, "Life in Motol.", "Жыццё ў горадзе.")), 1)
        self.assertEqual(msgs(self.entry, "Life in Motol.", "Жыццё ў Моталі."), [])

    def test_alias_is_a_whole_word(self):
        self.assertEqual(msgs(self.entry, "Motals and more.", "І гэтак далей."), [])

    def test_message_names_the_alias_found(self):
        found = msgs(self.entry, "Life in Motol.", "Жыццё ў горадзе.")
        self.assertIn("Motol (Motele)", found[0])

    def test_caseless_script_alias(self):
        entry = {"Motele": {"bel": "Моталь", "aliases": ["מוטילי"]}}
        self.assertEqual(len(msgs(entry, "עירתי מוטילי", "Маё мястэчка.")), 1)


class CapsTest(unittest.TestCase):
    """Назва КАПСАМ правяраецца як і звычайная."""

    def test_caps_name_requires_the_term(self):
        entry = {"Anna": {"bel": "Ганна"}}
        self.assertEqual(len(msgs(entry, "ASK ANNA.", "СПЫТАЙ ЯЕ.")), 1)
        self.assertEqual(msgs(entry, "ASK ANNA.", "СПЫТАЙ ГАННУ."), [])

    def test_caps_alias(self):
        entry = {"Motele": {"bel": "Моталь", "aliases": ["Motol"]}}
        found = msgs(entry, "LIFE IN MOTOL.", "ЖЫЦЦЁ Ў ГОРАДЗЕ.")
        self.assertEqual(len(found), 1)
        self.assertIn("MOTOL (Motele)", found[0])

    def test_caps_name_kept_in_latin(self):
        entry = {"Pony Island": {"bel": "Поні-Айлэнд"}}
        self.assertEqual(msgs(entry, "WELCOME TO PONY ISLAND", "ВІТАЕМ У PONY ISLAND"), [])

    def test_mixed_case_is_not_matched(self):
        entry = {"Peter": {"bel": "Пётр"}}
        self.assertEqual(msgs(entry, "Ask PEter.", "Спытай яго."), [])


class CaselessKeyTest(unittest.TestCase):
    """Ключ на іўрыце: у пісьменстве без рэгістру назва не пазнаецца па літары."""

    entry = {"מוטל": {"bel": "Моталь", "forms": ["Моталі"]}}

    def test_hebrew_key_is_checked(self):
        self.assertEqual(len(msgs(self.entry, "עירתי מוטל", "Маё мястэчка.")), 1)
        self.assertEqual(msgs(self.entry, "עירתי מוטל", "Маё мястэчка Моталь."), [])

    def test_hebrew_prefixes(self):
        for word in ("במוטל", "למוטל", "ומוטל", "ובמוטל"):
            with self.subTest(word=word):
                self.assertEqual(len(msgs(self.entry, f"הלכתי {word}", "Я пайшоў.")), 1)
                self.assertEqual(msgs(self.entry, f"הלכתי {word}", "Я быў у Моталі."), [])

    def test_hebrew_name_inside_another_word(self):
        self.assertEqual(msgs(self.entry, "מוטלים", "Нешта іншае."), [])
        self.assertEqual(msgs(self.entry, "אמוטל", "Нешта іншае."), [])

    def test_hebrew_prefixes_only_in_order(self):
        entry = {"לב": {"bel": "Леў"}}
        self.assertEqual(msgs(entry, "הכלב נבח", "Сабака брахаў."), [])
        self.assertEqual(msgs({"מרים": {"bel": "Мір’ям"}}, "המרים", "Горкія."), [])
        self.assertEqual(len(msgs(entry, "ושלב", "Нешта.")), 1)

    def test_message_names_the_key_without_prefix(self):
        found = msgs(self.entry, "הלכתי במוטל", "Я пайшоў.")
        self.assertIn("«מוטל»", found[0])

    def test_hebrew_common_word_not_checked(self):
        # агульнае слова (беларускае значэнне з малой літары) — не назва
        entry = {"גוי": {"bel": "гой"}}
        self.assertEqual(msgs(entry, "הגוי בא", "Прыйшоў селянін."), [])

    def test_hebrew_name_in_quotes_is_checked(self):
        entry = {"רשומות": {"bel": "«Рэшумот»"}}
        self.assertEqual(len(msgs(entry, "רשומות", "Зборнік.")), 1)

    def test_other_caseless_scripts_not_checked_yet(self):
        self.assertEqual(msgs({"بغداد": {"bel": "Багдад"}}, "في بغداد", "Там."), [])
        self.assertEqual(msgs({"ʻokina": {"bel": "окіна"}}, "an ʻokina", "Знак."), [])

    def test_hebrew_prefix_only_for_hebrew(self):
        entry = {"Anna": {"bel": "Ганна"}}
        self.assertEqual(msgs(entry, "Ask banna.", "Спытай яе."), [])

    def test_digit_and_lowercase_keys_still_skipped(self):
        self.assertEqual(msgs({"3D": {"bel": "3D-рэжым"}}, "Turn on 3D.", "Уключы."), [])
        self.assertEqual(msgs({"sword": {"bel": "меч"}}, "A sword.", "Шабля."), [])


class MalformedFieldsTest(unittest.TestCase):
    """Лінтэр не выклікае validate: зламанае поле не мусіць ламаць праверку."""

    def test_forms_as_a_string_is_ignored(self):
        entry = {"Peter": {"bel": "Пётр", "forms": "Пятра"}}
        self.assertEqual(len(msgs(entry, "Ask Peter.", "Спытай яго.")), 1)

    def test_null_forms(self):
        entry = {"Peter": {"bel": "Пётр", "forms": None}}
        self.assertEqual(len(msgs(entry, "Ask Peter.", "Спытай яго.")), 1)

    def test_aliases_as_a_string_is_ignored(self):
        entry = {"Motele": {"bel": "Моталь", "aliases": "Motol"}}
        self.assertEqual(msgs(entry, "I want o and M.", "Хачу."), [])

    def test_empty_alias_matches_nothing(self):
        entry = {"Motele": {"bel": "Моталь", "aliases": [""]}}
        self.assertEqual(msgs(entry, "Any line at all.", "Любы радок."), [])

    def test_lowercase_alias_is_not_a_name(self):
        entry = {"Motele": {"bel": "Моталь", "aliases": ["motel"]}}
        self.assertEqual(msgs(entry, "A motel by the road.", "Матэль ля дарогі."), [])


class ValidateTest(unittest.TestCase):
    def errors(self, info):
        return glossary.validate({"places": {"Motele": {"bel": "Моталь", **info}}})

    def test_new_fields_are_optional(self):
        self.assertEqual(self.errors({}), [])

    def test_valid_fields(self):
        self.assertEqual(self.errors({"forms": ["Моталі"], "aliases": ["Motol"], "status": "verified",
                                      "sources": ["https://be.wikipedia.org/wiki/Моталь"]}), [])

    def test_forms_must_be_a_list(self):
        self.assertEqual(len(self.errors({"forms": "Моталі"})), 1)

    def test_lowercase_alias(self):
        self.assertEqual(len(self.errors({"aliases": ["motel"]})), 1)

    def test_unknown_status(self):
        self.assertEqual(len(self.errors({"status": "done"})), 1)

    def test_sources_must_be_https(self):
        self.assertEqual(len(self.errors({"sources": ["http://example.org"]})), 1)

    def test_forms_are_spell_checked(self):
        self.assertTrue(self.errors({"forms": ["Мотадія"]}))



class UnverifiedTest(unittest.TestCase):
    def test_place_without_status_or_sources(self):
        data = {"places": {"Motele": {"bel": "Моталь"},
                           "Pinsk": {"bel": "Пінск", "status": "verified"},
                           "Brest": {"bel": "Брэст", "status": "verified",
                                     "sources": ["https://be.wikipedia.org/wiki/Брэст"]}}}
        self.assertEqual(glossary.unverified(data), [("Motele", "Моталь"), ("Pinsk", "Пінск")])

    def test_cross_reference_is_skipped(self):
        data = {"places": {"Motol": {"bel": "гл. Motele"}, "Motele": {"bel": "Моталь", "status": "verified",
                                                                     "sources": ["https://x.org"]}}}
        self.assertEqual(glossary.unverified(data), [])

    def test_other_sections_and_missing_section(self):
        self.assertEqual(glossary.unverified({"characters": {"Peter": {"bel": "Пётр"}}}), [])


if __name__ == "__main__":
    unittest.main()
