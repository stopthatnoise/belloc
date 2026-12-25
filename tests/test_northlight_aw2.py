"""COTR v2 і жыццёвы цыкл Alan Wake II на штучных файлах."""
import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from belloc import catalog, payload, tables
from belloc.engines.northlight import adapter, aw2, rmd, writes
from belloc.engines.northlight import aw2_archive as archive

from test_northlight_writes import every_step, put_snapshot, snapshot


def language_fixture(pc, lang="en", rows=None, padded=False):
    names = bytearray()

    def name(text):
        raw = text.encode()
        offset = len(names)
        names.extend(raw)
        return offset, len(raw)

    identifier = b"abcdefgh"
    blobs = archive.BLOB.pack(*name(f"../pc/base-{lang}-000.rmdblob"), identifier)
    dirs = b"".join(archive.FOLDER.pack(parent, 0, 0, 0, 0, *name(n))
                    for parent, n in ((0, ""), (0, "data"), (1, "locale"), (2, lang)))
    contents = [("keep.bin", b"original extra resource"),
                ("string_table.bin", rmd.build_st(rows or [("hello", "Hello"), ("bye", "Bye")]))]
    files, chunks = bytearray(), bytearray()
    blob = bytearray(archive.BLOB_HEADER + identifier)
    for fname, data in contents:
        files.extend(archive.FILE.pack(len(chunks), archive.CHUNK.size, 3, *name(fname), len(data), 0, 0))
        chunks.extend(archive.make_chunk(b"\0\0\0", len(blob), len(data), len(data)))
        blob.extend(data)
    blob_end, files_start = len(blobs), len(blobs) + len(dirs)
    names_start = files_start + len(files)
    if padded and (names_start + archive.align(len(names), 4)) % 8 == 0:
        names.extend(bytes(archive.align(len(names), 4) - len(names) + 4))
    tail = names_start + archive.align(len(names), 4)
    metadata = archive.align(tail, 8) if padded else tail
    table = blobs + dirs + files + names + bytes(-len(names) % 4 + metadata - tail) + chunks
    header = archive.TOC_HEADER.pack(int.from_bytes(b"COTR", "little"), 2, archive.TOC_HEADER.size,
                                     16, 0, 1, blob_end, 4, files_start, 2, names_start, len(names),
                                     tail, 0, metadata, 0, 0, 0, 0, 0, metadata, len(chunks))
    block = archive.make_chunk(b"\0\0\0", archive.TOC_START, len(table), len(table))
    (pc / f"base-{lang}.rmdtoc").write_bytes((header + block).ljust(archive.TOC_START, b"\0") + table)
    (pc / f"base-{lang}-000.rmdblob").write_bytes(blob)
    return contents[0][1]


