"""Даведнік для пачкі (core/belloc/batch_context.py) на выдуманых радках.

    python -X utf8 -m unittest discover -s tests
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import batch, batch_context, config, tables, wiki  # noqa: E402

EN = {"ui": {"1": "War declared", "2": "Declare a [holy_war|E]", "3": "Castle",
             "4": "Open the castle gates", "5": "The Holy Wars of your realm", "6": "Castle",
             "7": "Cow"},
      "nick": {"n1": "Cow"}}
BATCHES = {"a": {"wave": 1, "rows": [{"table": "ui", "match": "^(1|3)$"}, {"table": "nick"}]},
           "b": {"wave": 1, "rows": [{"table": "ui"}]}}
GLOSSARY = {"terms": {"Holy War": {"bel": "святая вайна", "gender": "ж"},
                      "your": {"bel": "ваш"}, "Duchy": {"bel": "герцагства"}}}
TERMS_A = """# a
| арыгінал | bel | дзе | чаму |
|---|---|---|---|
| Gate / Portcullis (брама) | брама | ui | |
| Tower | вежа | ui | |
"""
WIKI = {"entries": {"en:Holy war (Islam)": {"be": "Джыхад", "desc": "", "note": "", "checked": "2026-12-12"},
                    "en:Hadith": {"be": "Хадзіс", "desc": "", "note": "", "checked": "2026-12-12"}},
        "aliases": {}}


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False)


class ContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        game = os.path.join(self.tmp, "games", "demo")
        write_json(os.path.join(game, "game.json"),
                   {"name": "Demo", "engine": "test", "source_lang": "en", "hint_lang": None})
        write_json(os.path.join(game, "batches.json"), BATCHES)
        write_json(os.path.join(game, "glossary.json"), GLOSSARY)
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        self.loc = config.load(game)
        write_json(os.path.join(self.loc.source, "en.json"), EN)
        self.wiki_file = wiki.FILE
        wiki.FILE = os.path.join(self.tmp, "wikipedia.json")
        write_json(wiki.FILE, WIKI)
        with redirect_stdout(io.StringIO()):
            tables.sync(self.loc)
            batch.export(self.loc, ["a", "b"])
        a = tables.read_csv(batch.work_path(self.loc, "a"))
        for r in a:
            r["bel"] = {"1": "Вайна абвешчана", "3": "Замак", "n1": "Блыха"}[r["key"]]
        tables.write_csv(batch.work_path(self.loc, "a"), a, batch.fields(self.loc))
        with open(os.path.join(self.loc.work, "a.terms.md"), "w", encoding="utf-8") as f:
            f.write(TERMS_A)

    def tearDown(self):
        wiki.FILE = self.wiki_file
        os.environ.pop("BELLOC_LOCAL", None)
        shutil.rmtree(self.tmp)

    def context(self):
        with redirect_stdout(io.StringIO()) as out:
            batch_context.run(self.loc, ["b"])
        self.assertIn("context-b.md", out.getvalue())
        with open(os.path.join(self.loc.build, "context-b.md"), encoding="utf-8") as f:
            return f.read()

    def section(self, text, title):
        part = text.split(f"## {title}", 1)[1]
        return part.split("\n## ", 1)[0]

    def test_glossary_only_what_is_in_batch(self):
        gl = self.section(self.context(), "Гласарый")
        self.assertIn("| Holy War | святая вайна | ж |", gl)
        self.assertIn("| 2 |", gl)                     # [holy_war|E] і «Holy Wars» (мн. лік)
        self.assertNotIn("Duchy", gl)                  # у пачцы няма
        self.assertNotIn("your", gl)                   # службовае слова — не тэрмін

    def test_terms_from_other_batches(self):
        tm = self.section(self.context(), "Рашэнні")
        self.assertIn("`a` ×1: Gate / Portcullis (брама) | брама", tm)   # gates — мн. лік
        self.assertNotIn("Tower", tm)

    def test_exact_and_short_translations(self):
        text = self.context()
        exact = self.section(text, "Ужо перакладзена")
        self.assertIn("ui / `6` → Замак", exact)        # такі самы арыгінал, як у пачцы a
        short = self.section(text, "Кароткія")
        self.assertIn("- Castle → Замак", short)        # «castle gates» — у тэксце

    def test_one_word_only_from_same_table(self):
        """«Cow» у мянушках (Блыха) — не пераклад «Cow» у інтэрфейсе: адно слова — толькі з той
        самай табліцы; Castle (той самай табліцы ui) — і далей гатовы пераклад."""
        text = self.context()
        self.assertNotIn("Блыха", text)
        self.assertIn("ui / `6` → Замак", self.section(text, "Ужо перакладзена"))

    def test_wiki(self):
        wk = self.section(self.context(), "Вікіпедыя")
        self.assertIn("Holy war (Islam) → Джыхад", wk)  # загаловак без удакладнення ў дужках
        self.assertNotIn("Хадзіс", wk)

    def test_no_game_text_outside_local(self):
        self.context()
        self.assertTrue(os.path.join(self.loc.build, "context-b.md").startswith(self.loc.local))


if __name__ == "__main__":
    unittest.main()
