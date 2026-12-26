"""Epic Games Store: маніфесты лаўнчара Epic на штучных файлах, каталог, пошук і запуск у лаўнчары."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = os.path.dirname(__file__)
for folder in ("core", "installer", "launcher"):
    sys.path.insert(0, os.path.join(HERE, "..", folder))

from belloc import catalog, config, epic, payload, release, steam  # noqa: E402
from belloc.engines import paradox  # noqa: E402
import games  # noqa: E402
import run as installer  # noqa: E402
from test_launcher import Fixture  # noqa: E402

DATA_DIRS = epic.data_dirs                  # у тэстах падмяняецца
NS = "c0ffee00c0ffee00c0ffee00c0ffee00"
IDS = {"namespace": NS, "slug": "demo-game"}


class Manifests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / "Data" / "Manifests"
        self.folder.mkdir(parents=True)
        self.game = self.root / "Гульні" / "Demo"
        self.game.mkdir(parents=True)
        dirs = patch.object(epic, "data_dirs", return_value=[str(self.root / "Data")])
        dirs.start()
        self.addCleanup(dirs.stop)
        self.log = self.root / "installations.jsonl"
        self.enterContext(patch.object(epic, "journal_path", return_value=str(self.log)))

    def manifest(self, name="a", **changes):
        data = {"FormatVersion": 0, "AppName": "DemoApp", "MainGameAppName": "DemoApp", "CatalogNamespace": NS,
                "CatalogItemId": "item1", "DisplayName": "Demo", "InstallLocation": str(self.game),
                "bIsIncompleteInstall": False, "AppVersionString": "1.0"}
        data.update(changes)
        (self.folder / f"{name}.item").write_text(json.dumps(data), encoding="utf-8")

    def test_finds_installed_game(self):
        self.manifest()
        self.assertEqual(epic.installed_apps(), {NS: [{"namespace": NS, "item": "item1", "app": "DemoApp",
                                                       "dir": str(self.game)}]})
        self.assertEqual(epic.find_game(NS), str(self.game))
        self.assertIsNone(epic.find_game("other"))
        self.assertIsNone(epic.find_game(None))
        self.assertTrue(epic.installed())

    def test_skips_what_is_not_a_playable_game(self):
        for name, changes in {
            "дадатак": {"AppName": "DemoDlc"},
            "не дастаўленая": {"bIsIncompleteInstall": True},
            "папкі няма": {"InstallLocation": str(self.root / "няма")},
            "адносны шлях": {"InstallLocation": "Demo"},
            "нуль у шляху": {"InstallLocation": str(self.game) + "\0"},
            "шлях не тэкст": {"InstallLocation": 5},
            "чужое ў ID": {"CatalogItemId": "x?action=launch&y="},
            "ID з прабелам": {"AppName": "a b", "MainGameAppName": "a b"},
            "пусты namespace": {"CatalogNamespace": ""},
        }.items():
            with self.subTest(name):
                self.manifest(**changes)
                self.assertEqual(epic.installed_apps(), {})

    def test_broken_files_do_not_hide_others(self):
        (self.folder / "1.item").write_text("{", encoding="utf-8")
        (self.folder / "2.item").write_text("[]", encoding="utf-8")
        (self.folder / "3.item").write_bytes(b"\xff\xfe\x00")
        (self.folder / "4.item").write_text("[" * 100000, encoding="utf-8")
        (self.folder / "5.item").write_bytes(b" " * (epic.MAX_MANIFEST + 1))
        (self.folder / "6.item").mkdir()
        self.manifest("7")
        self.manifest("8")                                  # той жа каталог двойчы
        self.assertEqual(len(epic.installed_apps()[NS]), 1)

    def test_urls(self):
        game = {"namespace": NS, "item": "item1", "app": "DemoApp"}
        self.assertEqual(epic.launch_url(game),
                         f"com.epicgames.launcher://apps/{NS}%3Aitem1%3ADemoApp?action=launch&silent=true")
        self.assertIsNone(epic.launch_url({**game, "app": "a&b"}))
        self.assertIsNone(epic.launch_url({}))
        self.assertEqual(epic.page_url("demo-game"), "https://store.epicgames.com/p/demo-game")
        for bad in (None, "", "../x", "a/b", "A b"):
            self.assertIsNone(epic.page_url(bad), bad)

    def test_ids(self):
        self.assertEqual(epic.ids(IDS), IDS)
        self.assertEqual(epic.ids({"namespace": NS, "slug": "../x"}), {"namespace": NS, "slug": None})
        for bad in (None, 5, {}, {"namespace": "a/b"}, {"namespace": 7}):
            self.assertIsNone(epic.ids(bad), bad)

    def test_other_systems(self):
        with patch.object(epic.sys, "platform", "linux"):
            self.assertEqual(DATA_DIRS(), [])


class Journal(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(epic, "data_dirs", return_value=[str(root)]))
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(root)))
        self.log = root / "com.epicgames.eglv2" / "installations.jsonl"
        self.log.parent.mkdir()
        with patch.object(epic.sys, "platform", "win32"):
            self.assertEqual(epic.journal_path(), str(self.log))
        self.enterContext(patch.object(epic, "journal_path", return_value=str(self.log)))
        self.game = root / "Тэст"
        self.game.mkdir()
        (self.game / "Run.exe").touch()
        self.row = dict(installationId="one", namespace=NS, itemId="item", artifactId="app",
                        complete=True, platform="Windows", dir=str(self.game), launchExecutable="Run.exe")

    def write(self, *rows, version=1):
        data = ({"version": version, "entries": 1}, *rows)
        self.log.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in data),
                            encoding="utf-8-sig", newline="\r\n")

    def test_move_then_delete(self):
        self.assertFalse(epic.installed())
        second = dict(self.row, installationId="two", artifactId="new")
        self.write(self.row, dict(installationId="one", deleted=True), dict(second, complete=False), second)
        self.assertTrue(epic.installed())
        self.assertEqual(epic.installed_apps(), {NS: [dict(namespace=NS, item="item", app="new", dir=str(self.game))]})
        self.write(self.row, dict(installationId="one", deleted=True))
        self.assertEqual(epic.installed_apps(), {})

    def test_invalid_last_state_does_not_restore_previous_installation(self):
        for field, value in (("complete", False), ("complete", 1), ("platform", "Mac"), ("artifactId", "a:b"),
                             ("dir", "relative"), ("dir", "//host/share"), ("launchExecutable", "../Run.exe"),
                             ("launchExecutable", "other.exe"), ("launchExecutable", str(self.game / "Run.exe"))):
            with self.subTest(field=field, value=value):
                self.write(self.row, dict(self.row, **{field: value}))
                self.assertIsNone(epic.find_game(NS))

    def test_partial_or_unknown_log(self):
        for tail in (b"{", b"[]", b'{"deleted":true}', b"\xff"):
            self.write(self.row)
            with self.log.open("ab") as f:
                f.write(tail)
            self.assertEqual(epic.installed_apps(), {})
        self.write(self.row, version=2)
        self.assertEqual(epic.installed_apps(), {})
        self.write(self.row)
        with patch.object(epic, "MAX_JOURNAL", 32):
            self.assertEqual(epic.installed_apps(), {})

    def test_prefer_journal_over_duplicate_manifest(self):
        folder = self.game.parent / "Manifests"
        folder.mkdir()
        old = dict(AppName="old", CatalogNamespace=NS, CatalogItemId="old", InstallLocation=str(self.game))
        (folder / "old.item").write_text(json.dumps(old), encoding="utf-8")
        self.write(self.row)
        game, = epic.installed_apps()[NS]
        self.assertEqual(game["app"], "app")
        self.log.unlink()
        self.assertEqual(epic.installed_apps()[NS][0]["app"], "old")


class EpicInLauncher(Fixture):
    """Тая ж гульня paradox, што ў тэстах лаўнчара, але ў каталогу яна — з Epic."""

    def setUp(self):
        super().setUp()
        self.found = {NS: [{"namespace": NS, "item": "item1", "app": "DemoApp", "dir": self.gamedir}]}
        self.write_catalog({**self.entry(), "stores": {"epic": IDS}})

    def scan(self, apps=None, found=None):
        return games.scan(catalog.fetch(self.cat), apps or {}, self.found if found is None else found)

    def test_scan_install_and_launch(self):
        row, = self.scan()
        self.assertEqual((row["dir"], row["buildid"], row["state"]), (self.gamedir, None, "none"))
        self.assertEqual(games.action(row), "install")
        games.install(row, log=lambda *_: None)
        self.assertEqual(row["state"], "installed")
        self.assertEqual(games.launch_url(row),
                         f"com.epicgames.launcher://apps/{NS}%3Aitem1%3ADemoApp?action=launch&silent=true")
        self.assertEqual(games.store_page(row["entry"]), ("Epic", "https://store.epicgames.com/p/demo-game"))
        games.remove(row, log=lambda *_: None)
        self.assertEqual(row["state"], "none")

    def test_wrong_folder_is_not_offered(self):
        with tempfile.TemporaryDirectory() as other:
            wrong = {**self.found[NS][0], "dir": other}
            self.assertEqual(self.scan(found={NS: [wrong]}), [])
            row, = self.scan(found={NS: [wrong, *self.found[NS]]})
            self.assertEqual(row["dir"], self.gamedir)

    def test_steam_goes_first(self):
        self.write_catalog({**self.entry(), "stores": {"steam": 7, "epic": IDS}})
        row, = self.scan(self.apps)
        self.assertIsNone(row["epic"])
        self.assertEqual(games.launch_url(row), "steam://rungameid/7")
        self.assertEqual(games.store_page(row["entry"])[0], "Steam")
        row, = self.scan()                                  # у Steam яе няма — бярэм з Epic
        self.assertTrue(games.launch_url(row).startswith("com.epicgames.launcher://"))

    def test_manual_folder_has_no_launch_button(self):
        games.remember("demo", self.gamedir)
        row, = self.scan(found={})
        self.assertIsNone(games.launch_url(row))

    def test_bad_ids_in_catalog_are_dropped(self):
        self.write_catalog({**self.entry(), "stores": {"steam": 7, "epic": {"namespace": "a b"}}})
        entry = catalog.fetch(self.cat)["games"]["demo"]
        self.assertEqual(entry["stores"], {"steam": 7, "epic": None})
        self.assertEqual(len(self.scan(self.apps)), 1)

    def test_catalog_and_payload_carry_ids(self):
        self.loc.raw["epic"] = IDS
        self.loc.raw["release"]["version"] = "0.9.0"
        path = os.path.join(self.tmp, "new.json")
        with redirect_stdout(io.StringIO()), patch.object(catalog, "steam_header", return_value=None), \
                patch.object(catalog, "key_path", return_value=os.path.join(self.tmp, "няма")):
            _, entry = catalog.publish(self.loc, path)
        self.assertEqual(entry["stores"], {"steam": 7, "epic": IDS})
        self.assertEqual(payload.build_payload(self.loc, paradox)["epic"], IDS)
        self.loc.raw["epic"] = {"namespace": NS}
        with self.assertRaisesRegex(SystemExit, "namespace і slug"):
            _ = self.loc.epic

    def test_config_and_installer_find_the_game(self):
        self.loc.raw["epic"] = IDS
        loc = config.Loc(id="demo", dir=self.loc.dir, local=self.loc.local, name="Demo", engine="paradox",
                         raw=self.loc.raw)
        with patch.object(epic, "installed_apps", return_value=self.found), \
                patch.object(steam, "find_game", return_value=(None, None)):
            self.assertEqual(loc.game_dir, self.gamedir)
            src = os.path.join(self.tmp, "exe", "payload.json")
            os.makedirs(os.path.dirname(src))
            with open(src, "w", encoding="utf-8") as f:
                json.dump(payload.dump(release.release_payload(self.loc, paradox)), f, ensure_ascii=False)
            out = io.StringIO()
            with redirect_stdout(out):
                installer.main(["--yes", "--install"], src, self.cat)
        self.assertIn(f"Гульня: {self.gamedir}", out.getvalue())
        self.assertTrue(paradox.installed(self.gamedir, self.entry()["probe"]))


if __name__ == "__main__":
    unittest.main()
