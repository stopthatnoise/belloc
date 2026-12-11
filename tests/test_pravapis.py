"""Правілы правапісу па кавалку (pravapis.py) і спіс «Правапіс: праверыць» у гласарыі.

    python -X utf8 -m unittest discover -s tests
"""
import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import glossary, pravapis  # noqa: E402

# Прыклады — з тэксту саміх Правілаў: тое, што шаблон мусіць назваць, і тое, што не.
EXAMPLES = {
    "д/т": (["Дадэ", "Дэфо", "Тэкерэй", "Тэрэза", "Аль-Ды", "Дыяна", "Родыён", "Атыла", "Матыльда"],
            ["Дзяніс", "Гаіці", "Цюмень", "Святы Пасад", "Індыя", "Залатыя Вароты", "Малады",
             "Здзіўлены грандыс", "Кражысты жэстраль"]),
    "падвоеныя": (["Ганна", "Жанна", "Мекка", "Наталля"], ["Ала", "Ніца", "Адэса"]),
    "-е на канцы": (["Мерыме", "Душанбе"], ["Мерымэ", "Душанбэ", "Філе", "Піке"]),
    "іа/іо": (["Адрыана", "Біолаг"], ["Марыя", "Іосіф", "Іаан"]),
    "й": (["Майер"], ["Драйзер", "Кландайк", "Маер"]),
    "ь раздзяляльны": (["Тэнардзье", "Карбюзье", "Нью-Ёрк", "Бьорн", "Мурьета"],
                       ["Гарыбальдзі", "Мюлер", "Б’ёрн"]),
    "-дт": (["Гумбальдт"], ["Гумбальт", "Шміт"]),
    "Ў на пачатку": (["Ўрал", "Джо Ўайлд"], ["Урал", "Узда"]),
    "часціцы": (["Людвіг ван Бетховен", "Лопэ дэ Вега", "Ла-Манш"],
                ["Ванда", "Дарэмна", "Імунітэт да X", "Схільнасць да …"]),
    "аль-, эд-": (["Амад эд-Дзін", "Махамед эль-Куні"], ["Альбіна", "Эдуард"]),
    "Мак-, Ібн": (["Мак-Кінлі", "Ібн Сіна", "Д’Артаньян", "Д'Артаньян", "О’Генры"],
                  ["Макбет", "Санта", "Пад’ёмны Мост", "Д'ябал", "Д’ябальская Вежа"]),
}


def ids(word):
    return [tid for tid, _, _ in pravapis.check(word)]


class ExcerptTest(unittest.TestCase):
    def test_point_only(self):
        text = pravapis.excerpt("12.7")
        self.assertTrue(text.startswith("### § 12."))
        self.assertIn("7. Зычныя д, т або дз, ц", text)
        self.assertNotIn("6. ", text)
        self.assertLess(len(text.split("\n")), 10)

    def test_last_point_of_paragraph_stops_at_next_paragraph(self):
        text = pravapis.excerpt("17.3")
        self.assertIn("Наталля", text)
        self.assertNotIn("§ 18", text)

    def test_whole_paragraph_and_punctuation(self):
        self.assertIn("5. ", pravapis.excerpt("§12"))
        self.assertTrue(pravapis.excerpt("64.1").startswith("### § 64."))

    def test_no_chapter_headings_or_footnotes(self):
        text = pravapis.excerpt("41")
        self.assertNotIn("[^fn-", text)
        self.assertNotIn("## ГЛАВА", pravapis.excerpt("17"))

    def test_refs(self):
        for ref in ("12", "12.7", "§12.7", "§ 12.7", "pravapis:§12.7"):
            self.assertTrue(pravapis.exists(ref), ref)
        for ref in ("12.9", "99", "pravapis:12a", "", "§", "12.0", "0"):
            self.assertFalse(pravapis.exists(ref), ref)
        self.assertEqual(pravapis.label("12"), "§ 12")
        self.assertEqual(pravapis.label("pravapis:§12.7"), "§ 12 п. 7")
        with self.assertRaises(ValueError):
            pravapis.excerpt("12.9")
        with self.assertRaises(ValueError):
            pravapis.excerpt("99")

    def test_every_trigger_ref_exists(self):
        for tid, _, refs, _ in pravapis.TRIGGERS:
            for ref in refs:
                self.assertTrue(pravapis.exists(ref), f"{tid}: {ref}")


