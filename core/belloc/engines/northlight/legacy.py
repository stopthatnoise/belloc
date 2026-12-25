# SPDX-License-Identifier: GPL-3.0-or-later
"""Пары .bin/.rmdp для Control (v9) і першага Alan Wake (v2)."""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from .aw2_archive import require
from .generic import FormatError
from .rmd import PairMismatch


def name_at(names, offset, encoding):
    require(0 <= offset < len(names), "Назва рэсурсу па-за індэксам")
    end = names.find(b"\0", offset)
    require(end > offset, "Пашкоджана назва рэсурсу")
    name = names[offset:end].decode(encoding)
    require(name not in (".", "..") and not any(c in name for c in "/\\:"), "Няправільная назва рэсурсу")
    return name


@dataclass(frozen=True)
class Entry:
    position: int
    offset: int
    size: int
    crc: int


class Archive:
    def __init__(self, index, blob, version):
        self.raw = Path(index).read_bytes()
        self.blob = Path(blob)
        self.version = version
        raw = self.raw
        require(len(raw) >= 145 and raw[0] in (0, 1), "Невядомы загаловак індэкса .bin")
        self.endian = ">" if raw[0] else "<"
        actual, folders, files, names_size = struct.unpack_from(self.endian + "4I", raw, 1)
        require(actual == version and (version == 2 or (version == 9 and not raw[0])),
                "Непадтрыманы варыянт індэкса .bin")
        self.entries = self._v2(folders, files, names_size) if version == 2 else self._v9(folders, files)

    def _v9(self, folders, files):
        raw = self.raw
        names_size, = struct.unpack_from("<I", raw, 21)
        first, end = 153 + folders * 48, len(raw) - names_size
        require(0 < names_size <= len(raw) and first + files * 60 <= end,
                "Пашкоджаны памер індэкса Control")
        names = raw[end:]
        entries = {}
        for pos in range(first, first + files * 60, 60):
            name, offset, size, crc = struct.unpack_from("<3QI", raw, pos + 24)
            filename = name_at(names, name, "utf-8")
            if filename == "string_table.bin":
                require(filename not in entries, "У пакеце некалькі табліц тэксту")
                entries[filename] = Entry(pos, offset, size, crc)
        self.file_count = files
        return entries

    def _v2(self, folders, files, names_size):
        folder_record = struct.Struct(self.endian + "I6i")
        file_record = struct.Struct(self.endian + "IiiIiQQI")
        start = 145 + folders * folder_record.size
        end = start + files * file_record.size
        require(folders > 0 and end + names_size == len(self.raw), "Пашкоджаны памер індэкса Alan Wake")
        names = self.raw[end:]
        folder_rows = list(folder_record.iter_unpack(self.raw[145:start]))
        require(folder_rows[0][2] == -1 and folder_rows[0][4] == -1, "Няправільны корань індэкса")
        directories = {0: ""}

        def directory(number):
            path = []
            seen = set()
            while number not in directories:
                require(0 <= number < folders and number not in seen, "Пашкоджана іерархія індэкса")
                seen.add(number)
                path.append(number)
                number = folder_rows[number][2]
            result = directories[number]
            for number in reversed(path):
                result += "/" + name_at(names, folder_rows[number][4], "latin-1")
                directories[number] = result
            return result

        entries = {}
        for i, (_, _, parent, _, name, offset, size, crc) in enumerate(file_record.iter_unpack(self.raw[start:end])):
            path = directory(parent) + "/" + name_at(names, name, "latin-1")
            require(path not in entries, "Паўторны шлях рэсурсу: " + path)
            entries[path] = Entry(start + i * file_record.size, offset, size, crc)
        return entries

    def read(self, filename, *, verify_crc=True):
        if filename not in self.entries:
            raise FormatError("У пакеце няма файла " + filename)
        record = self.entries[filename]
        with self.blob.open("rb") as f:
            if record.offset + record.size > f.seek(0, 2):
                raise PairMismatch("Рэсурс па-за межамі .rmdp")
            f.seek(record.offset)
            data = f.read(record.size)
        crc = zlib.crc32(data)
        crc_matches = crc == record.crc or (self.version == 2 and self.endian == ">"
                                             and int.from_bytes(crc.to_bytes(4, "little"), "big") == record.crc)
        if len(data) != record.size or (verify_crc and not crc_matches):
            raise PairMismatch("Кантрольная сума .rmdp не супала з .bin")
        return data

    def write(self, replacements, index, blob):
        if self.version == 9:
            name = "string_table.bin"
            self.read(name)
            entry = self.entries[name]
            require(self.file_count == 1 and entry.offset == 0 and replacements.keys() == {name},
                    "Рускі пакет Control змяніў структуру")
            require(self.blob.stat().st_size == (entry.size + 15) // 16 * 16,
                    "Рускі пакет Control змяніў памер")
            data = replacements[name]
            raw = bytearray(self.raw)
            struct.pack_into("<QI", raw, entry.position + 40, len(data), zlib.crc32(data))
            Path(index).write_bytes(raw)
            Path(blob).write_bytes(data + bytes(-len(data) % 16))
        else:
            values = {name: self.read(name) for name in self.entries if name not in replacements}
            values.update(replacements)
            write_v2(self.raw, values, Path(index), Path(blob))


@dataclass
class Folder:
    folders: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)


def write_v2(header, values, index, blob):
    # Код фармату адаптаваны з асобнага зборшчыка Дзеда Агея.
    root = Folder()
    for path, data in values.items():
        parts = path.removeprefix("/").split("/")
        node = root
        for part in parts[:-1]:
            node = node.folders.setdefault(part, Folder())
        node.files[parts[-1]] = data
    order = ">" if header[0] else "<"
    names = bytearray()
    folders, files = [], []

    def add_name(name):
        if name is None:
            return 0, -1
        encoded = name.encode("latin-1")
        offset = len(names)
        names.extend(encoded + b"\0")
        return zlib.crc32(encoded), offset

    with blob.open("wb") as output:
        def visit(node, name, parent):
            folder = len(folders)
            crc, name_offset = add_name(name)
            rec = [crc, -1, parent, 0, name_offset, -1, -1]
            folders.append(rec)
            for filename in sorted(node.files, key=str.lower):
                i = len(files)
                if rec[6] < 0:
                    rec[6] = i
                else:
                    files[-1][1] = i
                crc, offset = add_name(filename)
                data = node.files[filename]
                output.write(bytes(-output.tell() % 8))
                files.append([crc, -1, folder, 0, offset, output.tell(), len(data), zlib.crc32(data)])
                output.write(data)
            previous = -1
            for child in sorted(node.folders, key=str.lower):
                i = visit(node.folders[child], child, folder)
                if previous < 0:
                    rec[5] = i
                else:
                    folders[previous][1] = i
                previous = i
            return folder

        visit(root, None, -1)
        output.write(bytes(-output.tell() % 8))
    with index.open("wb") as output:
        output.write(header[:1] + struct.pack(order + "4I", 2, len(folders), len(files), len(names)) + header[17:145])
        for record in folders:
            output.write(struct.pack(order + "I6i", *record))
        for record in files:
            output.write(struct.pack(order + "IiiIiQQI", *record))
        output.write(names)
