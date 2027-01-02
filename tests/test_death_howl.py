# SPDX-License-Identifier: GPL-3.0-or-later
"""Death Howl. Толькі штучныя даныя, без гульні, .NET і сеткі."""

import hashlib
import json
import struct
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "core"))
from belloc import engines, tables
from belloc.engines.death_howl import assets, strings
from belloc.engines.northlight import writes

engine = engines.get("unity-death-howl")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def package(source):
    return {"strings": {k: dict(v) for k, v in source.items()},
            "src_hash": {t: {k: tables.src_hash(s) for k, s in rows.items()} for t, rows in source.items()}}


class Format(unittest.TestCase):
    def sample(self):
        buf = bytearray(99)
        struct.pack_into(">QQ", buf, 24, 99, 88)
        struct.pack_into("<qqI", buf, 40, 2, 8, 3)
        struct.pack_into("<qqI", buf, 64, 1, 0, 2)
        buf[88:90], buf[96:] = b"ab", b"xyz"
        return buf

    def test_rewrite_and_readback(self):
        obj = assets.Assets(self.sample(), (40, 2))
        changes = {1: assets.field("Аб’ект")}
        data = obj.rewrite(changes)
        obj.verify(data, changes)
        self.assertEqual(assets.Assets(data, (40, 2)).get(2), b"xyz")
        data[-1] ^= 1
        with self.assertRaises(ValueError):
            obj.verify(data, changes)

    def test_bad_object_bounds_and_duplicates(self):
        for pid, off in ((1, 8), (2, -1), (2, 9)):
            buf = self.sample()
            struct.pack_into("<qq", buf, 40, pid, off)
            with self.subTest(pid=pid, off=off), self.assertRaises(ValueError):
                assets.Assets(buf, (40, 2))

    def test_unknown_or_overlapping_object(self):
        buf = self.sample()
        struct.pack_into("<q", buf, 48, 1)
        for key in (3, 2):
            with self.subTest(key=key), self.assertRaises(ValueError):
                assets.Assets(buf, (40, 2)).rewrite({key: b"z"})

    def test_field_and_padding(self):
        s = "Я\nў"
        raw = bytes(144) + assets.field(s)
        self.assertEqual(assets.text(raw), s)
        with self.assertRaises(ValueError):
            assets.text(raw[:-1])

    def test_wrong_dictionary(self):
        for data in ([], [{"translations": ["xx"]}] * 2558):
            with self.assertRaises((ValueError, IndexError)):
                assets.dictionary(bytes(28) + assets.field(json.dumps({"rows": data})))

    def test_full_layout(self):
        self.assertEqual(len(set(strings.CARDS)), 324)
        self.assertEqual(len(set(strings.PANEL)), 122)
        self.assertEqual(len(set(strings.PANEL) & set(strings.CARDS)), 11)
        self.assertEqual(len(set(strings.SHORT)), 13)
        self.assertEqual(len(set(assets.UI)), 35)
        self.assertEqual(len(engine.ORIGINAL), 6)
        self.assertTrue(engine.WINDOWS_ONLY)

    def test_two_lines(self):
        self.assertEqual(strings.two_lines("Я МЫ", 16), "Я\nМЫ")
        self.assertEqual(strings.two_lines("я-ты", 13), "я-\nты")
        for text in ("ЯЯЯ", "А\nБ\nВ", "Я\n", "А\nБББ"):
            self.assertIsNone(strings.two_lines(text, 16))
        with self.assertRaises(ValueError):
            strings.two_lines("❄", 68)

    def test_card_and_panel(self):
        with patch.object(strings, "CARDS", [1, 2]), patch.object(strings, "PANEL", [1, 2]):
            data = {1: "ЯЯЯЯЯЯ ЯЯЯЯЯ", 2: "ТЭСТ"}
            labels = strings.labels(data, {2: "А"})
            self.assertEqual(labels["panel"][data[1]], "Яяяяяя\nяяяяя")
            self.assertEqual(labels["card"][data[1]], data[1])
            self.assertEqual(labels["card"][data[2]], "А")
            with self.assertRaises(ValueError):
                strings.labels({1: "А", 2: "А"}, {2: "Б"})

    def test_display_and_placeholders(self):
        original = "{TEST_ID}{word} [N] ¢"
        en = strings.display(original)
        self.assertEqual(strings.game(en), original)
        source = {"a": {"1": en}}
        p = package(source)
        p["strings"]["a"]["1"] = en.replace("word", "слова")
        self.assertEqual(strings.validate(source, p)["a"][1], "{TEST_ID}{слова} [N] ¢")
        for marker in ("TEST_ID", "[N]", "¢", "</term>", "<term>"):
            p["strings"]["a"]["1"] = en.replace(marker, "")
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                strings.validate(source, p)

    def test_pairs(self):
        extra = {67: "a ", 68: " b"}
        src = strings.units({}, extra)
        self.assertEqual(src["effects"], {"67": "a {0} b"})
        p = package(src)
        p["strings"]["effects"]["67"] = "Колькасць ({0})."
        self.assertEqual(strings.validate(src, p)["effects"][67].split("{0}"), ["Колькасць (", ")."])
        p["strings"]["effects"]["67"] = "Колькасць."
        with self.assertRaisesRegex(ValueError, "effects/67.*падстановак"):
            strings.validate(src, p)

    def test_keys_hashes_and_text(self):
        src = {"x": {"1": "a"}}
        for value in ("", " \n", "\0", "а\r", 42):
            p = package(src)
            p["strings"]["x"]["1"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                strings.validate(src, p)
        for field in ("src_hash", "strings"):
            p = package(src)
            p[field]["x"]["2"] = "b"
            with self.assertRaises(ValueError):
                strings.validate(src, p)
        p = package(src)
        p["src_hash"]["x"]["1"] = "bad"
        with self.assertRaises(ValueError):
            strings.validate(src, p)

    def test_wrong_dll(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(engine.twag_tools, "_run") as run:
            path = Path(tmp, "test.dll")
            path.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                engine._literals(Path(tmp), None, path)
            run.assert_not_called()


class Cycle(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.data = {k: str(i).encode() for i, k in enumerate(engine.ORIGINAL)}
        self.build = replace(engine.BUILD, original={k: digest(v) for k, v in self.data.items()},
                             standalone={k: digest(b"separate") for k in self.data}, stage=self.stage)
        self.files = self.build.targets(self.root)
        for t, data in zip(self.files, self.data.values(), strict=True):
            target = Path(t.path)
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data)

    def stage(self, sources, p, tmp):
        files = []
        for i, path in enumerate(sources.values()):
            f = tmp / str(i)
            f.write_bytes(path.read_bytes() + b"!")
            files.append(str(f))
        return files, len(files)

    def state(self):
        return {p.relative_to(self.root): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def apply(self):
        self.build.apply(self.root, {}, log=lambda *_: None)

    def test_reinstall_and_steam(self):
        before = self.state()
        self.apply()
        once = self.state()
        self.apply()
        self.assertEqual(once, self.state())
        self.assertTrue(self.build.installed(self.root, {}))
        t = self.files[-1]
        Path(t.path).write_bytes(Path(t.orig).read_bytes())
        self.assertFalse(self.build.installed(self.root, {}))
        self.apply()
        self.assertEqual(once, self.state())
        self.build.restore(self.root, {}, log=lambda *_: None)
        self.assertEqual(before, self.state())

    def test_standalone_or_unknown(self):
        for data, message in ((b"separate", "unins000"), (b"changed", "Steam")):
            Path(self.files[-1].path).write_bytes(data)
            before = self.state()
            with self.assertRaisesRegex(SystemExit, message):
                self.apply()
            self.assertEqual(before, self.state())

    def test_rollback(self):
        before = self.state()
        real = writes._put

        def fail(src, dst):
            if str(dst) == self.files[3].path:
                raise OSError("test")
            real(src, dst)

        with patch.object(writes, "_put", side_effect=fail), self.assertRaises(SystemExit):
            self.apply()
        self.assertEqual(before, self.state())

    def test_bad_backup(self):
        self.apply()
        Path(self.files[-1].orig).write_bytes(b"bad")
        before = self.state()
        with self.assertRaises(SystemExit):
            self.build.restore(self.root, {})
        self.assertEqual(before, self.state())
