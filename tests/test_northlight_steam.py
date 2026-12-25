"""Новыя моўныя пакеты на штучных файлах."""
import json
import os
import shutil
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from belloc import catalog, payload, tables
from belloc.engines.northlight import adapter, aw2_archive as cotr, legacy, rmd, steam, writes
from belloc.install.target import sha256

from test_northlight_aw2 import language_fixture
from test_northlight_writes import every_step, put_snapshot, snapshot


def control_fixture(pair, rows):
    index, blob = (Path(t.path) for t in pair)
    index.parent.mkdir(parents=True, exist_ok=True)
    text = rmd.build_st(rows)
    names = b"string_table.bin\0"
    header = bytearray(153 + 60)
    struct.pack_into("<B6I", header, 0, 0, 9, 0, 1, 0, 0, len(names))
    struct.pack_into("<3QI", header, 153 + 24, 0, 0, len(text), zlib.crc32(text))
    index.write_bytes(header + names)
    blob.write_bytes(text.ljust(-len(text) % 16 + len(text), b"\0"))


def translation(kind, rows, sources):
    return {"northlight": {"format": kind}, "strings": {"strings": rows},
            "src_hash": {"strings": {key: tables.src_hash(value) for key, value in sources.items()}}}


class NorthlightSteam(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_old_launcher_must_upgrade(self):
        for kind in (steam.ALAN_WAKE, steam.CONTROL, steam.FIREBREAK):
            with self.subTest(kind=kind):
                section = {"format": kind}
                if kind == steam.ALAN_WAKE:
                    section["en_sha256"] = ["a" * 64, "b" * 64]
                schema = steam.payload({"northlight": section})["schema"]
                self.assertEqual(schema, 7)
                entry = {"engine": "northlight", "payload_schema": schema}
                self.assertTrue(catalog.supported(entry))
                with patch.object(payload, "SCHEMA", 6):
                    self.assertFalse(catalog.supported(entry))

    def test_firebreak_text_padding_and_failed_write(self):
        pc = self.root / "data_pack2/pc"
        pc.mkdir(parents=True)
        language_fixture(pc, "en", padded=True)
        language_fixture(pc, "ru", [("hello", "Здравствуй"), ("bye", "Прощай")])
        p = translation(steam.FIREBREAK, {"hello": "Вітаю", "bye": "Бывай"}, {"hello": "Hello", "bye": "Old"})
        _, target = steam.inputs(self.root, p)
        originals = [Path(t.path).read_bytes() for t in target]
        copy = shutil.copyfile

        def fail_once(src, dst, **kwargs):
            if dst == target[1].path + writes.TMP and Path(src).name == Path(target[1].path).name:
                raise OSError("synthetic write failure")
            return copy(src, dst, **kwargs)

        with patch.object(steam.shutil, "copyfile", side_effect=fail_once):
            with self.assertRaisesRegex(SystemExit, "synthetic write failure"):
                adapter.apply(self.root, p)
        self.assertEqual([Path(t.path).read_bytes() for t in target], originals)
        self.assertFalse(any(Path(path).exists() for t in target for path in (t.orig, t.mark)))
        self.assertEqual(adapter.apply(self.root, p), {"strings": 1, "stale": 1})
        self.assertEqual(cotr.read_text(*(t.path for t in target), "ru"), [("hello", "Вітаю"), ("bye", "Прощай")])
        Path(target[0].path).write_bytes(originals[0])
        with self.assertRaisesRegex(SystemExit, "Steam"):
            adapter.restore(self.root, p)

    def test_firebreak_keeps_selected_source_values(self):
        p = translation(steam.FIREBREAK, {"ui": "Вітаю"}, {"ui": "Hello"})
        p["northlight"]["keep_source_keys"] = ["brand", "absent", "marker"]
        rows, done, stale = steam.translated_rows(
            steam.FIREBREAK, {"ui": "Hello", "brand": "Untranslated name", "marker": ""},
            [("ui", "Привет"), ("brand", "Название"), ("absent", "Старый"), ("marker", "Old")], p,
        )
        self.assertEqual(rows, [
            ("ui", "Вітаю"), ("brand", "Untranslated name"), ("absent", "Старый"), ("marker", ""),
        ])
        self.assertEqual((done, stale), (1, 0))

    def test_control_apply_extract_and_restore(self):
        p = translation(steam.CONTROL, {"one": "Адзін", "new": "Новы", "ru_only": "З рускай", "stale": "Стары",
                                        "ru_stale": "Састарэлы"},
                        {"one": "One", "new": "New", "ru_only": "Русский", "stale": "Previous",
                         "ru_stale": "Раньше"})
        source, target = steam.inputs(self.root, p)
        control_fixture(source, [("one", "One"), ("new", "New"), ("stale", "Current")])
        control_fixture(target, [("one", "Один"), ("one", ""), ("ru_only", "Русский"), ("stale", "Предыдущий"),
                                 ("ru_stale", "Сейчас")])
        originals = [Path(t.path).read_bytes() for t in target]
        loc = SimpleNamespace(game_dir=self.root, section=lambda _: p["northlight"], steam_buildid=lambda: "42")
        dest = self.root / "source"
        adapter.extract(loc, dest)
        self.assertEqual(json.loads((dest / "en.json").read_text(encoding="utf-8"))["strings"]["new"], "New")
        self.assertEqual(adapter.apply(self.root, p), {"strings": 3, "stale": 2})
        arc = legacy.Archive(*(t.path for t in target), 9)
        self.assertEqual(rmd.parse_st(arc.read("string_table.bin")),
                         [("one", "Адзін"), ("one", "Адзін"), ("ru_only", "З рускай"),
                          ("stale", "Current"), ("ru_stale", "Сейчас"), ("new", "Новы")])
        adapter.restore(self.root, p)
        self.assertEqual([Path(t.path).read_bytes() for t in target], originals)

    def test_locked_game_file_leaves_no_traces(self):
        p = translation(steam.CONTROL, {"one": "Адзін"}, {"one": "One"})
        source, target = steam.inputs(self.root, p)
        control_fixture(source, [("one", "One")])
        control_fixture(target, [("one", "Один")])
        originals = [Path(t.path).read_bytes() for t in target]
        replace = os.replace

        def locked(src, dst, **kwargs):
            if dst == target[0].path:
                raise PermissionError("synthetic lock")
            return replace(src, dst, **kwargs)

        with patch.object(os, "replace", side_effect=locked):
            with self.assertRaisesRegex(SystemExit, "synthetic lock"):
                adapter.apply(self.root, p)
        self.assertEqual([Path(t.path).read_bytes() for t in target], originals)
        self.assertFalse(any(Path(f).exists() for t in target for f in (t.orig, t.mark)))
        self.assertEqual(adapter.apply(self.root, p), {"strings": 1, "stale": 0})

    def test_interrupted_work_is_recovered(self):
        """Control: абрыў на кожным кроку, потым або выдаленне, або новая ўсталёўка."""
        p = translation(steam.CONTROL, {"one": "Адзін"}, {"one": "One"})
        originals, count = [], 0

        def fresh():
            nonlocal originals, count
            count += 1
            root = self.root / str(count)
            source, target = steam.inputs(root, p)
            control_fixture(source, [("one", "One")])
            control_fixture(target, [("one", "Один")])
            originals = [Path(t.path).read_bytes() for t in target]
            return root

        def installed():
            root = fresh()
            adapter.apply(root, p, log=quiet)
            return root

        def quiet(*_):
            pass

        with patch.object(os, "fsync"):
            for prepare, action in ((fresh, adapter.apply), (installed, adapter.apply), (installed, adapter.restore)):
                for resume in (adapter.restore, adapter.apply):
                    steps = 0
                    for step, root in every_step(prepare, lambda r: action(r, p, log=quiet)):
                        steps += 1
                        with self.subTest(prepare=prepare.__name__, action=action.__name__,
                                          resume=resume.__name__, step=step):
                            _, target = steam.inputs(root, p)
                            if writes.unfinished(target):
                                self.assertFalse(adapter.installed(root, p))
                            resume(root, p, log=quiet)
                            self.assertEqual(adapter.installed(root, p), resume is adapter.apply)
                            adapter.restore(root, p, log=quiet)
                            _, target = steam.inputs(root, p)
                            self.assertEqual([Path(t.path).read_bytes() for t in target], originals)
                            self.assertEqual(sorted(f.name for f in Path(target[0].path).parent.iterdir()
                                                    if "-ru" in f.name),
                                             sorted(Path(t.path).name for t in target))
                    self.assertGreater(steps, 3)

    def test_firebreak_with_title_cards_is_recovered(self):
        """Firebreak: тэкст і застаўкі разам, абрыў і паўторнай усталёўкі, і выдалення."""
        p = translation(steam.FIREBREAK, {"hello": "Вітаю"}, {"hello": "Hello"})
        p["northlight"]["ui_sha256"] = "a" * 64
        pc = self.root / "data_pack2/pc"
        pc.mkdir(parents=True)
        language_fixture(pc, "en")
        language_fixture(pc, "ru", [("hello", "Здравствуй")])
        (pc / cotr.TOC_NAME).write_bytes(b"original toc")
        original = {f.name: f.read_bytes() for f in pc.iterdir()}
        archive, version = cotr.Archive, 0

        def stage(pc, toc, names, p, digest, output):
            (output / cotr.TOC_NAME).write_bytes(b"patched toc %d" % version)
            (output / cotr.BLOB_NAME).write_bytes(b"overlay %d" % version)

        def quiet(*_):
            pass

        def apply(root):
            nonlocal version
            version += 1
            adapter.apply(root, p, log=quiet)

        def restore(root):
            adapter.restore(root, p, log=quiet)

        def installed():
            put_snapshot(pc, ready)
            return self.root

        with patch.object(cotr, "Archive", side_effect=lambda data, kind="generic":
                          SimpleNamespace(blobs=()) if kind == "generic" else archive(data, kind)), \
                patch.object(steam.firebreak, "donors", return_value=([], [])), \
                patch.object(steam.firebreak, "stage", side_effect=stage), patch.object(os, "fsync"):
            apply(self.root)
            ready = snapshot(pc)
            for action in (apply, restore):
                for resume in (apply, restore):
                    steps = 0
                    for step, root in every_step(installed, action):
                        steps += 1
                        with self.subTest(action=action.__name__, resume=resume.__name__, step=step):
                            if (pc / ("base-ru.rmdtoc" + writes.JOURNAL)).exists():
                                self.assertFalse(adapter.installed(root, p))
                            resume(root)
                            self.assertEqual(adapter.installed(root, p), resume is apply)
                            restore(root)
                            self.assertEqual({f.name: f.read_bytes() for f in pc.iterdir()}, original)
                    self.assertGreater(steps, 8)

    def test_alan_wake_requires_matching_pair_hashes(self):
        p = translation(steam.ALAN_WAKE, {"hello": "Вітаю"}, {"hello": "Hello"})
        _, target = steam.inputs(self.root, p)
        index, blob = [Path(t.path) for t in target]
        index.parent.mkdir()
        data = rmd.build_st([("hello", "Hello")])
        legacy.write_v2(b"\x01" + bytes(144), {steam.AW_TABLE: data}, index, blob)
        self.assertEqual(legacy.Archive(index, blob, 2).read(steam.AW_TABLE), data)
        p["northlight"]["en_sha256"] = [sha256(t.path) for t in target]
        blob.write_bytes(blob.read_bytes() + b"\0")
        with self.assertRaisesRegex(SystemExit, "Англійскі пакет Alan Wake змяніўся"):
            adapter.apply(self.root, p)
        self.assertFalse(any(Path(t.orig).exists() for t in target))


if __name__ == "__main__":
    unittest.main()
