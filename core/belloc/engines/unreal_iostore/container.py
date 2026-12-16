# SPDX-License-Identifier: GPL-3.0-or-later
"""Чытанне блокаў з нешыфраванага аднатомнага IoStore v8.

Раскладка запісаў звераная з retoc v0.1.5 (MIT). Oodle распакоўвае pyooz,
які belloc ужо выкарыстоўвае для Unreal .pak.
"""

import struct

from ..unreal_locres.pak import _oodle

MAGIC = b"-==--==--==--==-"
MAX_TOC = 64 << 20
MAX_CHUNK = 4 << 20


class Container:
    def __init__(self, toc, blob):
        with toc.open("rb") as stream:
            data = stream.read(MAX_TOC + 1)
        if not 144 <= len(data) <= MAX_TOC or data[:16] != MAGIC or data[16] != 8:
            raise ValueError("Непадтрыманы TOC Unreal IoStore")
        (header, entries, blocks, entry_size, method_count, method_size,
         self.block_size, _, partitions) = struct.unpack_from("<9I", data, 20)
        self.container_id, = struct.unpack_from("<Q", data, 56)
        flags = data[80]
        seeds, _, overflow = struct.unpack_from("<IQI", data, 84)
        if (header != 144 or entry_size != 12 or partitions != 1 or flags & ~0x09
                or not 0 < self.block_size <= 1 << 20 or method_count > 16
                or not 0 < method_size <= 64):
            raise ValueError("Непадтрыманыя параметры сціску або разбіўка IoStore")
        offsets = header + 12 * entries
        block_at = offsets + 10 * entries + 4 * (seeds + overflow)
        methods_at = block_at + entry_size * blocks
        if methods_at + method_count * method_size > len(data):
            raise ValueError("Абрэзаныя табліцы TOC Unreal")
        self.offsets = {
            data[header + i * 12:header + (i + 1) * 12].hex():
            (int.from_bytes(data[pos:pos + 5], "big"), int.from_bytes(data[pos + 5:pos + 10], "big"))
            for i, pos in enumerate(range(offsets, offsets + entries * 10, 10))
        }
        if len(self.offsets) != entries:
            raise ValueError("Паўторны ID блока Unreal")
        self.blocks = memoryview(data)[block_at:methods_at]
        self.methods = [b""] + [data[pos:pos + method_size].split(b"\0", 1)[0]
                                for pos in range(methods_at, methods_at + method_count * method_size, method_size)]
        self.blob = blob
        self.blob_size = blob.stat().st_size

    def _block(self, stream, index):
        at = index * 12
        offset = int.from_bytes(self.blocks[at:at + 5], "little")
        stored = int.from_bytes(self.blocks[at + 5:at + 8], "little")
        size = int.from_bytes(self.blocks[at + 8:at + 11], "little")
        method = self.blocks[at + 11]
        if (not 0 < stored <= self.block_size or not 0 < size <= self.block_size
                or offset + stored > self.blob_size or method >= len(self.methods)):
            raise ValueError("Блок IoStore па-за межамі файла")
        stream.seek(offset)
        data = stream.read(stored)
        if len(data) != stored:
            raise ValueError("Абрэзаныя даныя IoStore")
        if method:
            if self.methods[method] != b"Oodle":
                raise ValueError("Непадтрыманы спосаб сціску IoStore")
            data = _oodle(data, size)
        if len(data) != size:
            raise ValueError("Не супаў памер блока IoStore")
        return data

    def read(self, chunk):
        if chunk not in self.offsets:
            raise ValueError("У гэтай зборцы гульні няма блока " + chunk)
        offset, size = self.offsets[chunk]
        first, start = divmod(offset, self.block_size)
        last = (offset + size - 1) // self.block_size
        if not 0 < size <= MAX_CHUNK or last >= len(self.blocks) // 12:
            raise ValueError("Некарэктны памер блока")
        with self.blob.open("rb") as stream:
            pieces = [self._block(stream, i) for i in range(first, last + 1)]
        if any(len(block) != self.block_size for block in pieces[:-1]):
            raise ValueError("Абрэзаны блок у сярэдзіне файла")
        data = b"".join(pieces)[start:start + size]
        if len(data) != size:
            raise ValueError("Абрэзаныя даныя табліцы")
        return data
