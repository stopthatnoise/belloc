"""Праверкі Unreal IoStore на штучных даных, без файлаў гульні."""

from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from belloc import retoc, tables
from belloc.engines import unreal_iostore as engine
from belloc.engines.unreal_iostore import mod_files as mod, text_asset
from belloc.engines.unreal_iostore.container import Container, MAGIC
from belloc.install.target import sha256

SOURCE = "0" * 64


def string(value):
    raw = value.encode("ascii") + b"\0"
    return struct.pack("<i", len(raw)) + raw


def text_fixture():
    langs = text_asset.LANGUAGES
    values = tuple("value-" + lang for lang in langs)
    data = bytearray(120)
    struct.pack_into("<II", data, 0, 0, len(data))
    struct.pack_into("<II", data, 32, 40, 112)
    data.extend(b"\x01\x05" + struct.pack("<i", len(langs)))
    data.extend(b"".join(string(lang) for lang in langs))
    data.extend(struct.pack("<i", 2))
    for key in ("TEST", text_asset.LANGUAGE_LABEL):
        data.extend(b"\0\x05" + string(key) + struct.pack("<i", len(langs)))
        data.extend(b"".join(string(value) for value in values))
    data.extend(text_asset.FOOTER)
    struct.pack_into("<Q", data, 48, len(data) - 120 - 4)
    return bytes(data)


def fake_mod(folder, data):
    folder.mkdir()
    for name in mod.FILES:
        (folder / name).write_bytes(data + name.encode("ascii"))
    return folder


class IoStoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def source(self):
        toc = self.root / "game.utoc"
        toc.write_bytes(b"game 1")
        return sha256(str(toc))

    def test_asset_changes_only_english_except_language_label(self):
        a = text_asset.read_asset(text_fixture())
        b = text_asset.read_asset(a.replace({"TEST": "Вітаю", text_asset.LANGUAGE_LABEL: "Беларуская"}))
        self.assertEqual(b.rows[0].texts[text_asset.EN], "Вітаю")
        self.assertEqual(b.rows[0].texts[text_asset.RU], a.rows[0].texts[text_asset.RU])
        self.assertEqual(b.rows[1].texts, ("Беларуская",) * len(text_asset.LANGUAGES))
        with self.assertRaises(ValueError):
            text_asset.read_asset(text_fixture()[:-5])

    def test_stale_and_missing_keys_stay_in_english(self):
        asset = text_asset.read_asset(text_fixture())
        label = text_asset.LANGUAGE_LABEL
        changes, stale = engine.changed_rows(
            asset, {"TEST": "Вітаю", label: "Змена", "ABSENT": "Змена"},
            {"TEST": tables.src_hash("value-en"), label: tables.src_hash("changed")},
        )
        self.assertEqual((changes, stale), ({"TEST": "Вітаю"}, 2))

    def test_chunk_with_nonzero_offset_across_two_blocks(self):
        toc, blob = self.root / "game.utoc", self.root / "game.ucas"
        blob.write_bytes(b"abcdEFGH")
        head = bytearray(144)
        head[:16] = MAGIC
        head[16] = 8
        struct.pack_into("<9I", head, 20, 144, 1, 2, 12, 0, 32, 4, 0, 1)
        chunk = bytes.fromhex("000000000000000000000001")
        bounds = (2).to_bytes(5, "big") + (5).to_bytes(5, "big")
        descriptor = bytes((4, 0, 0, 4, 0, 0, 0))
        toc.write_bytes(head + chunk + bounds + bytes(5) + descriptor +
                        (4).to_bytes(5, "little") + descriptor)
        self.assertEqual(Container(toc, blob).read(chunk.hex()), b"cdEFG")
        blob.write_bytes(b"abcdE")
        with self.assertRaisesRegex(ValueError, "межамі"):
            Container(toc, blob).read(chunk.hex())

    def test_foreign_mod_is_preserved(self):
        folder = fake_mod(self.root / "mods", b"foreign")
        stage = fake_mod(self.root / "stage", b"new")
        before = mod.hashes(mod.paths(folder))
        with self.assertRaisesRegex(ValueError, "чужы"):
            mod.install(folder, stage, self.root / "backup", SOURCE)
        with self.assertRaisesRegex(ValueError, "чужы"):
            mod.restore(folder)
        self.assertEqual(mod.hashes(mod.paths(folder)), before)
        self.assertFalse(mod.installed(folder, self.root / "game.utoc"))

    def test_failed_update_rolls_back_and_can_be_retried(self):
        folder = self.root / "mods"
        folder.mkdir()
        stage = fake_mod(self.root / "old", b"old")
        mod.install(folder, stage, self.root / "backup1", self.source())
        before = mod.hashes(mod.paths(folder))
        new_stage = fake_mod(self.root / "new", b"new")
        real_replace = mod.os.replace

        def fail_on_second(source, target):
            if source == new_stage / mod.FILES[1]:
                raise OSError("штучная памылка")
            return real_replace(source, target)

        with patch.object(mod.os, "replace", side_effect=fail_on_second), self.assertRaises(OSError):
            mod.install(folder, new_stage, self.root / "backup2", self.source())
        self.assertEqual(mod.hashes(mod.paths(folder)), before)
        self.assertTrue(mod.installed(folder, self.root / "game.utoc"))
        mod.install(folder, fake_mod(self.root / "retry", b"new"), self.root / "backup3", self.source())
        mod.restore(folder)
        self.assertEqual(list(folder.iterdir()), [])

    def test_restore_handles_aborted_install(self):
        folder = fake_mod(self.root / "mods", b"incoming")
        mod.write_mark(folder, {"current": {}, "pending": mod.hashes(mod.paths(folder))})
        (folder / mod.FILES[-1]).unlink()
        self.assertFalse(mod.installed(folder, self.root / "game.utoc"))
        mod.restore(folder)
        self.assertEqual(list(folder.iterdir()), [])

    def test_restore_cleans_other_files_if_one_is_busy(self):
        folder = fake_mod(self.root / "mods", b"installed")
        mod.write_mark(folder, {"current": mod.hashes(mod.paths(folder))})
        busy = folder / mod.FILES[0]
        digest = mod.sha256

        def read(path):
            if Path(path) == busy:
                raise PermissionError("заняты файл")
            return digest(path)

        with patch.object(mod, "sha256", side_effect=read), self.assertRaisesRegex(ValueError, "занятая"):
            mod.restore(folder)
        self.assertEqual({item.name for item in folder.iterdir()}, {busy.name, mod.MARK})
        mod.restore(folder)
        self.assertEqual(list(folder.iterdir()), [])

    def test_game_update_asks_to_install_again(self):
        """Мод замяняе табліцы цалкам, таму са старой версіі гульні не лічыцца ўсталяваным."""
        paks = self.root.joinpath(*mod.PAKS)
        paks.mkdir(parents=True)
        toc = paks / engine.TOC_NAME
        toc.write_bytes(b"toc 1")
        toc.with_suffix(".ucas").write_bytes(b"blob")

        def build(root, p, stage, work):
            for name in mod.FILES:
                (stage / name).write_bytes(toc.read_bytes() + name.encode("ascii"))
            return {"strings": 1, "stale": 0}

        def quiet(*_):
            pass

        with patch.object(engine, "build", side_effect=build):
            engine.apply(str(self.root), {}, log=quiet)
            self.assertTrue(engine.installed(str(self.root), {}))
            toc.write_bytes(b"toc 2")
            self.assertFalse(engine.installed(str(self.root), {}))
            engine.apply(str(self.root), {}, log=quiet)
        self.assertTrue(engine.installed(str(self.root), {}))
        toc.write_bytes(b"toc 3")           # выдаліць можна і пасля абнаўлення гульні
        engine.restore(str(self.root), {}, log=quiet)
        self.assertEqual(list(mod.mod_dir(self.root).iterdir()), [])

    def test_mark_with_bad_source_is_refused(self):
        folder = fake_mod(self.root / "mods", b"installed")
        for source in ("0" * 63, 1, None):
            mod.write_mark(folder, {"current": mod.hashes(mod.paths(folder)), "source": source})
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, "Некарэктная метка"):
                mod.read_mark(folder)

    def test_missing_retoc_is_explained(self):
        missing = self.root / retoc.FILE
        with patch.object(retoc, "tool_path", return_value=missing):
            with patch.object(retoc.sys, "platform", "linux"), self.assertRaisesRegex(ValueError, "толькі на Windows"):
                retoc.executable()
            with patch.object(retoc.sys, "platform", "win32"):
                with self.assertRaisesRegex(ValueError, "python -m belloc.retoc"):
                    retoc.executable()
                missing.write_bytes(b"changed")
                with patch.object(retoc.sys, "frozen", True, create=True), \
                        self.assertRaisesRegex(ValueError, "антывірус"):
                    retoc.executable()

    def test_partial_original_pair_links_to_steam_verification(self):
        paks = self.root.joinpath(*mod.PAKS)
        paks.mkdir(parents=True)
        (paks / engine.TOC_NAME).touch()
        with self.assertRaisesRegex(SystemExit, "Steam"):
            engine.apply(str(self.root), {})
        self.assertFalse(mod.mod_dir(self.root).exists())
