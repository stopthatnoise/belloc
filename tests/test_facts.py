"""Рэестр фактаў local/<гульня>/facts.json (facts.py).

    python -X utf8 -m unittest discover -s tests
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc import cli, config, facts, tables  # noqa: E402

FACT = {"unit": "places/lake", "kind": "place", "claim": "Ozero — гэта Нарач?",
        "status": "confirmed", "decision": "Нарач", "sources": ["https://be.wikipedia.org/wiki/Нарач"],
        "source_quote": "Lake Ozero", "translation_quote": "возера Нарач"}


def dump(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


class ValidateTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(facts.validate([FACT]), [])

    def test_open_needs_no_source(self):
        self.assertEqual(facts.validate([{**FACT, "status": "open", "sources": []}]), [])

    def test_confirmed_needs_a_source(self):
        self.assertEqual(len(facts.validate([{**FACT, "sources": []}])), 1)

    def test_sources_are_https(self):
        self.assertEqual(len(facts.validate([{**FACT, "sources": ["http://example.org"]}])), 1)

    def test_unknown_status_and_kind(self):
        self.assertEqual(len(facts.validate([{**FACT, "status": "done", "kind": "rumour"}])), 2)

    def test_unit_and_claim_required(self):
        self.assertEqual(len(facts.validate([{"status": "open"}])), 2)


class ReviewTest(unittest.TestCase):
    units = {"places/lake": ("Over the Lake Ozero.", "Над возерам   Нарач.")}

    def test_fresh_quotes(self):
        # прабелы і рэгістр не робяць цытату састарэлай
        r = facts.review([{**FACT, "translation_quote": "Возерам Нарач"}], self.units)
        self.assertEqual(r[0]["stale_quotes"], [])
        self.assertEqual(r[0]["source_context"], "Over the Lake Ozero.")

    def test_changed_translation_is_stale(self):
        r = facts.review([{**FACT, "translation_quote": "возера Свір"}], self.units)
        self.assertEqual(r[0]["stale_quotes"], ["translation_quote"])

    def test_unknown_unit_is_stale(self):
        r = facts.review([{**FACT, "unit": "places/gone"}], self.units)
        self.assertEqual(r[0]["stale_quotes"], ["unit"])

    def test_pending_hides_fresh_confirmed(self):
        records = [{**FACT, "translation_quote": "Нарач"}, {**FACT, "status": "open", "sources": []}]
        self.assertEqual([r["status"] for r in facts.review(records, self.units, pending=True)], ["open"])


class GameTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        game = os.path.join(self.tmp, "games", "demo")
        dump(os.path.join(game, "game.json"), {"name": "Demo", "engine": "csv-folder", "hint_lang": None})
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        self.loc = config.load(game)
        dump(os.path.join(self.loc.source, "en.json"), {"places": {"lake": "Over the Lake Ozero."}})
        tables.write_csv(os.path.join(self.loc.translation, "places.csv"),
                         [{"key": "lake", "src_hash": tables.src_hash("Over the Lake Ozero."),
                           "bel": "Над возерам Нарач.", "note": ""}], tables.REPO_COLS)

    def tearDown(self):
        os.environ.pop("BELLOC_LOCAL", None)
        shutil.rmtree(self.tmp)

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main(["facts", self.loc.dir, *args])
        return code, out.getvalue()

    def test_table_units(self):
        self.assertEqual(facts.table_units(self.loc),
                         {"places/lake": ("Over the Lake Ozero.", "Над возерам Нарач.")})

    def test_cli_fresh(self):
        dump(self.loc.local_path("facts.json"), [{**FACT, "translation_quote": "возерам Нарач"}])
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["unit"], "places/lake")

    def test_cli_stale(self):
        dump(self.loc.local_path("facts.json"), [{**FACT, "translation_quote": "возерам Свір"}])
        self.assertEqual(self.run_cli()[0], 1)

    def test_cli_without_registry(self):
        self.assertEqual(self.run_cli()[0], 0)

    def test_registry_absent_does_not_read_source(self):
        with open(os.path.join(self.loc.source, "en.json"), "w", encoding="utf-8") as f:
            f.write("{зламана")
        self.assertEqual(self.run_cli()[0], 0)

    def test_without_extract_source_quotes_are_not_stale(self):
        os.remove(os.path.join(self.loc.source, "en.json"))
        dump(self.loc.local_path("facts.json"), [{**FACT, "translation_quote": "возерам Нарач"}])
        code, out = self.run_cli()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)[0]["stale_quotes"], [])

    def test_translation_quote_from_csv_placeholders(self):
        # from_original: у CSV заглушка, у гульні — кавалак арыгінала; цытуюць з CSV
        self.loc.raw["from_original"] = r"\{\d+\}|\[\]"
        dump(os.path.join(self.loc.source, "en.json"), {"places": {"lake": "Lake {0}."}})
        tables.write_csv(os.path.join(self.loc.translation, "places.csv"),
                         [{"key": "lake", "src_hash": tables.src_hash("Lake {0}."),
                           "bel": "Возера [].", "note": ""}], tables.REPO_COLS)
        units = facts.table_units(self.loc)
        self.assertEqual(units["places/lake"], ("Lake {0}.", "Возера []."))

    def test_broken_json_is_a_message(self):
        with open(self.loc.local_path("facts.json"), "w", encoding="utf-8") as f:
            f.write('[{"unit": "places/lake",}]')
        with self.assertRaises(SystemExit) as e:
            self.run_cli()
        self.assertIn("радок 1", str(e.exception.code))

    def test_quote_must_be_a_string(self):
        self.assertEqual(len(facts.validate([{**FACT, "translation_quote": ["возера"]}])), 1)


if __name__ == "__main__":
    unittest.main()