class AlanWakeII(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pc = self.root / aw2.DIR
        self.pc.mkdir(parents=True)
        self.extra = language_fixture(self.pc)
        self.payload = {
            "northlight": {"format": "aw2", "ui_sha256": {name: "a" * 64 for name in archive.UI_PATHS}},
            "strings": {"strings": {"hello": "Вітаю", "bye": "Бывай"}},
            "src_hash": {"strings": {"hello": tables.src_hash("Hello"), "bye": tables.src_hash("Old")}},
        }

    def test_old_launcher_must_upgrade(self):
        schema = aw2.payload(self.payload)["schema"]
        self.assertEqual(schema, 6)
        entry = {"engine": "northlight", "payload_schema": schema}
        self.assertTrue(catalog.supported(entry))
        with patch.object(payload, "SCHEMA", 5):
            self.assertFalse(catalog.supported(entry))

    def test_text_preserves_companion_resource(self):
        toc, blob = (self.pc / n for n in aw2.TEXT)
        out_toc, out_blob = self.root / "aw2.rmdtoc", self.root / "aw2.rmdblob"
        expected = [("hello", "Вітаю"), ("bye", "Bye")]
        archive.write_text(expected, toc, blob, out_toc, out_blob)
        self.assertEqual(archive.read_text(out_toc, out_blob), expected)
        packed, _ = archive.language(out_toc, out_blob)
        _, entry = packed.file("data/locale/en/keep.bin")
        self.assertEqual(packed.read(self.root, entry, language_blob=out_blob)[0], self.extra)

    def test_mismatched_blob_stops(self):
        toc, blob = (self.pc / n for n in aw2.TEXT)
        blob.write_bytes(archive.BLOB_HEADER + b"12345678" + blob.read_bytes()[16:])
        with self.assertRaises(rmd.PairMismatch):
            archive.read_text(toc, blob)

    def test_install_again_and_restore(self):
        (self.pc / archive.TOC_NAME).write_bytes(b"original toc")
        original = {name: (self.pc / name).read_bytes() for name in aw2.REPLACED}

        class SyntheticUI:
            blobs = ()

            def verify_blob_headers(self, directory):
                pass

        def stage(_, toc, p, hashes, out):
            (out / archive.TOC_NAME).write_bytes(b"patched toc")
            (out / archive.BLOB_NAME).write_bytes(b"new overlay")

        with patch.object(archive, "Archive", side_effect=lambda data, kind="generic":
                          SyntheticUI() if kind == "generic" else real_archive(data, kind)), \
                patch.object(archive, "build_title_cards", side_effect=stage):
            copy = shutil.copyfile

            def fail_overlay(src, dst, **kwargs):
                if Path(dst) == self.pc / (archive.BLOB_NAME + writes.TMP):
                    raise OSError("synthetic write failure")
                return copy(src, dst, **kwargs)

            with patch.object(shutil, "copyfile", side_effect=fail_overlay):
                with self.assertRaisesRegex(SystemExit, "synthetic write failure"):
                    adapter.apply(str(self.root), self.payload, log=lambda *_: None)
            self.assertEqual({name: (self.pc / name).read_bytes() for name in aw2.REPLACED}, original)
            self.assertFalse((self.pc / archive.BLOB_NAME).exists())
            self.assertEqual(list(self.pc.glob("*.orig")) + list(self.pc.glob("*.bel")), [])
            for _ in range(2):
                result = adapter.apply(str(self.root), self.payload, log=lambda *_: None)
                self.assertEqual(result, {"strings": 1, "stale": 1, "title_cards": 21})
                self.assertTrue(adapter.installed(str(self.root), self.payload))
            target_toc = self.pc / aw2.TEXT[0]
            patched_toc = target_toc.read_bytes()
            target_toc.write_bytes(original[aw2.TEXT[0]])
            with self.assertRaisesRegex(SystemExit, "Epic"):
                adapter.apply(str(self.root), self.payload)
            target_toc.write_bytes(patched_toc)
            adapter.restore(str(self.root), self.payload, log=lambda *_: None)
        self.assertFalse(adapter.installed(str(self.root), self.payload))
        self.assertFalse((self.pc / archive.BLOB_NAME).exists())
        self.assertEqual({name: (self.pc / name).read_bytes() for name in aw2.REPLACED}, original)

    def test_interrupted_reinstall_is_recovered(self):
        """Абрыў паўторнай усталёўкі і выдалення: свае застаўкі не прымаюцца за чужыя."""
        (self.pc / archive.TOC_NAME).write_bytes(b"original toc")
        original = {f.name: f.read_bytes() for f in self.pc.iterdir()}
        version = 0

        class SyntheticUI:
            blobs = ()

            def verify_blob_headers(self, directory):
                pass

        def stage(_, toc, p, hashes, out):
            (out / archive.TOC_NAME).write_bytes(b"patched toc %d" % version)
            (out / archive.BLOB_NAME).write_bytes(b"overlay %d" % version)

        def quiet(*_):
            pass

        def apply(root):
            nonlocal version
            version += 1
            adapter.apply(str(root), self.payload, log=quiet)

        def restore(root):
            adapter.restore(str(root), self.payload, log=quiet)

        def installed():
            put_snapshot(self.pc, ready)
            return self.root

        with patch.object(archive, "Archive", side_effect=lambda data, kind="generic":
                          SyntheticUI() if kind == "generic" else real_archive(data, kind)), \
                patch.object(archive, "build_title_cards", side_effect=stage), patch.object(os, "fsync"):
            apply(self.root)
            ready = snapshot(self.pc)
            for action in (apply, restore):
                for resume in (apply, restore):
                    for verified in (False, True):
                        steps = 0
                        for step, root in every_step(installed, action):
                            steps += 1
                            with self.subTest(action=action.__name__, resume=resume.__name__,
                                              verified=verified, step=step):
                                if verified:        # крама вярнула свае файлы, лішнія не чапала
                                    for name, data in original.items():
                                        (self.pc / name).write_bytes(data)
                                if (self.pc / (aw2.TEXT[0] + writes.JOURNAL)).exists():
                                    self.assertFalse(adapter.installed(str(root), self.payload))
                                resume(root)
                                self.assertEqual(adapter.installed(str(root), self.payload), resume is apply)
                                restore(root)
                                self.assertEqual({f.name: f.read_bytes() for f in self.pc.iterdir()}, original)
                        self.assertGreater(steps, 8)

    def test_foreign_overlay_survives(self):
        foreign = self.pc / archive.BLOB_NAME
        foreign.write_bytes(b"foreign")
        before = hashlib.sha256(foreign.read_bytes()).digest()
        with self.assertRaisesRegex(SystemExit, "чужы файл"):
            adapter.apply(str(self.root), self.payload)
        self.assertEqual(hashlib.sha256(foreign.read_bytes()).digest(), before)

    def test_svg_cannot_embed_unexpected_elements(self):
        asset = self.root / "title_cards" / "chapter_tlh_be.svg"
        asset.parent.mkdir()
        asset.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10" viewBox="0 0 10 10">'
            '<title>Назва</title><path fill="#000000" fill-rule="nonzero" stroke="#000000" '
            'stroke-width="1" stroke-linejoin="round" d="M 0 0 Z"><script/></path></svg>',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(archive.FormatError, "Лішні змест"):
            archive.read_svg({"assets_root": str(self.root)}, "chapter_tlh", 10, 10)


real_archive = archive.Archive
