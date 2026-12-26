"""Акно лаўнчара (PySide6) без экрана: сетка з каталога, панэль гульні, усталёўка і выдаленне.

    python -X utf8 -m unittest discover -s tests
"""
import datetime
import io
import json
import os
import sys
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "launcher"))

try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton, QTextBrowser
except ImportError:                      # PySide6 — толькі для лаўнчара (extra "launcher")
    QApplication = None

from belloc.install import state  # noqa: E402
from belloc import catalog, release, steam  # noqa: E402
from belloc.engines import paradox  # noqa: E402
from test_launcher import Fixture, write_catalog_file  # noqa: E402


def wait(cond, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


@unittest.skipIf(QApplication is None, "няма PySide6")
class AppTest(Fixture):
    def setUp(self):
        super().setUp()
        steam.cover = lambda appid: None        # вокладкі — з кэша Steam; у тэсце Steam не чытаем
        import app
        self.app = app
        self.qapp = QApplication.instance() or QApplication([])
        self.answers = []
        self.opened = []
        QMessageBox.question = staticmethod(lambda *a, **k: self.answers.append(a[2]) or QMessageBox.Yes)
        QMessageBox.information = staticmethod(lambda *a, **k: self.answers.append(a[2]))
        QMessageBox.critical = QMessageBox.warning = staticmethod(lambda *a, **k: self.answers.append(a[2]))
        app.QDesktopServices.openUrl = staticmethod(lambda u: self.opened.append(u.toString()))
        self.w = self.window(self.apps)
        self.assertTrue(wait(lambda: self.w.tiles))

    def tearDown(self):
        self.w.close()
        super().tearDown()

    def window(self, apps):
        w = self.app.Window(self.cat, apps)
        w.resize(1000, 700)
        w.load()
        self.assertTrue(wait(lambda: w.refresh_btn.isEnabled() and hasattr(w, "cat")))
        return w

    def idle(self, w=None):
        w = w or self.w
        return wait(lambda: not w.busy)

    def test_callbacks_on_main_thread(self):
        """Вынік фонавай справы — у галоўным патоку: з патоку Job дыялог (перанос лаўнчара)
        вісеў з белым акном і падаў з access violation."""
        from PySide6.QtCore import QThread
        main, seen = QThread.currentThread(), []
        self.w.start(lambda log: "ok", lambda r: seen.append(("done", QThread.currentThread() == main)))
        self.w.start(lambda log: (_ for _ in ()).throw(SystemExit("не")),
                     lambda r: None, lambda t, b: seen.append(("failed", QThread.currentThread() == main)))
        self.assertTrue(wait(lambda: len(seen) == 2 and not self.w.threads))
        self.assertEqual(sorted(seen), [("done", True), ("failed", True)])

    def test_install_and_remove(self):
        w, p = self.w, self.w.panel
        self.assertEqual(w.selected, "demo")                        # адзіная гульня выбрана адразу
        self.assertEqual(p.primary.text(), "Усталяваць")
        self.assertFalse(p.remove.isVisibleTo(p))
        self.assertEqual(w.tiles[0].pill.text(), "Пераклад даступны")
        with redirect_stdout(io.StringIO()):
            p.primary.click()
            self.assertTrue(self.idle())
        self.assertEqual(state.read(self.gamedir)["version"], "1.0")
        self.assertEqual(w.tiles[0].pill.text(), "Пераклад усталяваны")
        self.assertEqual(w.tiles[0].version.text(), "1.0")
        self.assertEqual(w.tiles[0].dot.property("state"), "installed")
        self.assertEqual(p.primary.text(), "Запусціць гульню")      # усё стаіць — можна гуляць
        self.assertTrue(p.remove.isVisibleTo(p))
        self.assertIn("Беларуская", p.hint.text())
        self.assertIn("Беларуская", w.status.text())
        p.primary.click()
        self.assertEqual(self.opened, ["steam://rungameid/7"])
        with redirect_stdout(io.StringIO()):
            p.remove.click()
            self.assertTrue(self.idle())
        self.assertIsNone(state.read(self.gamedir))
        self.assertEqual(p.primary.text(), "Усталяваць")
        self.assertEqual(w.tiles[0].pill.text(), "Пераклад даступны")
        self.assertEqual([e.action for e in w.journal.groups()[0]], ["remove", "install"])
        self.assertTrue(all(e.result == "ok" for e in w.journal.events))

    def test_remember_view(self):
        w = self.w
        self.app.games.save_settings({"folders": {"demo": self.gamedir}, "news_seen": ["a"]})
        cat = {"schema": 1, "games": {"demo": self.entry(),
               "other": {**self.entry(), "name": "A", "stores": {}, "date": "2000-01-01"}}}
        write_catalog_file(self.cat, cat)
        w.load()
        self.assertTrue(wait(w.refresh_btn.isEnabled))
        w.sort_actions["name"].trigger()
        self.assertEqual(w.tiles[0].gid, "other")
        w.select("other", clicked=True)
        w.sort_actions["date"].trigger()
        self.assertEqual(w.tiles[0].gid, "demo")
        self.assertEqual(w.selected, "other")
        w.resize(675, 505)
        w.close()
        saved = self.app.games.load_settings()
        self.assertEqual(saved["news_seen"], ["a"])
        self.assertEqual(saved["folders"], {"demo": self.gamedir})
        w2 = self.app.Window(self.cat, self.apps)
        self.addCleanup(w2.close)
        w2.load()
        self.assertTrue(wait(w2.refresh_btn.isEnabled))
        self.assertEqual(w2.selected, "other")
        self.assertEqual(w2.sort_mode, "date")
        self.assertEqual(w2.size(), w.size())
        w2.chips[1].click()
        w2.close()
        w3 = self.window(self.apps)
        self.addCleanup(w3.close)
        self.assertEqual(w3.filter_group.checkedId(), 1)
        self.assertEqual(w3.selected, "demo")

    def test_history_dialog(self):
        self.w.panel.item["entry"]["history"] = [{"version": "0.9", "changes": "<b>дэталі</b>"}]
        self.w.panel.history.click()
        dialog = self.w.panel.findChild(QDialog)
        text = dialog.findChild(QTextBrowser).toPlainText()
        self.assertIn("Версія 1.0", text)
        self.assertIn("Версія 0.9", text)
        self.assertIn("<b>дэталі</b>", text)
        dialog.close()

    def test_popularity_and_cache(self):
        w = self.w
        self.assertTrue(w.panel.downloads.isHidden())
        self.assertFalse(w.sort_actions["popular"].isEnabled())
        cat = {"games": {key: {**self.entry(), "name": key, "stores": {}}
                         for key in ("demo", "a", "missing", "z", "b")}}
        w.show_games((cat, [], True))
        w.select("demo")
        games = self.app.games
        data = {"schema": 1, "date": self.app.downloads.today(),
                "games": {"demo": {"0.9": 10, "1.0": 2}, "a": {"1.0": 4},
                          "b": {"0.9": 4}, "z": {"1.0": 0}}}
        w.catalog_src, w.apps = catalog.CATALOG_URL, None
        with patch.object(catalog, "_get", return_value=json.dumps(data).encode()) as get:
            w.load_stats()
            self.assertTrue(w.wait_threads(5))
            w.load_stats()
            get.assert_called_once_with(games.STATS_URL, 5, games.STATS_LIMIT)
        self.assertEqual(games.cached_stats(), data)
        self.assertEqual(w.panel.downloads.text(), "12")
        self.assertFalse(w.panel.download_icon.pixmap().isNull())
        self.assertIn("за ўсе версіі", w.panel.downloads.accessibleName())
        self.assertEqual(w.panel.download_icon.toolTip(), w.panel.downloads.toolTip())
        self.assertIn("за ўсе версіі", w.panel.download_icon.toolTip())
        w.resize(640, 480)
        w.show()
        QApplication.processEvents()
        self.assertLess(w.panel.version.geometry().right(), w.panel.download_icon.x())
        self.assertAlmostEqual(w.panel.version.geometry().center().y(), w.panel.downloads.geometry().center().y(), delta=1)
        self.assertNotIn("downloads", w.cat["games"]["demo"])
        w.sort_actions["popular"].trigger()
        self.assertEqual([t.gid for t in w.tiles], ["demo", "a", "b", "z", "missing"])
        self.assertEqual(w.selected, "demo")
        w.select("b")
        self.assertEqual(w.panel.downloads.text(), "4")
        w.select("missing")
        self.assertTrue(w.panel.downloads.isHidden())
        self.assertTrue(w.panel.download_icon.isHidden())
        w.select("z")
        self.assertEqual(w.panel.downloads.text(), "0")
        w.close()
        w2 = self.app.Window()
        self.addCleanup(w2.close)
        self.assertEqual(w2.sort_mode, "popular")
        self.assertEqual(w2.stats, data)

    def test_stats_failure_does_not_replace_cache(self):
        w = self.w
        games = self.app.games
        old = {"schema": 1, "date": "2025-01-02", "games": {"demo": {"1.0": 10}}}
        games.save_json(games.stats_path(), old)
        w.stats = games.cached_stats()
        w.show_games((w.cat, [], True))
        w.catalog_src, w.apps = catalog.CATALOG_URL, None
        for result in (OSError("сетка"), b"{}", json.dumps({**old, "date": "2025-01-01"}).encode()):
            with patch.object(catalog, "_get", side_effect=[result]):
                w.load_stats()
                self.assertTrue(w.wait_threads(5))
            self.assertFalse(w.stats_loading)
            self.assertEqual(games.cached_stats(), old)
            self.assertEqual(w.panel.downloads.text(), "10")
            self.assertEqual(self.answers, [])

    def test_journal_and_retry(self):
        import journal
        w = self.w
        w.show()
        w.resize(640, 480)
        def fake(what, row, done, failed, progress):
            progress("Спампоўванне", 43)
            self.assertEqual(w.tiles[0].progress.value(), 43)
            self.assertIn("43%", w.panel.pill.text())
            progress("Усталёўка", None)
            self.assertEqual(w.tiles[0].progress.maximum(), 0)
            failed("Прыватны шлях " + self.gamedir, True)

        with patch.object(w, "start_process", fake):
            w.run_queue([("demo", "install")], auto=True)
        self.assertTrue(w.summary_bar.isVisible())
        self.assertIn("0 з 1", w.summary_label.text())
        self.assertEqual(w.journal.unread(), 1)
        self.assertTrue(journal.read_events()[0].unread)
        with open(journal.journal_path(), encoding="utf-8") as f:
            self.assertNotIn("Прыватны", f.read())
        w.summary_btn.click()
        self.assertEqual(w.journal.unread(), 0)
        self.assertFalse(journal.read_events()[0].unread)
        self.assertFalse(w.summary_bar.isVisible())
        j = w.journal
        j.problems.click()
        self.qapp.processEvents()
        self.assertEqual(len(j.visible_groups()), 1)
        self.assertEqual(w.width(), 640)
        self.assertGreater(j.height(), 150)
        j.copy_btn.click()
        report = self.qapp.clipboard().text()
        self.assertIn("Гульня запушчана", report)
        self.assertNotIn("Прыватны", report)
        self.assertNotIn(self.gamedir, report)
        j.tech.click()
        self.assertTrue(w.log_view.isVisible())
        self.assertIn("Прыватны", w.log_view.toPlainText())
        j.tech.click()
        with redirect_stdout(io.StringIO()):
            j.findChild(QPushButton, "retry").click()
            self.assertTrue(self.idle())
        self.assertEqual(j.visible_groups(), [])
        j.all_btn.click()
        self.assertEqual(len(j.visible_groups()), 1)
        self.assertEqual([e.result for e in j.events], ["ok", "busy"])
        self.assertEqual([e.result for e in journal.read_events()], ["ok", "busy"])
        w.log_btn.click()
        self.assertTrue(j.isHidden())

    def test_journal_retention(self):
        import journal
        old = (datetime.datetime.now() - datetime.timedelta(days=31)).isoformat()
        self.app.games.save_json(journal.journal_path(), [
            {"gid": "past", "name": "A", "action": "install", "stamp": old, "result": "ok"},
            {"gid": "demo", "name": "A", "action": "remove", "result": "error"},
            None, {"gid": "demo", "action": "error"}, {"action": []}])
        self.assertEqual([e.gid for e in journal.read_events()], ["demo"])

    def test_community_translation(self):
        from test_external import PAGE, prepare, release
        dest = prepare(self.gamedir)
        self.write_catalog(release(self.tmp, self.entry()))
        w = self.window(self.apps)
        self.addCleanup(w.close)
        p = w.panel
        self.assertIn("Пераклад супольнасці", p.version.text())
        self.assertEqual(p.page.text(), "Праект аўтара")
        p.page.click()
        self.assertEqual(self.opened, [PAGE])
        p.primary.click()
        self.assertTrue(self.idle(w))
        self.assertEqual(dest.read_bytes(), b"mod")
        p.remove.click()
        self.assertTrue(self.idle(w))
        self.assertFalse(dest.exists())

    def test_cover_from_catalog(self):
        """Гульні няма ў кэшы Steam — вокладка спампоўваецца па cover з каталога і трапляе ў кэш."""
        from PySide6.QtCore import QBuffer
        from PySide6.QtGui import QImage
        img, buf = QImage(460, 215, QImage.Format_RGB32), QBuffer()
        img.fill(0x336699)
        buf.open(QBuffer.WriteOnly)
        img.save(buf, "PNG")
        png = bytes(buf.data())
        url = "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/7/h/header.png?t=1"
        e = self.entry()
        e["cover"] = url
        self.write_catalog(e)
        real, asked = catalog._get, []

        def get(src, timeout, limit, cover=False):
            if cover:
                asked.append(src)
                return png
            return real(src, timeout, limit)
        catalog._get = get
        self.addCleanup(setattr, catalog, "_get", real)
        w = self.window(self.apps)
        self.addCleanup(w.close)
        self.assertTrue(wait(lambda: not w.tiles[0].cover.pixmap().isNull()))
        self.assertTrue(wait(lambda: not w.panel.cover.pixmap().isNull()))
        # Рамку QFrame ужо ўлічыў: вокладка не закрывае правы край і верхнія куты.
        tile = w.tiles[0]
        tile.ensurePolished()
        tile.layout().activate()
        self.assertEqual(tile.cover.geometry().topLeft(), tile.contentsRect().topLeft())
        self.assertEqual(tile.cover.geometry().right(), tile.contentsRect().right())
        cover = tile.cover.pixmap().toImage()
        for x in (0, cover.width() - 1):
            self.assertEqual(cover.pixelColor(x, 0).alpha(), 0)
            self.assertEqual(cover.pixelColor(x, cover.height() - 1).alpha(), 255)
        self.assertEqual(asked, [url])
        self.assertTrue(catalog.cached_cover("demo", url))
        w2 = self.window(self.apps)                     # другі запуск — з кэша, без сеткі
        self.addCleanup(w2.close)
        self.assertFalse(w2.tiles[0].cover.pixmap().isNull())
        self.assertEqual(asked, [url])

    def test_leave_waits_for_background(self):
        """Выхад, пакуль у фоне спампоўваецца вокладка: QThread, знішчаны падчас працы, спыняе
        працэс (так лаўнчар 0.6 не праходзіў самаправерку). leave чакае паток; не дачакаўся —
        os._exit без знішчэння аб'ектаў Qt."""
        import threading
        e = self.entry()
        e["cover"] = "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/7/h/header.png"
        self.write_catalog(e)
        real, started, release = catalog._get, threading.Event(), threading.Event()

        def get(src, timeout, limit, cover=False):
            if cover:
                started.set()
                release.wait(10)
                raise OSError("няма сеткі")
            return real(src, timeout, limit)
        catalog._get = get
        self.addCleanup(setattr, catalog, "_get", real)
        self.addCleanup(release.set)
        exits = []
        real_exit = self.app.os._exit
        self.app.os._exit = exits.append
        self.addCleanup(setattr, self.app.os, "_exit", real_exit)
        w = self.window(self.apps)
        self.addCleanup(w.close)
        self.assertTrue(started.wait(10))
        self.assertTrue(w.threads)
        self.assertEqual(self.app.leave(w, 3, 0.2), 3)       # паток яшчэ працуе — os._exit(3)
        self.assertEqual(exits, [3])
        self.assertTrue(w.closing)
        release.set()
        self.assertEqual(self.app.leave(w, 0, 10), 0)        # скончыўся — звычайны выхад
        self.assertEqual(exits, [3])
        self.assertFalse(w.threads)

    def test_panel_newer_local_translation(self):
        p = self.w.panel
        item = p.item
        item["row"].update(state="installed", buildid="20",
                           mark={"version": "1.1", "translation_buildid": "20"})
        item["entry"].update(version="1.0", date="2026-01-01", steam_buildid="10")
        p.show_item(item)
        self.assertEqual(p.version.text(), "Версія 1.1")
        self.assertFalse(p.note.isVisibleTo(p))
        self.assertEqual(p.primary.text(), "Запусціць гульню")

    def test_panel_fields(self):
        p = self.w.panel
        self.assertEqual(p.name.text(), "Demo")
        box, value = p.fields["credits"]
        self.assertTrue(box.isVisibleTo(p))
        self.assertEqual(value.text(), "Нейрапераклад.")
        self.assertFalse(p.fields["changes"][0].isVisibleTo(p))   # «што новага» — толькі для абнаўлення
        self.assertFalse(p.folder.isVisibleTo(p))                  # гульня знойдзена — папка не патрэбна

    def test_epic_game(self):
        """Гульня з Epic: запуск праз лаўнчар Epic, старонка — у краме Epic."""
        ids = {"namespace": "ns1", "slug": "demo-game"}
        found = {"ns1": [{"namespace": "ns1", "item": "item1", "app": "DemoApp", "dir": self.gamedir}]}
        self.write_catalog({**self.entry(), "stores": {"epic": ids}})
        w = self.window({})
        self.addCleanup(w.close)
        self.assertEqual(w.panel.store.text(), "Старонка ў Epic")
        self.assertFalse(w.panel.store.isHidden())
        w.panel.open_store()
        self.assertEqual(self.opened, ["https://store.epicgames.com/p/demo-game"])
        item = w.items[0]
        item["row"], = self.app.games.scan(w.cat, {}, found)
        self.app.games.install(item["row"], log=lambda *_: None)
        w.panel.show_item(item)
        self.assertEqual(w.panel.primary.text(), "Запусціць гульню")
        w.panel.on_primary()
        self.assertTrue(self.opened[-1].startswith("com.epicgames.launcher://apps/ns1%3Aitem1%3ADemoApp?"))
        item["row"]["epic"] = None                  # папка, пазначаная ўручную: запускаць няма чым
        w.panel.update_buttons()
        self.assertTrue(w.panel.primary.isHidden())

    def test_new_translations(self):
        self.assertTrue(self.w.news.isHidden())                     # без added навінак няма
        self.assertTrue(self.w.tiles[0].new.isHidden())
        today = datetime.date.today().isoformat()
        e = self.entry()
        games = {f"demo{i}": {**e, "name": f"Demo {i}", "added": today, "stores": {}} for i in range(9)}
        write_catalog_file(self.cat, {"schema": 1, "games": {"demo": e, **games}})
        w = self.window(self.apps)
        self.addCleanup(w.close)
        w.show()
        QApplication.processEvents()
        self.assertEqual(len(w.news.cards), 9)
        self.assertTrue(w.news.isVisible())
        shown = [c for c in w.news.cards if c.isVisible()]
        self.assertTrue(0 < len(shown) < 9)
        self.assertEqual(w.news.more.text(), f"і яшчэ {9 - len(shown)}")
        self.assertLessEqual(shown[-1].geometry().right(), w.news.width())
        badge = w.tile("demo3").new
        self.assertTrue(badge.isVisible())
        self.assertLess(badge.width(), w.tile("demo3").cover.width() // 2)
        self.assertLess(badge.height(), w.tile("demo3").cover.height() // 2)
        self.assertFalse(w.tile("demo").new.isVisible())
        shown[1].click()
        self.assertEqual(w.panel.name.text(), "Demo 1")
        self.assertTrue(w.tile("demo1").new.isHidden())
        w.search.setText("Demo 2")                                  # у пошуку паласа не замінае
        self.assertFalse(w.news.isVisible())
        self.assertEqual(w.selected, "demo2")
        tile = w.tile("demo2")
        self.assertFalse(tile.new.isHidden())                       # аўтавыбар пры пошуку
        QTest.mouseClick(tile.cover, Qt.RightButton)
        self.assertFalse(tile.new.isHidden())
        QTest.mouseClick(tile.cover, Qt.LeftButton)                 # ужо выбраная гульня
        self.assertTrue(tile.new.isHidden())
        w.search.setText("")
        self.assertTrue(w.news.isVisible())
        self.assertFalse(w.tile("demo3").new.isHidden())
        w.news.hide_btn.click()
        self.assertFalse(w.news.isVisible())
        w2 = self.window(self.apps)
        self.addCleanup(w2.close)
        self.assertEqual(w2.news.cards, [])                         # схаваныя застаюцца схаванымі
        self.assertTrue(w2.tile("demo1").new.isHidden())
        self.assertTrue(w2.tile("demo2").new.isHidden())
        self.assertFalse(w2.tile("demo3").new.isHidden())

    def test_badge_on_start_and_reload(self):
        entry = {**self.entry(), "added": datetime.date.today().isoformat()}
        write_catalog_file(self.cat, {"schema": 1, "games": {"demo": entry}})
        w = self.window(self.apps)
        self.addCleanup(w.close)
        self.assertEqual(w.selected, "demo")
        self.assertFalse(w.tile("demo").new.isHidden())
        with patch.object(self.app.games, "save_settings", side_effect=OSError("test")):
            w.news.cards[0].click()
        self.assertTrue(w.tile("demo").new.isHidden())
        self.assertIn("Не ўдалося захаваць прагляд", w.log_view.toPlainText())
        w.load()
        self.assertTrue(wait(w.refresh_btn.isEnabled))
        self.assertTrue(w.tile("demo").new.isHidden())

    def test_week_of_news(self):
        today = datetime.date.today()
        entry = {**self.entry(), "added": (today - datetime.timedelta(days=6)).isoformat()}
        self.write_catalog(entry)
        w = self.window(self.apps)
        self.addCleanup(w.close)
        self.assertFalse(w.tile("demo").new.isHidden())
        self.assertEqual(len(w.news.cards), 1)
        w.news_day = (today - datetime.timedelta(days=1)).timetuple()[:3]
        w.items[0]["entry"]["added"] = (today - datetime.timedelta(days=7)).isoformat()
        with patch.object(w, "load") as load:
            w.check_news_day()
            load.assert_not_called()
        self.assertTrue(w.tile("demo").new.isHidden())
        self.assertTrue(w.news.isHidden())
        self.assertEqual(w.selected, "demo")

    def test_links_in_text(self):
        self.assertIsNone(self.app.linkify("Нейрапераклад <b>."))
        url = "https://t.me/Dzed_Ahey"
        rich = self.app.linkify(f"A & <b>\nКіраўнік ({url}).")
        self.assertEqual(rich, f'A &amp; &lt;b&gt;<br>Кіраўнік (<a href="{url}" style="color:#8cbaff">{url}</a>).')
        for bad in ("http://t.me/x", "https://example.com/x", "https://t.me@example.com/", "file:///C:/x",
                    "http://belarusian.games/x", "https://belarusian.games.example.com/x"):
            with self.subTest(bad=bad):
                self.assertIsNone(self.app.linkify(f"гл. {bad}"))
                self.app.open_link(bad)
        self.assertEqual(self.opened, [])
        _, value = self.w.panel.fields["credits"]
        profile = "https://belarusian.games/creator/137/mdof"
        self.assertIsNone(self.app.catalog.safe_url(profile))
        item = self.w.panel.item
        item["entry"]["credits"] = f"Нейрапераклад.\nДзед Агей ({url}) — аўтар.\nmdof ({profile}) — суаўтар."
        self.w.panel.show_item(item)
        self.assertEqual(value.text().count("<br>"), 2)
        for author, link in (("Дзед Агей", url), ("mdof", profile)):
            self.assertIn(f'href="{link}"', value.text())
            self.assertIn(f"<b>{author} ↗</b></a> — ", value.text())
            self.assertEqual(value.text().count(link), 1)
            value.linkActivated.emit(link)
        self.assertEqual(self.opened, [url, profile])
        self.assertIsNone(self.app.linkify("Аўтар (https://example.com/x)", credits=True))
        old = self.app.linkify(f"Кіраўнік праекта: Дзед Агей ({url}).", credits=True)
        self.assertIn("Кіраўнік праекта: <a ", old)
        self.assertTrue(old.endswith("<b>Дзед Агей ↗</b></a>."))
        self.app.show_text(value, "без <спасылак>")
        self.assertEqual((value.text(), value.textFormat()), ("без <спасылак>", self.app.Qt.PlainText))

    def test_filters_and_search(self):
        w = self.w
        self.assertEqual([c.accessibleName() for c in w.chips], ["Усе гульні 1", "На камп’ютары 1", "Абнаўленні 0"])
        self.assertTrue(w.chips[2].count.isHidden())
        w.chips[2].click()                                          # абнаўленняў няма
        self.assertFalse(w.tiles[0].isVisibleTo(w))
        self.assertEqual(w.message.text(), "Абнаўленняў няма")
        self.assertTrue(w.auto_update.isVisibleTo(w))
        self.assertFalse(w.auto_update.isChecked())
        self.assertTrue(w.update_all_btn.isHidden())
        self.assertIsNone(w.selected)
        self.assertTrue(w.panel.isHidden())
        w.chips[1].click()
        self.assertTrue(w.tiles[0].isVisibleTo(w))
        w.search.setText("няма такой")
        self.assertFalse(w.tiles[0].isVisibleTo(w))
        w.search.setText("dem")
        self.assertTrue(w.tiles[0].isVisibleTo(w))
        self.assertIs(w.panel.item, w.tiles[0].item)
        self.assertFalse(w.panel.isHidden())

    def test_responsive_grid(self):
        """Сетка, рамка і ўкладкі пры змене памеру ўжо адкрытага акна."""
        w = self.w
        tile = w.tiles[0]
        w.show()
        for width, height, cols in [(1216, 796, 3), (640, 480, 1), (1000, 700, 3), (1120, 700, 3), (1600, 900, 4)]:
            with self.subTest(width=width):
                w.resize(width, height)
                for _ in range(4):
                    self.qapp.processEvents()
                self.assertEqual(w.cols, cols)
                self.assertEqual(w.header.narrow, width == 640)
                self.assertLess(w.chips[0].count.height(), w.chips[0].height())
                self.assertGreaterEqual(tile.cover.x(), 4)
                self.assertEqual(tile.cover.width(), tile.width() - 8)
                self.assertLessEqual(tile.width() * cols + (cols - 1) * self.app.GAP,
                                     w.grid_scroll.viewport().width())
                self.assertTrue(tile.property("selected"))
                self.assertLess(w.panel.primary.y(), w.panel.fields["credits"][0].y())
                self.assertTrue(w.panel.primary.isVisible())

    def test_update_tab_tracks_state(self):
        w = self.w
        tile = w.tiles[0]
        row = tile.item["row"]
        row.update(state="installed", mark={"version": "0.9"})
        w.refresh_item(tile.gid)
        w.chips[2].click()
        self.assertEqual(tile.dot.property("state"), "update")
        self.assertEqual(w.chips[2].count.text(), "1")
        self.assertIn("0.9", w.panel.version.text())
        tile.item["busy"] = "Ставіцца…"
        w.refresh_item(tile.gid)
        self.assertFalse(tile.progress.isHidden())
        self.assertEqual(tile.dot.property("state"), "busy")
        tile.item.pop("busy")
        row["mark"]["version"] = row["entry"]["version"]
        w.refresh_item(tile.gid)
        self.assertTrue(tile.progress.isHidden())
        self.assertTrue(tile.isHidden())
        self.assertIsNone(w.panel.item)
        self.assertTrue(w.chips[2].count.isHidden())

    def new_version(self, version="1.1"):
        """У каталогу — навейшая версія перакладу з уласным пакетам."""
        self.loc.raw["release"] = {**self.loc.raw["release"], "version": version, "changes": "выпраўленні"}
        pl = release.release_payload(self.loc, paradox)
        pkg = os.path.join(self.tmp, f"demo-{version}.zip")
        catalog.build_package(pl, pkg)
        self.write_catalog(catalog.entry(self.loc, pl, pkg, pkg))

    def test_auto_update(self):
        w, p = self.w, self.w.panel
        w.chips[2].click()
        w.auto_update.click()
        w.chips[0].click()
        self.assertTrue(self.app.games.load_settings()["auto_update_translations"])
        with redirect_stdout(io.StringIO()):
            p.primary.click()
            self.assertTrue(self.idle())
        self.new_version()
        n = len(self.answers)
        with redirect_stdout(io.StringIO()):
            w.load()                                                # як пры запуску лаўнчара
            self.assertTrue(wait(lambda: w.busy))
            self.assertTrue(self.idle())
        self.assertEqual(len(self.answers), n)                      # сам і без пытанняў
        self.assertEqual(state.read(self.gamedir)["version"], "1.1")
        self.assertFalse(w.update_bar.isVisibleTo(w))
        self.assertEqual(w.tiles[0].pill.text(), "Пераклад усталяваны")
        self.assertEqual(w.tiles[0].version.text(), "1.1")
        self.assertIn("Аўтаабнаўленне перакладаў: 1", w.log_view.toPlainText())
        self.assertTrue(w.summary_bar.isVisibleTo(w))
        self.assertIn("1 з 1", w.summary_label.text())
        self.assertEqual(w.journal.events[0].versions, "1.0 → 1.1")

    def test_auto_update_requires_consent(self):
        w = self.w
        with redirect_stdout(io.StringIO()):
            w.panel.primary.click()
            self.assertTrue(self.idle())
        self.new_version()
        settings = {"news_seen": ["a"]}
        self.app.games.save_settings(settings)
        with patch.object(self.app.Window, "run_queue") as run:
            w2 = self.window(self.apps)                          # старыя налады без пераключальніка
            self.addCleanup(w2.close)
            self.assertFalse(w2.auto_update.isChecked())
            self.assertTrue(w2.auto_update.isVisibleTo(w2))
            self.assertTrue(w2.update_all_btn.isVisibleTo(w2))
            run.assert_not_called()
            w2.auto_update.click()
            run.assert_not_called()                             # толькі пры наступнай праверцы
            w3 = self.window(self.apps)
            self.addCleanup(w3.close)
            self.assertTrue(w3.auto_update.isChecked())
            run.assert_called_once_with([("demo", "install")], auto=True)
            w3.auto_update.click()
            run.reset_mock()
            w3.load()
            self.assertTrue(wait(w3.refresh_btn.isEnabled))
            run.assert_not_called()
            w3.update_all_btn.click()
            run.assert_called_once_with([("demo", "install")])
            self.assertEqual(self.app.games.load_settings()["news_seen"], ["a"])
            for value in (1, "true", None, False):
                settings["auto_update_translations"] = value
                self.app.games.save_settings(settings)
                run.reset_mock()
                w4 = self.window(self.apps)
                self.assertFalse(w4.auto_update.isChecked())
                run.assert_not_called()
                w4.close()

    def test_auto_update_wiped_and_missing(self):
        w = self.w
        row = dict(w.tiles[0].item["row"], state="wiped", mark={"version": "1.0"})
        with patch.object(w, "run_queue") as run:
            w.show_games((w.cat, [row], True))
            run.assert_not_called()
            w.auto_update.click()
            w.show_games((w.cat, [row], True))
            run.assert_called_once_with([("demo", "install")], auto=True)
            run.reset_mock()
            w.show_games((w.cat, [dict(row, state="none", mark=None)], True))
            run.assert_not_called()
            w.show_games((w.cat, [], True))
            run.assert_not_called()

    def test_auto_summary_mixed_results(self):
        w = self.w
        w.auto_update.click()
        entries = {gid: {**self.entry(), "name": gid} for gid in ("a", "b", "c")}
        rows = [dict(w.tiles[0].item["row"], id=gid, entry=e, state="installed", mark={"version": "0.9"})
                for gid, e in entries.items()]

        def fake(what, row, done, failed, progress):
            if row["id"] == "a":
                failed("Гульня запушчана", True)
            else:
                row["mark"]["version"] = "1.0"
                done(row)

        with patch.object(w, "start_process", fake):
            w.show_games(({"games": entries}, rows, True))
        self.assertIn("2 з 3", w.summary_label.text())
        self.assertEqual(w.journal.unread(), 1)
        self.assertTrue(w.update_bar.isHidden())
        w.summary_btn.click()
        self.assertTrue(w.update_bar.isVisibleTo(w))
        self.assertEqual(w.journal.visible_groups()[0][0].gid, "a")
        self.assertEqual(w.journal.expanded, "a")
        self.assertEqual(w.journal.unread(), 0)
        self.assertEqual(self.answers, [])

    def test_windows_only_translation(self):
        row = dict(self.w.tiles[0].item["row"], state="none")
        item = {"row": row}
        self.assertEqual(self.app.item_state(item)[0], "available")
        with patch.object(self.app.games, "windows_only", return_value=True):
            self.assertEqual(self.app.item_state(item), ("old", "Толькі для Windows"))
            row["state"] = "installed"          # ужо стаіць — можна выдаліць, як звычайна
            self.assertEqual(self.app.item_state(item)[0], "installed")

    def test_not_installed_stays(self):
        w = self.w
        self.new_version()
        w.load()
        self.assertTrue(wait(lambda: w.cat["games"]["demo"]["version"] == "1.1"))
        self.assertFalse(w.busy)                                    # не пастаўлены — сам не ставіцца
        self.assertIsNone(state.read(self.gamedir))

    def test_no_games_and_manual_folder(self):
        from PySide6.QtWidgets import QFileDialog
        w = self.window({})                                         # у Steam гульні няма
        p = w.panel
        self.assertEqual([t.gid for t in w.tiles], ["demo"])       # каталог бачны ўсё роўна
        self.assertEqual(w.tiles[0].pill.text(), "Гульня не знойдзена")
        self.assertTrue(p.store.isVisibleTo(p))
        self.assertFalse(p.primary.isVisibleTo(p))
        self.assertTrue(p.folder.isVisibleTo(p))
        self.assertTrue(w.info.isVisibleTo(w))
        # гулец паказвае папку — гульня становіцца «на камп'ютары» і застаецца пасля перазапуску
        QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: self.gamedir)
        w.pick_folder()
        self.assertTrue(wait(lambda: w.items and w.items[0]["row"] is not None))
        self.assertEqual(w.items[0]["row"]["dir"], self.gamedir)
        self.assertEqual(p.primary.text(), "Усталяваць")
        w2 = self.window({})
        self.assertIsNotNone(w2.items[0]["row"])
        w.close()
        w2.close()

    def test_empty_catalog(self):
        write_catalog_file(self.cat, {"schema": 1, "games": {}})
        w = self.window({})
        self.assertEqual(w.message.text(), "Каталог перакладаў пакуль пусты")
        self.assertEqual(w.tiles, [])
        self.assertFalse(w.panel.widget().isVisibleTo(w))
        w.close()

    def launcher_catalog(self, version="9.9"):
        page = f"https://github.com/stopthatnoise/belloc/releases/tag/launcher-v{version}"
        url = f"https://github.com/stopthatnoise/belloc/releases/download/launcher-v{version}/x.zip"
        write_catalog_file(self.cat, {"schema": 1, "games": {"demo": self.entry()}, "launcher": {
            "version": version, "page": page, "changes": "новае",
            "package": {"url": url, "sha256": "a" * 64, "size": 1}}})
        return page

    def test_new_launcher_banner(self):
        w = self.w                                                  # не з раскладкі — толькі спасылка
        self.assertFalse(w.launcher_bar.isVisibleTo(w))
        self.assertFalse(w.move_bar.isVisibleTo(w))
        page = self.launcher_catalog()
        w.load()
        self.assertTrue(wait(lambda: w.launcher_bar.isVisibleTo(w)))
        self.assertIn("Ёсць новы лаўнчар 9.9", w.launcher_label.text())
        linux = sys.platform != "win32"                             # з зыходнікаў: на Linux — дакументацыя
        self.assertEqual(w.launcher_btn.text(), "Як абнавіць" if linux else "Спампаваць")
        w.launcher_btn.click()
        self.assertEqual(self.opened, [catalog.LINUX_DOCS if linux else page])

    def test_launcher_auto_update(self):
        import update
        from test_launcher_update import layout
        root = update.home()                                        # сталае месца (LOCALAPPDATA тэста)
        layout(root, self.app.VERSION)
        calls, restarts = [], []
        real = update.prepare, update.restart
        update.prepare = lambda upd, r, src, log: calls.append((upd["version"], r)) or upd["version"]
        update.restart = restarts.append
        try:
            self.launcher_catalog()
            w = self.app.Window(self.cat, self.apps, root=root)
            w.load()
            self.assertTrue(wait(lambda: w.launcher_ready == "9.9"))
            self.assertEqual(calls, [("9.9", root)])
            self.assertTrue(w.launcher_bar.isVisibleTo(w))
            self.assertIn("Лаўнчар 9.9 гатовы", w.launcher_label.text())
            self.assertEqual(w.launcher_btn.text(), "Перазапусціць")
            self.assertFalse(w.move_bar.isVisibleTo(w))
            w.launcher_btn.click()
            self.assertEqual(restarts, [root])
        finally:
            update.prepare, update.restart = real

    def test_launcher_prepare_fails(self):
        import update
        from test_launcher_update import layout
        root = update.home()
        layout(root, self.app.VERSION)
        calls = []

        def boom(upd, r, src, log):
            calls.append(upd["version"])
            raise SystemExit("Новы лаўнчар 9.9 не прайшоў самаправерку — застаецца гэты.")
        real, update.prepare = update.prepare, boom
        try:
            self.launcher_catalog()
            w = self.app.Window(self.cat, self.apps, root=root)
            w.load()
            self.assertTrue(wait(lambda: w.launcher_btn.text() == "Спампаваць" and w.launcher_bar.isVisibleTo(w)))
            self.assertIn("не прайшоў самаправерку", w.log_view.toPlainText())
            self.assertEqual(len(self.answers), 0)                  # без дыялогу
            w.load()                                                # ⟳ — тую ж версію не паўтараем
            self.assertTrue(wait(lambda: not w.refresh_btn.isEnabled()))
            self.assertTrue(wait(lambda: w.refresh_btn.isEnabled()))
            self.assertEqual(calls, ["9.9"])
        finally:
            update.prepare = real

    def test_launcher_failed_update_and_move(self):
        import update
        from test_launcher_update import layout
        other = os.path.join(self.tmp, "Downloads", "belloc-launcher")
        layout(other, self.app.VERSION)
        moved, restarts = [], []
        real = update.prepare, update.migrate, update.restart
        update.prepare = lambda *a: self.fail("не са сталага месца — не абнаўляецца сам")
        update.migrate = lambda root, v, log: moved.append(root) or update.home()
        update.restart = restarts.append
        try:
            self.launcher_catalog()
            w = self.app.Window(self.cat, self.apps, root=other)
            w.load()
            self.assertTrue(wait(lambda: hasattr(w, "cat")))
            self.assertTrue(w.move_bar.isVisibleTo(w))
            self.assertEqual(w.launcher_btn.text(), "Спампаваць")
            w.move_btn.click()
            self.assertTrue(wait(lambda: restarts))
            self.assertEqual(moved, [other])
            self.assertEqual(restarts, [update.home()])
            self.assertIn("Старую папку можна выдаліць", self.answers[-1])
        finally:
            update.prepare, update.migrate, update.restart = real


if __name__ == "__main__":
    unittest.main()
