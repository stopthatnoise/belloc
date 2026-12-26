"""Знешні мод у падпісаным каталогу. Усе архівы выдуманыя."""
import hashlib
import os
import stat
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from test_launcher import Fixture, launcher_games as games
from belloc import catalog
from belloc.install import external, state

MOD = "Demo/Content/Paks/~mods/Demo_P.pak"
PAGE = "https://gitlab.com/example/demo"


def release(folder, entry, data=b"mod", version="1.0", member=MOD):
    archive = Path(folder) / f"demo-mod-{version}.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(member, data)
        z.writestr("INSTALL.txt", "...")
        z.writestr("../outside.exe", "...")
        z.writestr("payload.json", "{}")
    return {**entry, "engine": external.NAME, "version": version, "page": PAGE,
            "probe": {"mod": MOD, "sha256": hashlib.sha256(data).hexdigest()},
            "package": {"url": str(archive), "sha256": catalog.sha256(archive), "size": archive.stat().st_size}}


def prepare(folder):
    exe = Path(folder) / "Demo/Binaries/Win64/demo.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    dest = Path(folder) / MOD
    dest.parent.parent.mkdir(parents=True)
    return dest


class ExternalTest(Fixture):
    def setUp(self):
        super().setUp()
        self.dest = prepare(self.gamedir)
        self.e = release(self.tmp, self.entry())

    def row(self):
        self.write_catalog(self.e)
        cat = catalog.fetch(self.cat)
        self.assertEqual(games.match_folder(cat, self.gamedir), ["demo"])
        return games.scan(cat, self.apps)[0]

    def install(self):
        row = self.row()
        games.install(row, log=lambda s: None)
        self.assertEqual(row["state"], "installed")
        return row

    def test_install_update_wiped_remove(self):
        row = self.install()
        self.assertEqual(self.dest.read_bytes(), b"mod")
        self.assertEqual(games.installed_version(row), "1.0")
        for path in ("INSTALL.txt", "payload.json", "../outside.exe"):
            self.assertFalse((Path(self.gamedir) / path).exists())
        self.e = release(self.tmp, self.e, b"new", "1.1")
        self.assertEqual(games.action(self.row()), "update")
        self.install()
        self.assertEqual(self.dest.read_bytes(), b"new")
        self.dest.unlink()
        self.assertEqual(games.action(self.row()), "reinstall")
        row = self.install()
        games.remove(row, log=lambda s: None)
        self.assertEqual(row["state"], "none")
        self.assertFalse(self.dest.exists())
        self.assertIsNone(state.read(self.gamedir))

    def test_manual_and_changed_mod(self):
        row = self.row()
        self.dest.parent.mkdir()
        for data in (b"manual", b"edited"):
            self.dest.write_bytes(data)
            self.assertEqual(self.row()["state"], "conflict")
            self.assertIsNone(games.action(self.row()))
            for action in (games.install, games.remove):
                with self.assertRaises(SystemExit):
                    action(row)
            self.assertEqual(self.dest.read_bytes(), data)
            self.dest.unlink()
            row = self.install()

    def test_zip_and_mod_hashes(self):
        for key in ("package", "probe"):
            with self.subTest(key), patch.dict(self.e[key], sha256="0" * 64), self.assertRaises(SystemExit):
                self.install()
            self.assertFalse(self.dest.exists())
        with patch.dict(self.e["package"], size=42), self.assertRaises(SystemExit):
            self.install()

    def test_bad_zip_and_limits(self):
        pkg = self.e["package"]
        with patch.object(catalog, "MAX_FILES", 1), self.assertRaises(SystemExit):
            self.install()
        Path(pkg["url"]).write_bytes(b"bad")
        pkg.update(size=3, sha256=catalog.sha256(pkg["url"]))
        with self.assertRaises(SystemExit):
            self.install()
        self.assertFalse(self.dest.exists())

    def test_foreign_mark_and_link(self):
        row = self.row()
        marker = Path(state.path(self.gamedir))
        marker.write_bytes(b'{"game_id":"another"}')
        self.assertEqual(self.row()["state"], "conflict")
        with self.assertRaises(SystemExit):
            games.remove(row)
        self.assertTrue(marker.exists())
        marker.unlink()
        real = os.path.islink
        with patch.object(os.path, "islink", lambda p: Path(p) == self.dest.parent or real(p)):
            self.assertEqual(self.row()["state"], "conflict")
            with self.assertRaises(SystemExit):
                games.install(row)
        self.assertFalse(self.dest.exists())

    def test_bad_archive(self):
        link = zipfile.ZipInfo(MOD)
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for i, member in enumerate((link, "other.pak", MOD)):
            self.e = release(self.tmp, self.e, version=f"2.{i}", member=member)
            if member == MOD:
                pkg = self.e["package"]
                with zipfile.ZipFile(pkg["url"], "a") as z, warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    z.writestr(MOD, b"mod")
                pkg.update(sha256=catalog.sha256(pkg["url"]), size=os.path.getsize(pkg["url"]))
            with self.assertRaises(SystemExit):
                self.install()
            self.assertFalse(self.dest.exists())

    def test_bad_paths_and_hosts(self):
        for path in ("../" + MOD, "/" + MOD, "D:/" + MOD, MOD + ".dll", MOD.replace("~mods/", "")):
            with patch.dict(self.e["probe"], mod=path):
                self.assertFalse(catalog._entry_ok(self.e, local=True))
        url = PAGE + "/-/releases/v1/downloads/mod.zip"
        self.e["package"]["url"] = url
        self.assertTrue(catalog._entry_ok(self.e, local=False))
        self.assertEqual(self.e["page"], PAGE)
        self.assertIsNone(catalog.safe_url(url))
        self.assertFalse(catalog._entry_ok({**self.e, "engine": "paradox"}, local=False))
        for bad in ("http://gitlab.com/a.zip", "https://gitlab.com.fake/a.zip",
                    "https://gitlab.com@fake.org/a.zip", "file:///a.zip"):
            self.e["package"]["url"] = bad
            self.assertFalse(catalog._entry_ok(self.e, local=False))

    def test_rollback_on_mark_error(self):
        self.install()
        self.e = release(self.tmp, self.e, b"new", "1.1")
        replace = os.replace

        def fail_mark(src, dst):
            if dst == state.path(self.gamedir):
                raise PermissionError
            replace(src, dst)

        row = self.row()
        with patch.object(os, "replace", fail_mark), self.assertRaises(PermissionError):
            games.install(row, log=lambda s: None)
        self.assertEqual(self.dest.read_bytes(), b"mod")
        self.assertEqual(games.installed_version(games.refresh(row)), "1.0")
