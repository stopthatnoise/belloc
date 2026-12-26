"""Каталог і лаўнчар на выдуманай гульні paradox: пакет перакладу, усталёўка з
каталога, метка belloc.json, «ёсць новая версія», «зляцеў», выдаленне, напамін у exe.

    python -X utf8 -m unittest discover -s tests
"""
import atexit
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "core"))
sys.path.insert(0, os.path.join(HERE, "..", "installer"))
sys.path.insert(0, os.path.join(HERE, "..", "launcher"))

from belloc import catalog, config, payload, release, tables  # noqa: E402
from belloc.engines import paradox  # noqa: E402
from belloc.engines.glacier import rpkg  # noqa: E402
from belloc.install import state  # noqa: E402
import games as launcher_games  # noqa: E402
import main as launcher  # noqa: E402
import run as installer  # noqa: E402

SEC = {"roots": ["game"], "langs": {"en": "english"}, "extract_langs": ["en"],
       "target": "russian", "replace_dir": "game/localization/replace/russian/bel"}
REL = {"title": "Беларускі пераклад Demo", "version": "1.0", "exe": "demo.exe", "file": "Demo_BE",
       "language_name": "Беларуская", "replaces": "Русский", "menu": "Налады",
       "contents": "{strings} радкоў.", "how": "Дадае папку."}

# ключ подпісу каталога — толькі для тэстаў; Fixture падстаўляе яго замест PUBLIC_KEY
KEYS = tempfile.mkdtemp()
atexit.register(shutil.rmtree, KEYS, True)
KEY = os.path.join(KEYS, "test-key.pem")
PUB = catalog.keygen(KEY)


