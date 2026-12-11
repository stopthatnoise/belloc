"""Віды праектаў у config: гульні і кнігі, шляхі і пошук па імені.

    python -X utf8 -m unittest discover -s tests
"""
import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "core"))

from belloc import config  # noqa: E402


def _write(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f)


class KindsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("BELLOC_LOCAL")
        os.environ["BELLOC_LOCAL"] = self.tmp.name
        self.addCleanup(self._restore)

    def _restore(self):
        if self.old is None:
            os.environ.pop("BELLOC_LOCAL", None)
        else:
            os.environ["BELLOC_LOCAL"] = self.old

    def test_registry(self):
        self.assertEqual(set(config.KINDS), {"games", "books"})
        self.assertEqual(config.GAME.repo, config.GAMES)
        self.assertEqual(config.BOOK.repo, os.path.join(config.ROOT, "books"))

    def test_game_paths_unchanged(self):
        self.assertEqual(config.game_roots(),
                         [config.GAMES, os.path.join(self.tmp.name, "private", "games")])
        self.assertEqual(config.GAME.local("x"), os.path.join(self.tmp.name, "x"))

    def test_book_local_apart_from_games(self):
        self.assertEqual(config.BOOK.local("x"), os.path.join(self.tmp.name, "books", "x"))
        self.assertEqual(config.BOOK.roots()[1], os.path.join(self.tmp.name, "private", "books"))

    def test_private_book_found(self):
        d = os.path.join(self.tmp.name, "private", "books", "demo")
        _write(os.path.join(d, "book.json"), {"title": "Дэма"})
        self.assertIn("demo", config.BOOK.known())
        self.assertEqual(config.BOOK.resolve("demo"), d)
        self.assertEqual(config.BOOK.resolve(d), os.path.abspath(d))
        self.assertNotIn("demo", config.known_games())

    def test_book_is_not_a_game(self):
        d = os.path.join(self.tmp.name, "private", "books", "demo")
        _write(os.path.join(d, "book.json"), {})
        with self.assertRaises(SystemExit) as e:
            config.resolve(d)
        self.assertIn("гульня", str(e.exception))
        with self.assertRaises(SystemExit) as e:
            config.BOOK.resolve("nope")
        self.assertIn("кніга «nope» не знойдзена", str(e.exception))
        with self.assertRaises(SystemExit) as e:          # кніга пад камандай гульні — падказка
            config.GAME.resolve("demo")
        self.assertIn("«demo» — кніга: python -m belloc book", str(e.exception))

    def test_kind_of(self):
        d = os.path.join(self.tmp.name, "p")
        os.makedirs(d)
        self.assertIsNone(config.kind_of(d))
        _write(os.path.join(d, "book.json"), {})
        self.assertIs(config.kind_of(d), config.BOOK)
        _write(os.path.join(d, "game.json"), {})
        self.assertIsNone(config.kind_of(d))     # абодва канфігі — неадназначна

    def test_reserved_game_ids_refused(self):
        # local/books/ — кнігі, local/keys/ — ключ каталога: гульня з такім id сутыкнулася б з імі
        for gid in ("books", "keys", "dicts", "private"):
            with self.subTest(gid):
                d = os.path.join(self.tmp.name, "private", "games", gid)
                _write(os.path.join(d, "game.json"), {"name": "x", "engine": "x"})
                with self.assertRaises(SystemExit) as e:
                    config.load(gid)
                self.assertIn("імя занятае", str(e.exception))
                with self.assertRaises(SystemExit):
                    config.load(d)

    def test_book_id_not_reserved(self):
        # кнігі ляжаць у local/books/<id>/ — ім гэтыя імёны не перашкаджаюць
        d = os.path.join(self.tmp.name, "private", "books", "keys")
        _write(os.path.join(d, "book.json"), {})
        self.assertEqual(config.BOOK.resolve("keys"), d)

    def test_repo_games_not_reserved(self):
        self.assertFalse(set(config.known_games()) & config.reserved_local())


if __name__ == "__main__":
    unittest.main()
