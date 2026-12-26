"""Штучныя табліцы для праверкі ўсталёўкі, абнаўлення і адкату."""
import codecs
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))

from belloc import engines, tables  # noqa: E402

engine = engines.get("seven-days-csv")


def sample(first="First", eol="\r\n", bom=True, extra=None):
    rows = [["Key", "russian", "NoTranslate", "english", "extra"],
            ["a", "падказка", "", first, 'a "quote", a comma'],
            ["b", "", "false", "Next", ""],
            ["c", "", "x", "Internal", ""],
            ["d", "", "0", "Last", ""]]
    f = io.StringIO(newline="")
    csv.writer(f, lineterminator=eol).writerows(rows + (extra or []))
    return (codecs.BOM_UTF8 if bom else b"") + f.getvalue().encode()


class SevenDays(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = Path(tmp.name) / "Гульня"
        self.path = self.game / engine.check_path({})
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(sample())
        self.orig = Path(str(self.path) + ".orig")
        self.mark = Path(str(self.path) + ".bel")
        self.p = {"strings": {"strings": {"a": 'Раз, "два"', "b": "Другі"}},
                  "src_hash": {"strings": {"a": tables.src_hash("First"), "b": tables.src_hash("Next")}}}
        self.loc = SimpleNamespace(game_dir=str(self.game), source=str(self.game.parent / "source"),
                                   steam_buildid=lambda: "123")

    def apply(self, out=None):
        return engine.apply(str(self.game), self.p, out=out, log=lambda *_: None)

    def restore(self):
        engine.restore(str(self.game), self.p, log=lambda *_: None)

    def snapshot(self):
        return {p.name: p.read_bytes() for p in self.path.parent.iterdir()}

    def test_lifecycle(self):
        for bom, newline in [(True, "\r\n"), (False, "\n")]:
            raw = sample(bom=bom, eol=newline)
            self.path.write_bytes(raw)
            self.assertFalse(engine.installed(self.game, {}))
            self.assertEqual(self.apply(), {"strings": 2, "stale": 0})
            self.assertTrue(engine.installed(self.game, {}))
            out = self.path.read_bytes()
            self.assertEqual(out, raw.replace(b"First", '"Раз, ""два"""'.encode())
                             .replace(b"Next", "Другі".encode()))
            self.assertEqual(self.orig.read_bytes(), raw)
            self.apply()
            self.assertEqual(self.path.read_bytes(), out)
            self.restore()
            self.restore()
            self.assertEqual(self.snapshot(), {self.path.name: raw})

    def test_extract_from_original(self):
        self.apply()
        engine.extract(self.loc)
        d = Path(self.loc.source)
        for name in ["en", "ru", "meta"]:
            self.assertNotIn(b"\r", (d / f"{name}.json").read_bytes())
        self.assertEqual(json.loads((d / "en.json").read_bytes())["strings"],
                         {"a": "First", "b": "Next", "d": "Last"})
        self.assertEqual(json.loads((d / "ru.json").read_bytes())["strings"]["a"], "падказка")

    def test_preview_and_untrusted_paths(self):
        before = self.snapshot()
        self.p[engine.SECTION] = {"path": "../../other"}
        out = self.game.parent / "preview"
        self.apply(str(out))
        self.assertIn("Другі", (out / engine.check_path(self.p)).read_text(encoding="utf-8-sig"))
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(SystemExit):
            self.apply(str(self.game))

    def test_updated_and_missing_rows(self):
        self.apply()
        raw = sample(first="Changed")
        self.path.write_bytes(raw)
        self.assertFalse(engine.installed(self.game, {}))
        self.p["strings"]["strings"].update({"c": "Ён", "missing": "Я", "d": "Без адбітка"})
        self.p["src_hash"]["strings"]["c"] = tables.src_hash("Internal")
        self.assertEqual(self.apply(), {"strings": 1, "stale": 4})
        self.assertEqual(self.path.read_bytes(), raw.replace(b"Next", "Другі".encode()))
        self.restore()
        self.assertEqual(self.path.read_bytes(), raw)

    def test_steam_update_then_restore(self):
        self.apply()
        self.path.write_bytes(sample("New"))
        self.restore()
        self.assertEqual(self.snapshot(), {self.path.name: sample("New")})

    def test_no_matches(self):
        self.p["src_hash"]["strings"].clear()
        with self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(self.snapshot(), {self.path.name: sample()})

    def test_invalid_csv(self):
        for data in [b"", b"\xff", b"Key,english\nx,y", sample(extra=[["bad"]]),
                     sample(extra=[["a", "", "", "Duplicate", ""]]), sample() + b'"bad']:
            self.path.write_bytes(data)
            with self.assertRaises(SystemExit):
                self.apply()
            self.assertEqual(self.snapshot(), {self.path.name: data})

    def test_protect_foreign_backup(self):
        self.orig.write_bytes(b"unrelated")
        before = self.snapshot()
        for operation in (self.apply, self.restore):
            with self.assertRaises(SystemExit):
                operation()
            self.assertEqual(self.snapshot(), before)

    def test_readback_failure(self):
        before = self.snapshot()
        with patch.object(engine, "_encode", return_value=sample("Invalid")):
            with self.assertRaises(SystemExit):
                self.apply()
        self.assertEqual(self.snapshot(), before)

    def test_steam_changes_file_during_render(self):
        render = engine._render

        def change(raw, p):
            self.path.write_bytes(sample("Patched"))
            return render(raw, p)

        with patch.object(engine, "_render", change), self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(self.snapshot(), {self.path.name: sample("Patched")})

    def test_keep_backup_when_file_is_missing(self):
        self.apply()
        self.path.unlink()
        before = self.snapshot()
        for op in (self.apply, self.restore):
            with self.assertRaises(SystemExit):
                op()
            self.assertEqual(self.snapshot(), before)

    def test_protect_columns_and_no_final_newline(self):
        self.path.write_bytes(sample().rstrip(b"\r\n"))
        self.apply()
        self.assertFalse(self.path.read_bytes().endswith(b"\n"))
        before = self.snapshot()
        for bad in ("", "a\r\nb", "a\0b", 7):
            self.p["strings"]["strings"]["a"] = bad
            with self.assertRaises(SystemExit):
                self.apply()
            self.assertEqual(self.snapshot(), before)

    def test_write_failure(self):
        replace = os.replace
        for reinstall in (False, True):
            if reinstall:
                self.apply()
                self.p["strings"]["strings"]["b"] = "Новы"
            before = self.snapshot()
            for fail in (self.path, self.mark):
                def locked(src, dst):
                    if dst == fail:
                        raise PermissionError("locked")
                    replace(src, dst)
                with patch.object(os, "replace", locked), self.assertRaises(SystemExit):
                    self.apply()
                self.assertEqual(self.snapshot(), before)

    def test_restore_failure(self):
        self.apply()
        before = self.snapshot()
        unlink = Path.unlink

        def locked(path, *args, **kwargs):
            if path == self.mark:
                raise PermissionError("locked")
            return unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", locked), self.assertRaises(SystemExit):
            self.restore()
        self.assertEqual(self.snapshot(), before)