def write_catalog_file(path: str, cat: dict, sign: bool = True):
    """catalog.json + подпіс тэставым ключом (лаўнчар правярае яго, як сапраўдны)."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cat, f, ensure_ascii=False)
    if sign:
        catalog.sign_file(path, KEY)


class GlacierStatusTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        rt = Path(tmp.name) / "Runtime"
        rt.mkdir()
        self.definition = rt / "packagedefinition.txt"
        self.patch = rt / "chunk1patch1.rpkg"
        for path in (self.definition, rt / "chunk0patch1.rpkg", self.patch):
            path.write_bytes(b"demo")
            rpkg.mark_ours(str(path))
        probe = {"glacier": {"runtime": "Runtime"}, "engine": "glacier", "version": "1.0"}
        state.write(tmp.name, probe, "launcher")
        self.row = {"dir": tmp.name, "supported": True,
                    "entry": {"engine": "glacier", "version": "1.0", "probe": probe}}

    def test_reset_patchlevel(self):
        self.assertIsNone(launcher_games.action(launcher_games.refresh(self.row)))
        self.definition.write_bytes(b"updated")
        self.assertEqual(launcher_games.action(launcher_games.refresh(self.row)), "reinstall")

    def test_missing_patch(self):
        self.patch.unlink()
        self.assertEqual(launcher_games.action(launcher_games.refresh(self.row)), "reinstall")

    def test_build_warning_uses_installed_translation(self):
        self.row["buildid"] = "20"
        self.row["entry"]["steam_buildid"] = "10"
        # Старая метка без зборкі перакладу — параўноўваем з каталогам.
        self.assertTrue(launcher_games.notes(launcher_games.refresh(self.row)))
        probe = self.row["entry"]["probe"]
        state.write(self.row["dir"], dict(probe, steam_buildid="20"), "belloc patch")
        self.assertEqual(launcher_games.notes(launcher_games.refresh(self.row)), [])
        self.row["buildid"] = "30"
        self.assertTrue(launcher_games.notes(self.row))
        # Калі патч зляцеў, метка больш не апісвае даступны пераклад.
        self.row["buildid"] = "20"
        self.definition.unlink()
        self.assertTrue(launcher_games.notes(launcher_games.refresh(self.row)))


class VersionTest(unittest.TestCase):
    def test_newer(self):
        self.assertTrue(catalog.newer("1.10", "1.9"))
        self.assertTrue(catalog.newer("1.1", "1.0"))
        self.assertFalse(catalog.newer("1.0", "1.0"))
        self.assertTrue(catalog.newer("1.0", None))

    def test_show_date(self):
        self.assertEqual(catalog.show_date("2026-10-31"), "31.10.2026")
        self.assertEqual(catalog.show_date("2026-1-5"), "05.01.2026")
        self.assertEqual(catalog.show_date(None), "")


class Fixture(unittest.TestCase):
    """Выдуманая гульня paradox, яе пакет і лакальны каталог (без тэстаў — для LauncherTest і AppTest)."""

    def setUp(self):
        self.real_key, catalog.PUBLIC_KEY = catalog.PUBLIC_KEY, PUB
        self.tmp = tempfile.mkdtemp()
        g = os.path.join(self.tmp, "game")
        yml = os.path.join(g, "game", "localization", "english", "menu_l_english.yml")
        os.makedirs(os.path.dirname(yml))
        with open(yml, "w", encoding="utf-8-sig", newline="\n") as f:
            f.write('l_english:\n START:0 "Start"\n')
        self.gamedir = g
        os.makedirs(os.path.join(g, "binaries"))
        open(os.path.join(g, "binaries", "demo.exe"), "w").close()     # па exe гульню пазнае выбар папкі
        game = os.path.join(self.tmp, "games", "demo")
        os.makedirs(game)
        with open(os.path.join(game, "game.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "Demo", "engine": "paradox", "steam_appid": 7, "paradox": SEC,
                       "release": REL, "credits": "Нейрапераклад."}, f)
        os.environ["BELLOC_LOCAL"] = os.path.join(self.tmp, "local")
        os.makedirs(os.path.join(self.tmp, "local", "demo"))
        with open(os.path.join(self.tmp, "local", "demo", "local.json"), "w") as f:
            json.dump({"game_dir": g}, f)
        self.loc = config.load(game)
        with redirect_stdout(io.StringIO()):
            paradox.extract(self.loc)
            tables.sync(self.loc)
        rows = tables.load_all(self.loc)["menu"]
        rows[0]["bel"] = "Пачаць"
        tables.save(self.loc, "menu", rows)
        # пакет і каталог — лакальныя файлы замест GitHub
        p = release.release_payload(self.loc, paradox)
        self.pkg = os.path.join(self.tmp, "demo-1.0.zip")
        catalog.build_package(p, self.pkg)
        self.cat = os.path.join(self.tmp, "catalog.json")
        self.write_catalog(catalog.entry(self.loc, p, self.pkg, self.pkg))
        self.apps = {7: {"dir": g, "buildid": None, "name": "Demo"}}
        os.environ["LOCALAPPDATA"] = os.path.join(self.tmp, "appdata")

    def tearDown(self):
        catalog.PUBLIC_KEY = self.real_key
        os.environ.pop("BELLOC_LOCAL", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_catalog(self, e, sign: bool = True):
        write_catalog_file(self.cat, {"schema": 1, "games": {"demo": e}}, sign)

    def entry(self):
        with open(self.cat, encoding="utf-8") as f:
            return json.load(f)["games"]["demo"]

    def run_launcher(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            code = launcher.main([*argv, "--catalog", self.cat], self.apps)
        return code, out.getvalue()


class LauncherTest(Fixture):
    def test_sort_games(self):
        games = [{"id": gid, "entry": {"name": name, "date": date, "added": added}, "row": None}
                 for gid, name, date, added in (("x", "Z", "2026-03-01", "2026-12-01"),
                                                 ("y", "A", "2026-03-01", None),
                                                 ("silver-pines", "b", "2026-04-01", None))]
        for mode, ids in (("name", ["y", "silver-pines", "x"]), ("date", ["silver-pines", "y", "x"]),
                          ("added", ["x", "silver-pines", "y"])):
            launcher_games.sort_items(games, mode)
            self.assertEqual([i["id"] for i in games], ids)

    def test_download_progress_and_limits(self):
        path = os.path.join(self.tmp, "bytes")
        data = bytes(450000)
        Path(path).write_bytes(data)
        seen = []
        self.assertEqual(catalog._get(path, 1, len(data), progress=seen.append), data)
        self.assertGreater(len(seen), 1)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], len(data))
        with self.assertRaises(ValueError):
            catalog._get(path, 1, len(data) - 1, progress=seen.append)
        row, = launcher_games.scan(catalog.fetch(self.cat), self.apps)
        stages = []
        launcher_games.install(row, log=lambda _: None, progress=lambda s, pct: stages.append((s, pct)))
        self.assertIn(("Спампоўванне", 100), stages)
        self.assertEqual([s for s, p in stages if p is None],
                         ["Спампоўванне", "Распакоўванне", "Усталёўка", "Праверка"])

    def test_history(self):
        path = os.path.join(self.tmp, "history.json")
        with redirect_stdout(io.StringIO()), patch.object(catalog, "steam_header", return_value=None), \
                patch.object(catalog, "key_path", return_value=KEY):
            for v in ("0.9.0", "1.0", "1.1", "1.1", "1.10"):
                self.loc.raw["release"].update(version=v, changes="Абнаўленне " + v)
                catalog.publish(self.loc, path)
        entry = catalog.fetch(path)["games"]["demo"]
        items = launcher_games.change_history("demo", entry)
        self.assertEqual([v for v, _, _ in items], ["1.10", "1.1", "1.0", "0.9.0"])
        self.assertEqual(items[1][2], "Абнаўленне 1.1")
        with self.assertRaises(SystemExit):
            launcher_games.change_history("../demo", entry)
        with patch.object(sys, "_MEIPASS", self.tmp, create=True):
            Path(self.tmp, "games", "demo", "CHANGELOG.md").write_text(
                "## 2.0\n\n- Яшчэ няма\n\n## 1.1 — 2026-01-03\n\n- Больш\n  звестак", encoding="utf-8")
            self.assertEqual(launcher_games.change_history("demo", entry)[1], ("1.1", "03.01.2026", "• Больш звестак"))

    def test_probe_without_row_data(self):
        """Запіс каталога не нясе тэксту і даных па радках — толькі тое, што трэба да спампоўкі."""
        probe = self.entry()["probe"]
        self.assertFalse(set(catalog.PROBE_DROP) & set(probe))
        self.assertIn("paradox", probe)

    def test_package_is_stable(self):
        p = release.release_payload(self.loc, paradox)
        again = os.path.join(self.tmp, "again.zip")
        catalog.build_package(p, again)
        self.assertEqual(catalog.sha256(again), catalog.sha256(self.pkg))
        e = self.entry()
        self.assertNotIn("strings", e["probe"])
        self.assertEqual(e["stores"], {"steam": 7})

    def test_install_update_remove(self):
        code, out = self.run_launcher("list")
        self.assertIn("Demo: пераклад не ўсталяваны; можна паставіць 1.0", out)
        self.assertEqual(self.run_launcher("install", "demo", "--yes")[0], 0)
        self.assertEqual(state.read(self.gamedir)["version"], "1.0")
        self.assertEqual(state.read(self.gamedir)["by"], "launcher")
        _, out = self.run_launcher("list")
        self.assertIn("усталяваны — 1.0", out)
        self.assertNotIn("новая версія", out)

        e = self.entry()
        self.write_catalog({**e, "version": "1.1"})
        _, out = self.run_launcher("list")
        self.assertIn("ёсць новая версія 1.1", out)

        # Steam затёр нашы файлы, а метка засталася
        shutil.rmtree(os.path.join(self.gamedir, "game", "localization", "replace"))
        _, out = self.run_launcher("list")
        self.assertIn("зляцеў", out)

        self.run_launcher("install", "demo", "--yes")
        self.assertEqual(self.run_launcher("remove", "demo", "--yes")[0], 0)
        self.assertIsNone(state.read(self.gamedir))
        self.assertFalse(paradox.installed(self.gamedir, e["probe"]))

    def test_newer_launcher_needed(self):
        e = self.entry()
        self.write_catalog({**e, "payload_schema": payload.SCHEMA + 1})
        _, out = self.run_launcher("list")
        self.assertIn("патрэбна новая версія лаўнчара", out)

    def test_windows_only_engine(self):
        """Рухавік толькі для Windows: на Linux лаўнчар папярэджвае і нічога не ставіць."""
        with patch.object(paradox, "WINDOWS_ONLY", True, create=True):
            for platform, action in (("win32", "install"), ("linux", None)):
                with patch.object(launcher_games.sys, "platform", platform):
                    row, = launcher_games.scan(catalog.fetch(self.cat), self.apps)
                    self.assertEqual(launcher_games.action(row), action)
                    told = any("толькі на Windows" in n for n in launcher_games.notes(row))
                    self.assertEqual(told, action is None)
                    self.assertEqual("можна паставіць" in launcher_games.describe(row), action is not None)
            with patch.object(launcher_games.sys, "platform", "linux"), \
                    self.assertRaisesRegex(SystemExit, "толькі на Windows"):
                launcher_games.install(row, log=lambda *_: None)
        self.assertFalse(paradox.installed(self.gamedir, self.entry()["probe"]))

    def test_bad_package_refused(self):
        e = self.entry()
        self.write_catalog({**e, "package": {**e["package"], "sha256": "0" * 64}})
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit):
            launcher.main(["install", "demo", "--yes", "--catalog", self.cat], self.apps)
        self.assertIsNone(state.read(self.gamedir))

    def test_installer_reminds_and_marks(self):
        p = release.release_payload(self.loc, paradox)
        path = os.path.join(self.tmp, "exe", "payload.json")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(payload.dump(p), f, ensure_ascii=False)
        e = self.entry()
        self.write_catalog({**e, "version": "1.2", "changes": "выпраўленні"})
        out = io.StringIO()
        with redirect_stdout(out):
            installer.main(["--game", self.gamedir, "--yes", "--install"], path, self.cat)
        self.assertIn("Ёсць новая версія перакладу: 1.2", out.getvalue())
        self.assertEqual(state.read(self.gamedir)["by"], "installer")
        with redirect_stdout(io.StringIO()):
            installer.main(["--game", self.gamedir, "--yes", "--uninstall"], path, self.cat)
        self.assertIsNone(state.read(self.gamedir))

    def test_others_and_folders(self):
        sys.path.insert(0, os.path.join(HERE, "..", "launcher"))
        import games
        with open(self.cat, encoding="utf-8") as f:
            cat = json.load(f)
        self.assertEqual(games.scan(cat, {}), [])
        self.assertEqual([o["id"] for o in games.others(cat, [])], ["demo"])
        self.assertEqual(games.match_folder(cat, self.gamedir), ["demo"])
        self.assertEqual(games.match_folder(cat, os.path.join(self.gamedir, "game")), [])   # не тая папка
        games.remember("demo", self.gamedir)
        self.assertEqual([r["dir"] for r in games.scan(cat, {})], [self.gamedir])
        self.assertEqual(games.others(cat, games.scan(cat, {})), [])
        self.assertEqual(games.store_url(7), "https://store.steampowered.com/app/7/")

    def test_no_network(self):
        self.assertIsNone(catalog.fetch(os.path.join(self.tmp, "missing.json")))

    def test_signature(self):
        e = self.entry()
        self.assertIn("demo", catalog.fetch(self.cat)["games"])
        self.write_catalog({**e, "version": "9.9"}, sign=False)        # стары подпіс, новы файл
        self.assertIsNone(catalog.fetch(self.cat))
        os.remove(self.cat + catalog.SIG)                                # подпісу няма
        self.assertIsNone(catalog.fetch(self.cat))
        self.write_catalog(e)
        catalog.PUBLIC_KEY = self.real_key                               # падпісаны не нашым ключом
        self.assertIsNone(catalog.fetch(self.cat))
        catalog.PUBLIC_KEY = PUB
        with open(self.cat + catalog.SIG, "wb") as f:
            f.write(b"not base64!")
        self.assertIsNone(catalog.fetch(self.cat))

    def write_with_launcher(self, launcher):
        write_catalog_file(self.cat, {"schema": 1, "launcher": launcher, "games": {"demo": self.entry()}})

    def test_launcher_field(self):
        page = f"{catalog.RELEASES}/tag/launcher-v9.9"
        ok = {"version": "9.9", "page": page, "changes": "новае",
              "package": {"url": f"{catalog.RELEASES}/download/launcher-v9.9/belloc-launcher_9.9.zip",
                          "sha256": "a" * 64, "size": 10}}
        self.assertEqual(catalog.launcher_info(ok)["package"]["size"], 10)
        for bad in (None, "0.3", {"version": "9.9"}, {**ok, "page": "http://evil.example/x"},
                    {**ok, "page": "file:///C:/x.exe"}, {**ok, "version": "9.9; rm"}):
            self.assertIsNone(catalog.launcher_info(bad), bad)
        bad_pkg = catalog.launcher_info({**ok, "package": {**ok["package"], "url": "https://evil.example/x.zip"}})
        self.assertNotIn("package", bad_pkg)                              # кнопка застаецца, пакета няма

        self.write_with_launcher(ok)
        cat = catalog.fetch(self.cat)
        self.assertEqual(catalog.launcher_update(cat, "0.3")["version"], "9.9")
        self.assertIsNone(catalog.launcher_update(cat, "9.9"))
        self.assertIsNone(catalog.launcher_update(cat, "10.0"))
        _, out = self.run_launcher("list")
        self.assertIn(f"Ёсць новы лаўнчар 9.9 (у вас {launcher_games.VERSION}): {page}", out)

        self.write_with_launcher({**ok, "page": "http://evil.example/x"})   # дзіўная спасылка — моўчкі
        self.assertIsNone(catalog.fetch(self.cat)["launcher"])
        _, out = self.run_launcher("list")
        self.assertNotIn("новы лаўнчар", out)
        self.write_with_launcher(None)                                       # каталог без лаўнчара
        _, out = self.run_launcher("list")
        self.assertNotIn("новы лаўнчар", out)

    def test_first_neural_version(self):
        path = os.path.join(self.tmp, "new.json")
        with self.assertRaisesRegex(SystemExit, "0.9.0"):
            catalog.publish(self.loc, path)
        self.assertFalse(os.path.exists(path))
        game = os.path.join(self.loc.dir, "game.json")
        del self.loc.raw["release"]["version"]
        with open(game, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.loc.raw, f)
        loc = config.load(self.loc.dir)
        self.assertEqual(release.release_payload(loc, paradox)["version"], "0.9.0")
        with redirect_stdout(io.StringIO()), patch.object(catalog, "steam_header", return_value=None), \
                patch.object(catalog, "key_path", return_value=KEY):
            self.assertEqual(catalog.publish(loc, path)[1]["version"], "0.9.0")
            loc.raw["release"]["version"] = "0.9.1"
            self.assertEqual(catalog.publish(loc, path)[1]["version"], "0.9.1")

    def test_added_date(self):
        """added: дата з'яўлення гульні ў каталогу; новая версія яе не мяняе, чужое смецце адкідаецца."""
        self.loc.raw["release"]["version"] = "0.9.0"
        path = os.path.join(self.tmp, "new.json")
        with redirect_stdout(io.StringIO()), patch.object(catalog, "steam_header", return_value=None), \
                patch.object(catalog, "key_path", return_value=KEY):
            _, first = catalog.publish(self.loc, path)
            self.assertEqual(first["added"], first["date"])
            with open(path, encoding="utf-8") as f:
                cat = json.load(f)
            for old, want in (("2026-01-02", "2026-01-02"), (None, None)):
                cat["games"]["demo"].pop("added", None)
                if old:
                    cat["games"]["demo"]["added"] = old
                write_catalog_file(path, cat)
                self.assertEqual(catalog.publish(self.loc, path)[1].get("added"), want)
        for bad in ("учора", 5, "2026-13-01"):
            self.write_catalog({**self.entry(), "added": bad})
            self.assertIsNone(catalog.fetch(self.cat)["games"]["demo"]["added"])

    def test_own_cover(self):
        """release.cover — для гульні, якой няма ў Steam; чужы адрас спыняе выпуск."""
        self.loc.raw["release"]["version"] = "0.9.0"
        path = os.path.join(self.tmp, "new.json")
        good = "https://cdn2.unrealengine.com/demo.jpg?w=920"
        with redirect_stdout(io.StringIO()), patch.object(catalog, "key_path", return_value=KEY), \
                patch.object(catalog, "steam_header", return_value=None):
            with patch.dict(self.loc.raw["release"], cover=good):
                self.assertEqual(catalog.publish(self.loc, path)[1]["cover"], good)
            with patch.dict(self.loc.raw["release"], cover="https://example.com/a.jpg"), \
                    self.assertRaisesRegex(SystemExit, "release.cover"):
                catalog.publish(self.loc, path)

    def test_news(self):
        day = datetime.date(2026, 12, 25)
        for added, new in (("2026-12-25", True), ("2026-12-26", True), ("2026-12-19", True), ("2026-12-18", False),
                           ("2026-11-26", False),
                           (None, False), ("учора", False)):
            with self.subTest(added=added):
                self.assertEqual(launcher_games.is_new({"added": added}, day), new)
        today = datetime.date.today()
        items = [{"id": i, "entry": {"name": i, "added": (today - datetime.timedelta(d)).isoformat()}}
                 for i, d in (("b", 1), ("a", 1), ("c", 0), ("old", 90))]
        self.assertEqual([i["id"] for i in launcher_games.news(items)], ["c", "a", "b"])
        launcher_games.hide_news(items[:2])
        self.assertEqual([i["id"] for i in launcher_games.news(items)], ["c"])
        launcher_games.save_settings({"news_hidden": "сапсавана", "folders": {"x": "y"}})
        self.assertEqual(len(launcher_games.news(items)), 3)
        launcher_games.hide_news(items)
        self.assertEqual(launcher_games.load_settings()["folders"], {"x": "y"})     # астатнія налады цэлыя

    def test_publish_launcher(self):
        z = os.path.join(self.tmp, "belloc-launcher_9.9.zip")
        with open(z, "wb") as f:
            f.write(b"zip")
        os.environ["BELLOC_CATALOG_KEY"] = KEY
        try:
            with redirect_stdout(io.StringIO()):
                info = catalog.publish_launcher(z, "выпраўленні", self.cat)
        finally:
            os.environ.pop("BELLOC_CATALOG_KEY")
        self.assertEqual(info["page"], f"{catalog.RELEASES}/tag/launcher-v9.9")
        got = catalog.fetch(self.cat)                                        # падпісаны і прачытаны
        self.assertEqual(got["launcher"]["package"]["sha256"], catalog.sha256(z))
        self.assertIn("demo", got["games"])                                  # гульні не крануты
        bad = os.path.join(self.tmp, "launcher.zip")
        open(bad, "wb").close()
        with self.assertRaises(SystemExit):
            catalog.publish_launcher(bad, "", self.cat)


if __name__ == "__main__":
    unittest.main()