class TriggerTest(unittest.TestCase):
    def test_every_trigger_has_examples(self):
        self.assertEqual(set(EXAMPLES), {tid for tid, *_ in pravapis.TRIGGERS})

    def test_examples(self):
        for tid, (yes, no) in EXAMPLES.items():
            for word in yes:
                self.assertIn(tid, ids(word), f"{tid} мусіць спрацаваць на «{word}»")
            for word in no:
                self.assertNotIn(tid, ids(word), f"{tid} не мусіць спрацаваць на «{word}»")

    def test_run(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(pravapis.run(["Аль-Ды"], short=True), 0)
            self.assertEqual(pravapis.run(["12.9"]), 1)
        text = out.getvalue()
        self.assertIn("§ 12 п. 7", text)
        self.assertIn("§ 25 п. 2", text)
        self.assertNotIn("Дадэ, Дэфо", text)          # --short: без тэксту пункта


class GlossaryTest(unittest.TestCase):
    def data(self, **entry):
        return {"characters": {"Al-Di": {"bel": "Аль-Ды", **entry}}}

    def test_listed_without_decision(self):
        todo = glossary.pravapis_todo(self.data(), wiki_names=set(), common=set())
        self.assertEqual(todo, [("characters", "Al-Di", "Аль-Ды", ["12.7", "25.2"])])

    def test_decision_in_sources(self):
        for src in ("pravapis:§12.7", "https://be.wikipedia.org/wiki/X"):
            self.assertEqual(glossary.pravapis_todo(self.data(sources=[src]), wiki_names=set(), common=set()), [])

    def test_wiki_dictionary_counts(self):
        self.assertEqual(glossary.pravapis_todo(self.data(), wiki_names={"аль-ды"}, common=set()), [])

    def test_wiki_title_without_disambiguation(self):
        from unittest import mock
        fake = {"entries": {"en:Peter": {"be": "Аль-Ды (горад)"}}, "aliases": {}}
        with mock.patch("belloc.wiki.load", return_value=fake):
            self.assertIn("аль-ды", glossary._wiki_names())

    def test_validate_without_docs(self):
        from unittest import mock
        with mock.patch.object(pravapis, "available", return_value=False):
            self.assertEqual(glossary.validate(self.data(sources=["pravapis:§12.9"])), [])

    def test_common_words_skipped(self):
        data = {"places": {"a": {"bel": "Оперны Тэатр"}, "b": {"bel": "Тэатр Дэсандра"}}}
        todo = glossary.pravapis_todo(data, wiki_names=set(), common={"тэатр", "оперны"})
        self.assertEqual([en for _, en, _, _ in todo], ["b"])

    def test_only_names(self):
        data = {"terms": {"x": {"bel": "тэлефон"}, "y": {"bel": "гл. x"}, "z": {"bel": ""}}}
        self.assertEqual(glossary.pravapis_todo(data, wiki_names=set(), common=set()), [])

    def test_validate_sources(self):
        self.assertEqual(glossary.validate(self.data(sources=["pravapis:§12.7"])), [])
        errors = glossary.validate(self.data(sources=["pravapis:§12.9"]))
        self.assertEqual(len(errors), 1)
        self.assertIn("pravapis:§12.9", errors[0])
        self.assertEqual(len(glossary.validate(self.data(sources=["§12.7"]))), 1)

    def test_render(self):
        text = glossary.render_pravapis([("characters", "Al-Di", "Аль-Ды", ["12.7"])], "Гульня")
        self.assertIn("| characters | Al-Di | Аль-Ды | § 12 п. 7 |", text)
        self.assertTrue(text.endswith("\n"))


if __name__ == "__main__":
    unittest.main()
