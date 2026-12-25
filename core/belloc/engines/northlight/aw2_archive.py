# SPDX-License-Identifier: GPL-3.0-or-later
"""Архівы COTR v2 і застаўкі Alan Wake II, на аснове зборшчыка Дзеда Агея."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import struct
import xml.etree.ElementTree as ET
import zlib

from ... import payload
from ...install import paths
from . import rmd
from .generic import FormatError


TOC_NAME = "base-generic.rmdtoc"
BLOB_NAME = "base-generic-belloc.rmdblob"
OVERLAY_PATH = "../pc/" + BLOB_NAME
UI_PATHS = {
    "main": "data/uiresources/game/ui/main/main.ui",
    "menu": "data/uiresources/game/ui/menu/menu.ui",
    "computer": "data/uiresources/game/world/computer/computer.ui",
}
CHAPTERS = [f"chapter_initiation_{i:02d}" for i in range(1, 10)] + [
    f"chapter_return_{i:02d}" for i in range(10) if i != 5
]
OPENING = ("alan", "wake")
SYMBOLS = "uiresources/game/symbols/chapter_titles/"
UI_TAG = bytes.fromhex("3fb34dd3")
UI_HEADER = struct.Struct("<5I")
TOC_HEADER = struct.Struct("<22I")
FILE = struct.Struct("<8I")
FOLDER = struct.Struct("<7I")
BLOB = struct.Struct("<II8s")
CHUNK = struct.Struct("<3s5sII")
TOC_START = 0x1000
BLOB_HEADER = b"blBR\x01\x00\x00\x00"



LEGACY_OVERLAY = "../pc/base-generic-belarusian.rmdblob"
ST_PATH = "data/locale/en/string_table.bin"


def decompress(data, size):
    return rmd.lz4_decompress(data, 0, len(data), size)


def blob_path(pc, name):
    _, folder, filename = name.split("/")
    return Path(paths.inside(pc.parent, paths.name(folder), paths.name(filename)))


def asset_name(basename):
    return f"title_cards/{basename}_be.svg"


def assets():
    return [asset_name(name) for name in (*CHAPTERS, "chapter_tlh",
                                          *("title_sequence_" + name for name in OPENING))]


def language(toc_path, blob, lang="en"):
    toc = Archive(Path(toc_path).read_bytes(), lang)
    require(len(toc.blobs) == 1, "Невядомы набор blob моўнага пакета")
    identifier, = toc.blobs.values()
    blob = Path(blob)
    with blob.open("rb") as f:
        if f.read(16) != BLOB_HEADER + identifier:
            raise rmd.PairMismatch("TOC і моўны blob не супадаюць")
    return toc, blob


def read_text(toc_path, blob, lang="en"):
    toc, blob = language(toc_path, blob, lang)
    path = ST_PATH.replace("/en/", f"/{lang}/")
    return rmd.parse_st(toc.read(blob.parent, toc.file(path)[1], language_blob=blob)[0])


def write_text(entries, toc_path, blob, out_toc, out_blob, lang="en"):
    toc, blob = language(toc_path, blob, lang)
    entry, file = toc.file(ST_PATH.replace("/en/", f"/{lang}/"))
    start, length = file[:2]
    h = toc.header.copy()
    require(file[6:] == (0, 0) and start + length == h[21],
            "Табліца радкоў больш не апошняя ў моўным пакеце")
    _, old_chunks = toc.read(blob.parent, file, language_blob=blob)
    cut = min(chunk[1] for chunk in old_chunks)
    for offset in range(h[20], h[20] + start, CHUNK.size):
        flags, address, size, packed = chunk_at(toc.data, offset)
        require(flags[1] == 0 and address >= 16 and address + (packed if flags[0] & 0x10 else size) <= cut,
                "Кавалак іншага рэсурсу перакрывае табліцу радкоў")

    data = rmd.build_st(entries)
    chunk_size = old_chunks[0][2]
    count = max(1, len(data) // chunk_size)
    table = bytearray(toc.data[:h[20] + start])
    with Path(out_blob).open("wb") as dst, blob.open("rb") as src:
        while dst.tell() < cut:
            block = src.read(min(cut - dst.tell(), 1 << 20))
            require(bool(block), "Няпоўны моўны blob")
            dst.write(block)
        for i in range(count):
            end = (i + 1) * chunk_size if i + 1 < count else len(data)
            part = data[i * chunk_size:end]
            packed = rmd.lz4_compress(part)
            dst.write(bytes(-dst.tell() % 16))
            flags = bytes((0x10, 0, old_chunks[0][0][2]))
            table.extend(make_chunk(flags, dst.tell(), len(part), len(packed)))
            dst.write(packed)
    struct.pack_into("<I", table, entry + 4, count * CHUNK.size)
    struct.pack_into("<I", table, entry + 20, len(data))
    h[21] = len(table) - h[20]
    Path(out_toc).write_bytes(toc.pack(table, h, rmd.lz4_compress))
    require(read_text(out_toc, out_blob, lang) == entries, "Кантрольнае чытанне тэксту не супала")


def require(condition, message):
    if not condition:
        raise FormatError(message)


def align(size, boundary):
    return (size + boundary - 1) // boundary * boundary


def chunk_at(data, offset):
    flags, address, length, stored = CHUNK.unpack_from(data, offset)
    return flags, int.from_bytes(address, "little"), length, stored


def make_chunk(flags, offset, length, stored):
    return CHUNK.pack(flags, offset.to_bytes(5, "little"), length, stored)


def unpack_chunk(chunk, packed, decompress):
    flags, _, length, stored = chunk
    compressed = flags[0] & 0x10
    require(len(packed) == (stored if compressed else length), "Няпоўны блок Northlight")
    data = decompress(packed, length) if compressed else packed
    require(len(data) == length, "Няправільны памер блока Northlight")
    return data


class Archive:
    def __init__(self, raw, kind="generic"):
        self.raw = raw
        self.kind = kind
        self.decompress = decompress
        require(len(raw) >= TOC_START, "Няпоўны загаловак COTR")
        self.header = h = list(TOC_HEADER.unpack_from(raw))
        require(raw[:4] == b"COTR" and h[1:3] == [2, TOC_HEADER.size],
                "Непадтрыманы фармат COTR v2")
        require(0 < h[3] < TOC_START - h[2] and h[3] % CHUNK.size == 0,
                "Пашкоджана табліца блокаў TOC")
        self.blocks = [chunk_at(raw, i) for i in range(h[2], h[2] + h[3], CHUNK.size)]
        parts = []
        end = TOC_START
        for chunk in self.blocks:
            flags, offset, size, stored = chunk
            require(offset >= end and size > 0, "Пашкоджаны блок TOC")
            end = offset + (stored if flags[0] & 0x10 else size)
            parts.append(unpack_chunk(chunk, raw[offset:end], decompress))
        self.data = data = b"".join(parts)
        names_metadata_end = h[12] + h[13] * 8
        require(0 < h[5] <= 256 and h[6] == h[5] * BLOB.size
                and h[8] == h[6] + h[7] * FOLDER.size
                and h[10] == h[8] + h[9] * FILE.size
                and h[12] == align(h[10] + h[11], 4)
                and h[14] in (names_metadata_end, align(names_metadata_end, 8))
                and not any(data[names_metadata_end:h[14]])
                and h[16:20] == [0, 0, 0, 0] and h[20] == h[14] + h[15]
                and h[21] % CHUNK.size == 0 and h[20] + h[21] == len(data),
                "Змянілася структура TOC")
        self.blobs = {}
        for i in range(h[5]):
            offset, length, identifier = BLOB.unpack_from(data, i * BLOB.size)
            name = self.name(offset, length)
            require(name not in self.blobs and (
                re.fullmatch(r"\.\./(?:pc|generic)/base-generic-[0-9]{3}\.rmdblob", name)
                    or name in (OVERLAY_PATH, LEGACY_OVERLAY)
                if kind == "generic" else name == f"../pc/base-{kind}-000.rmdblob"), "Невядомы blob у TOC")
            self.blobs[name] = identifier

    def name(self, offset, length):
        start, size = self.header[10:12]
        require(offset + length <= size, "Імя за межамі табліцы радкоў Northlight")
        return self.data[start + offset:start + offset + length].decode("utf-8")

    def file(self, path):
        h = self.header
        parent = 0
        pieces = path.split("/")
        for dirname in pieces[:-1]:
            for index, folder in enumerate(FOLDER.iter_unpack(self.data[h[6]:h[8]])):
                if folder[0] == parent and self.name(folder[5], folder[6]) == dirname:
                    parent = index
                    break
            else:
                raise FormatError("У пакеце няма каталога " + dirname)
        for index, file in enumerate(FILE.iter_unpack(self.data[h[8]:h[10]])):
            if file[2] == parent and self.name(file[3], file[4]) == pieces[-1]:
                return h[8] + index * FILE.size, file
        raise FormatError("У пакеце няма файла " + path)

    def resource_blobs(self, file):
        start, length = file[:2]
        h = self.header
        require(start % CHUNK.size == 0 and length % CHUNK.size == 0
                and 0 < length and start + length <= h[21], "Некарэктны запіс рэсурсу ў TOC")
        names = list(self.blobs)
        indices = {self.data[i + 1] for i in range(h[20] + start, h[20] + start + length, CHUNK.size)}
        require(max(indices) < len(names), "Невядомы blob рэсурсу")
        return [names[i] for i in sorted(indices)]

    def read(self, pc, file, overlay=None, language_blob=None):
        start, chunk_bytes, _, _, _, size, metadata, metadata_size = file
        h = self.header
        meta = h[14] + metadata
        crc = None
        if self.kind == "generic":
            require(metadata_size >= 48 and meta + metadata_size <= h[20]
                    and self.data[meta:meta + 4] == b"DMKP", "Невядомыя метаданыя інтэрфейсу")
            length, crc = struct.unpack_from("<QI", self.data, meta + 36)
            require(length == size, "Памер інтэрфейсу ў метаданых адрозніваецца")
        require(start % CHUNK.size == 0 and chunk_bytes % CHUNK.size == 0
                and 0 < chunk_bytes and start + chunk_bytes <= h[21], "Некарэктны запіс рэсурсу ў TOC")
        names = list(self.blobs)
        chunks = [chunk_at(self.data, h[20] + i) for i in range(start, start + chunk_bytes, CHUNK.size)]
        parts = []
        for chunk in chunks:
            flags, offset, unpacked, packed = chunk
            require(flags[1] < len(names) and offset >= 16, "Некарэктны зрух блока рэсурсу")
            name = names[flags[1]]
            source = language_blob or (overlay if name == OVERLAY_PATH and overlay is not None else blob_path(pc, name))
            with source.open("rb") as fh:
                fh.seek(offset)
                blob_data = fh.read(packed if flags[0] & 0x10 else unpacked)
            parts.append(unpack_chunk(chunk, blob_data, self.decompress))
        data = b"".join(parts)
        require(len(data) == size and (crc is None or zlib.crc32(data) == crc),
                "Не супалі памер або кантрольная сума рэсурсу")
        return data, chunks

    def verify_blob_headers(self, pc, names=None):
        for name in self.blobs if names is None else names:
            identifier = self.blobs[name]
            with blob_path(pc, name).open("rb") as fh:
                if fh.read(16) != BLOB_HEADER + identifier:
                    raise rmd.PairMismatch("TOC і blob не супадаюць: " + name)

    def pack(self, table, header, compress):
        output = bytearray(self.raw[:TOC_START])
        cursor = 0
        for i, old in enumerate(self.blocks):
            stop = cursor + old[2] if i + 1 < len(self.blocks) else len(table)
            part = bytes(table[cursor:stop])
            body = compress(part)
            flags = bytes((old[0][0] | 0x10, *old[0][1:]))
            output.extend(bytes(-len(output) % 16))
            record = make_chunk(flags, len(output), len(part), len(body))
            entry = header[2] + i * CHUNK.size
            output[entry:entry + CHUNK.size] = record
            output.extend(body)
            cursor = stop
        TOC_HEADER.pack_into(output, 0, *header)
        return bytes(output)


class UiResources:
    """Чытае ўбудаваныя рэсурсы. Знешнія спасылкі і прывязкі захоўваюцца."""

    def __init__(self, data, *, allow_gaps=False):
        self.data = data
        require(data[:8] == UI_TAG + b"\x02\0\0\0" and struct.unpack_from("<I", data, 8)[0] == len(data),
                "Непадтрыманы загаловак пакета інтэрфейсу")
        name_size, = struct.unpack_from("<I", data, 44)
        index = 48 + name_size
        count, = struct.unpack_from("<I", data, index)
        index += 4
        self.embedded = {}
        for _ in range(count):
            tag, version, record_length, kind, fields = UI_HEADER.unpack_from(data, index)
            name_size, = struct.unpack_from("<I", data, index + 20)
            start = index + 24
            after_name = start + name_size
            end = index + record_length
            require((tag, version, kind, fields) == (0xd34db33f, 2, 0x4edae845, 3)
                    and end == after_name + 52 and data[end - 4:end] == UI_TAG
                    and data[after_name:after_name + 20] == bytes.fromhex("3fb34dd30200000020000000d572fc1b01000000")
                    and data[after_name + 28:after_name + 32] == UI_TAG,
                    "Непадтрыманы запіс рэсурсу інтэрфейсу")
            location = after_name + 32
            offset, size = struct.unpack_from("<QQ", data, location)
            if data[after_name + 20:after_name + 28] == b"\xff" * 8:
                name = data[start:after_name].decode("utf-8").lower()
                require(name not in self.embedded, "Паўтор назвы рэсурсу: " + name)
                self.embedded[name] = (offset, size, location)
            index = end
        self.start = index + 4
        length, = struct.unpack_from("<I", data, index)
        self.end = self.start + length
        cursor = 0
        for offset, size, _ in sorted(self.embedded.values()):
            require((offset >= cursor if allow_gaps else offset == cursor) and size > 0,
                    "Нечаканы парадак убудаваных рэсурсаў")
            cursor = offset + size
        require((cursor <= length if allow_gaps else cursor == length) and self.end <= len(data),
                "Не супала даўжыня рэсурсаў інтэрфейсу")

    def get(self, name):
        offset, size, _ = self.embedded[name]
        return self.data[self.start + offset:self.start + offset + size]

    def replace(self, replacements):
        require(replacements.keys() <= self.embedded.keys(), "У інтэрфейсе няма рэсурсаў: " +
                ", ".join(sorted(replacements.keys() - self.embedded.keys())))
        head = bytearray(self.data[:self.start])
        payload = bytearray()
        for name, (_, _, index) in sorted(self.embedded.items(), key=lambda item: item[1][0]):
            resource = replacements.get(name)
            if resource is None:
                resource = self.get(name)
            struct.pack_into("<QQ", head, index, len(payload), len(resource))
            payload.extend(resource)
        end = self.data[self.end:]
        struct.pack_into("<I", head, self.start - 4, len(payload))
        struct.pack_into("<I", head, 8, len(head) + len(payload) + len(end))
        return bytes(head + payload + end)


def read_svg(p, basename, width, height):
    with open(payload.asset(p, asset_name(basename)), "rb") as source:
        raw = source.read(512 * 1024 + 1)
    require(len(raw) <= 512 * 1024 and b"<!" not in raw, "Некарэктны SVG: " + basename)
    data = raw.decode("utf-8-sig").strip()
    root = ET.fromstring(data)
    namespace = "{http://www.w3.org/2000/svg}"
    expected = {"width": str(width), "height": str(height), "viewBox": f"0 0 {width} {height}"}
    require(root.tag == namespace + "svg" and root.attrib == expected
            and [node.tag for node in root] == [namespace + "title", namespace + "path"],
            "Нечаканы фармат SVG: " + basename)
    title, outline = root
    require(not title.attrib and not len(title) and not len(outline)
            and not (root.text or "").strip() and not (outline.text or "").strip()
            and all(not (node.tail or "").strip() for node in root),
            "Лішні змест SVG: " + basename)
    require(set(outline.attrib) == {"fill", "fill-rule", "stroke", "stroke-width", "stroke-linejoin", "d"}
            and all(re.fullmatch(r"#[0-9a-fA-F]{6}", outline.get(attr)) for attr in ("fill", "stroke"))
            and outline.get("fill-rule") == "nonzero" and outline.get("stroke-linejoin") == "round"
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", outline.get("stroke-width"))
            and re.fullmatch(r"[MLCZ0-9. -]+", outline.get("d")), "Некарэктны контур: " + basename)
    return re.sub(r"<title>[^<]*</title>", "", data).encode("utf-8")


def opening_html(html, p):
    for name in OPENING:
        original = ('<img class="title-sequence__image" '
                    'data-bind-rmd-stream-resource="{{ui_title_sequence_%s_src}}.value" '
                    'data-bind-if="{{ui_title_sequence_%s_show}}.value">' % (name, name)).encode("ascii")
        require(html.count(original) == 1, "Змяніўся пачатковы тытр: " + name)
        svg = read_svg(p, "title_sequence_" + name, 2667, 1500)
        svg = svg.replace(b'width="2667" height="1500"', b'width="100%" height="100%"', 1)
        keep = original[:-2] + b" &amp;&amp; {{ui_locale}}.value != 'en'\">"
        localized = (('<div class="title-sequence__image" data-bind-if="'
                      '{{ui_title_sequence_%s_show}}.value &amp;&amp; {{ui_locale}}.value == \'en\'">' % name)
                     .encode("ascii") + svg + b"</div>")
        html = html.replace(original, keep + localized, 1)
    return html


def patch_ui(data, kind, p):
    ui = UiResources(data)
    replacements = {}
    for chapter in CHAPTERS:
        original = SYMBOLS + "en/" + chapter + "_en.svg"
        require(ui.get(original).lstrip().startswith(b"<svg"), "Няма SVG: " + original)
        replacements[original] = read_svg(p, chapter, 1920, 1080)
    if kind == "main":
        lake = SYMBOLS + "dlc/tlh/chapter_tlh_en.svg"
        require(ui.get(lake).lstrip().startswith(b"<svg"), "Няма SVG: " + lake)
        replacements[lake] = read_svg(p, "chapter_tlh", 1920, 1080)
        main = "uiresources/game/ui/main/main.html"
        replacements[main] = opening_html(ui.get(main), p)
    patched = ui.replace(replacements)
    check = UiResources(patched)
    require(check.embedded.keys() == ui.embedded.keys() and check.data[check.end:] == ui.data[ui.end:]
            and all(check.get(name) == (replacements[name] if name in replacements else ui.get(name))
                    for name in ui.embedded), "Не супалі рэсурсы інтэрфейсу пасля запісу")
    return patched


def build_title_cards(pc, toc, p, expected_hashes, output):
    def transform(kind, original):
        require(hashlib.sha256(original).hexdigest() == expected_hashes[kind],
                "Інтэрфейс гульні змяніўся: " + kind)
        return patch_ui(original, kind, p)

    build_ui_overlay(pc, toc, UI_PATHS, transform, output)


def build_ui_overlay(pc, toc, resources, transform, output):
    h = toc.header
    require(h[5] < 256 and OVERLAY_PATH not in toc.blobs, "Нельга дадаць blob інтэрфейсу")
    # Асобны ідэнтыфікатар belloc, нават калі стары беларусізатар сабраны з таго ж TOC.
    identifier = hashlib.sha256(OVERLAY_PATH.encode("ascii") + b"\0" + toc.raw).digest()[:8]
    require(identifier not in toc.blobs.values(), "Супалі ідэнтыфікатары blob інтэрфейсу")
    name = OVERLAY_PATH.encode("ascii")
    table = bytearray(toc.data[:h[6]])
    table.extend(BLOB.pack(h[11], len(name), identifier))
    table.extend(toc.data[h[6]:h[10] + h[11]])
    table.extend(name)
    table.extend(bytes(-len(table) % 4))
    names_end = len(table)
    table.extend(toc.data[h[12]:h[12] + h[13] * 8])
    if h[14] > h[12] + h[13] * 8:
        table.extend(bytes(-len(table) % 8))
    metadata_shift = len(table) - h[14]
    table.extend(toc.data[h[14]:])
    new_header = h.copy()
    new_header[5] += 1
    for field in (6, 8, 10):
        new_header[field] += BLOB.size
    new_header[11] += len(name)
    new_header[12] = names_end
    for field in (14, 20):
        new_header[field] += metadata_shift

    expect = {}
    extra = output / BLOB_NAME
    with extra.open("wb") as fh:
        fh.write(BLOB_HEADER + identifier)
        for kind, path in resources.items():
            entry, file = toc.file(path)
            original, source_chunks = toc.read(pc, file)
            patched = transform(kind, original)
            expect[path] = patched
            chunk_size = source_chunks[0][2]
            count = max(1, len(patched) // chunk_size)
            chunk_start = len(table) - new_header[20]
            for index in range(count):
                stop = (index + 1) * chunk_size if index + 1 < count else len(patched)
                part = patched[index * chunk_size:stop]
                body = rmd.lz4_compress(part)
                flags = bytes((0x10, h[5], source_chunks[min(index, len(source_chunks) - 1)][0][2]))
                fh.write(bytes(-fh.tell() % 4096))
                table.extend(make_chunk(flags, fh.tell(), len(part), len(body)))
                fh.write(body)
            struct.pack_into("<II", table, entry + BLOB.size, chunk_start, count * CHUNK.size)
            struct.pack_into("<I", table, entry + BLOB.size + 20, len(patched))
            struct.pack_into("<QI", table, new_header[14] + file[6] + 36, len(patched), zlib.crc32(patched))
    new_header[21] = len(table) - new_header[20]
    packed = toc.pack(table, new_header, rmd.lz4_compress)
    check = Archive(packed)
    require(check.blobs == {**toc.blobs, OVERLAY_PATH: identifier}, "Змяніўся спіс арыгінальных blob")
    for path, original in expect.items():
        actual, _ = check.read(pc, check.file(path)[1], extra)
        require(actual == original, "Не прайшло кантрольнае чытанне заставак: " + path)
    (output / TOC_NAME).write_bytes(packed)
