"""Параўнанне слоўнікавых праверак на сінтэтычных табліцах."""

import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from belloc import cli, lint, tables
from belloc.lint.compare import compare


def unknown(words, dictionary):
    if dictionary == "be":
        return words - {"снег"}
    return words - {"снежыць"}


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(lint, "hunspell_unknown", side_effect=unknown))
        self.enterContext(patch.object(lint, "PARADOX", False))
        self.enterContext(patch.object(lint, "TAG_RE", lint.DEFAULT_TAG_RE))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.game = root / "demo"
        self.local = root / "local" / "demo"
        self.game.mkdir()
        self.local.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, BELLOC_LOCAL=str(self.local.parent)))
        self.enterContext(patch("belloc.dicts.lint_args", return_value=["--dict", "be", "--ru-dict", "ru"]))
        self.write(self.game / "game.json", {"name": "Demo", "engine": "csv-folder",
                                             "lint_args": ["--paradox"]})
        self.write(self.game / "glossary.json", {"terms": {"A": "Снег", "B": "Снежа"}})
        self.write(self.local / "glossary.local.json",
                   {"terms": {"C": {"bel": "Снежык", "alt": ["Ве́тра"]}}})
        (self.game / "lint_allow.txt").write_text("снежанка\nснежны*\n", encoding="utf-8", newline="\n")

    @staticmethod
    def write(path, data):
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")

    def table(self, name, texts):
        rows = [dict(key=str(i), bel=text, src_hash="same", note="") for i, text in enumerate(texts)]
        tables.write_csv(str(self.game / "translation" / (name + ".csv")), rows, tables.REPO_COLS)

    def run_compare(self, *args):
        with redirect_stdout(io.StringIO()):
            return cli.main(["lint", str(self.game), "--compare-glossary", *args])

    def test_all_keys_without_source_and_both_layers(self):
        self.table("ui/a", ["Снежыккі Снежыккі снежыккі снежыць", "Снежыккі", "  "])
        self.table("dialog", ["Снежыккі Ветрык [Ветразь] снег", "снежныч снежанка"])
        build = self.local / "build"
        build.mkdir()
        for name in ("pairs.json", "lint_report.md"):
            (build / name).write_bytes(b"old")
        self.assertEqual(self.run_compare("--max-print", "0"), 0)
        data = json.loads((build / "lint_compare.json").read_text("utf-8"))
        self.assertEqual((data["segments"], data["affected"]), (4, 3))
        extra = {entry["word"]: entry for entry in data["extra"]}
        self.assertEqual(set(extra), {"снежыккі", "снежыць", "ветрык"})
        self.assertEqual(extra["снежыць"]["check"], "ruwords")
        self.assertEqual(extra["ветрык"]["check"], "names")
        self.assertEqual(extra["ветрык"]["terms"], ["Ве́тра"])
        word = extra["снежыккі"]
        self.assertEqual(word["check"], "spell")
        self.assertEqual(word["stem"], "снежык")
        self.assertEqual([(r["table"], r["key"]) for r in word["rows"]],
                         [("dialog", "0"), ("ui/a", "0"), ("ui/a", "1")])
        self.assertIn("снежыккі", (build / "lint_compare.md").read_text("utf-8"))
        for name in ("pairs.json", "lint_report.md"):
            self.assertEqual((build / name).read_bytes(), b"old")

    def test_counts_match_two_separate_runs(self):
        segs = [lint.Segment("t", "1", None, "Снежкі снежкі снежыць снегам СНЕГ абвг Зоркі"),
                lint.Segment("t", "2", None, "Снежыкі снежны ветрык Дождж Дождж")]
        allow = lint.Allowlist()
        allow.add_glossary_stem("снежа")
        allow.add_glossary_stem("снег")
        allow.exact.add("снежны")
        enabled = {"spell", "names", "ruwords"}
        wl = {"снегам"}
        data = compare(segs, "be", "ru", allow, enabled, wl)
        for mode, current in [("normal", allow), ("strict", lint.Allowlist())]:
            current.exact.update(allow.exact)
            raw = lint.check_spell_and_ruwords(segs, "be", "ru", current, enabled, wl)
            for name in enabled:
                self.assertEqual(data["counts"][name][mode], sum(f.check == name for f in raw))
        self.assertEqual({e["word"] for e in data["extra"]}, {"снежкі", "снежыкі", "снежыць"})

    def test_no_hidden_forms_and_no_russian_dictionary(self):
        self.table("t", ["сонца"])
        with patch("belloc.dicts.lint_args", return_value=["--dict", "be"]):
            self.run_compare()
        data = json.loads((self.local / "build/lint_compare.json").read_text("utf-8"))
        self.assertEqual(data["extra"], [])
        self.assertEqual(data["counts"]["spell"], {"normal": 1, "strict": 1, "extra": 0})
        self.assertNotIn("ruwords", data["counts"])

    def test_skip_term_check_keeps_stems_and_markup_rules(self):
        self.table("t", [".Test-<i>сне</i>жкі {снежок}", "Ветрык"])
        self.run_compare("--ink-prefix", "--skip", "glossary,names")
        data = json.loads((self.local / "build/lint_compare.json").read_text("utf-8"))
        self.assertNotIn("names", data["counts"])
        self.assertEqual([entry["word"] for entry in data["extra"]], ["снежкі"])
        self.assertNotIn(".Test-", data["extra"][0]["rows"][0]["context"])

    def test_standalone_csv_and_custom_report(self):
        self.table("t", ["Снежыккі"])
        report = self.local / "result.md"
        with redirect_stdout(io.StringIO()):
            lint.main(["--compare-glossary", "--dict", "be", "--glossary",
                       str(self.game / "glossary.json"), "--csv",
                       str(self.game / "translation/t.csv"), "--report", str(report)])
        self.assertTrue(report.is_file())
        data = json.loads(report.with_suffix(".json").read_text("utf-8"))
        self.assertEqual(data["extra"][0]["rows"][0]["key"], "0")
        self.assertEqual(data["extra"][0]["stem"], "снеж")

    def test_missing_inputs_are_not_clean_results(self):
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_compare()
            self.table("t", ["вецер"])
            with patch("belloc.dicts.lint_args", return_value=[]), self.assertRaises(SystemExit):
                self.run_compare()
            self.write(self.game / "glossary.json", {})
            self.write(self.local / "glossary.local.json", {})
            with self.assertRaises(SystemExit):
                self.run_compare()
        self.assertFalse((self.local / "build/lint_compare.json").exists())
