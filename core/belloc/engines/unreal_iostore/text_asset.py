# SPDX-License-Identifier: GPL-3.0-or-later
"""Тэкставыя асеты LocalizeSystem у Drunken Goddess Reflux."""

from dataclasses import dataclass
import re
import struct

LANGUAGES = ("ja", "en", "zh-hans", "zh-hant", "ko", "fr", "de", "pl", "ru",
             "pt-br", "es", "es-419", "it", "tr", "th")
EN, RU = LANGUAGES.index("en"), LANGUAGES.index("ru")
LANGUAGE_LABEL = "SYS_05BTN_LNG_000"
FOOTER = bytes.fromhex("00000000c1832a9e")
MAX_SIZE = 4 << 20


@dataclass(frozen=True)
class Row:
    key: str
    texts: tuple[str, ...]
    spans: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class TextAsset:
    data: bytes
    export_map: int
    rows: tuple[Row, ...]

    def replace(self, replacements):
        out = bytearray()
        cursor = 0
        expected = {}
        for row in self.rows:
            values = list(row.texts)
            if row.key in replacements:
                indexes = range(len(LANGUAGES)) if row.key == LANGUAGE_LABEL else (EN,)
                text = replacements[row.key]
                if "\0" in text:
                    raise ValueError("Нулявы знак у перакладзе " + row.key)
                encoded = (text + "\0").encode("utf-16-le")
                for i in indexes:
                    start, end = row.spans[i]
                    out.extend(self.data[cursor:start])
                    out.extend(struct.pack("<i", -(len(encoded) // 2)))
                    out.extend(encoded)
                    cursor = end
                    values[i] = text
            expected[row.key] = tuple(values)
        out.extend(self.data[cursor:])
        size, = struct.unpack_from("<Q", self.data, self.export_map + 8)
        struct.pack_into("<Q", out, self.export_map + 8, size + len(out) - len(self.data))
        result = bytes(out)
        if {row.key: row.texts for row in read_asset(result).rows} != expected:
            raise ValueError("Кантрольнае чытанне тэкставай табліцы не супала")
        return result


def read_asset(data):
    if not 56 <= len(data) <= MAX_SIZE:
        raise ValueError("Нечаканы памер тэкставай табліцы")
    version, header_size = struct.unpack_from("<II", data)
    export_map, bundle = struct.unpack_from("<II", data, 32)
    if not (version == 0 and 40 <= export_map < bundle < header_size < len(data)
            and bundle - export_map == 72):
        raise ValueError("Непадтрыманы загаловак Zen")
    offset, size = struct.unpack_from("<QQ", data, export_map)
    if offset or header_size + size + 4 != len(data) or data[header_size:header_size + 2] != b"\x01\x05":
        raise ValueError("Непадтрыманы запіс LocalizeTextData")
    cursor = header_size + 2

    def number():
        nonlocal cursor
        value, = struct.unpack_from("<i", data, cursor)
        cursor += 4
        return value

    def string():
        nonlocal cursor
        length = number()
        if length == 0:
            return ""
        width = 2 if length < 0 else 1
        end = cursor + width * abs(length)
        if end > len(data) or data[end - width:end] != bytes(width):
            raise ValueError("Пашкоджаны радок Unreal FString")
        text = data[cursor:end - width].decode("utf-16-le" if width == 2 else "ascii")
        cursor = end
        return text

    if number() != len(LANGUAGES) or tuple(string().lower() for _ in LANGUAGES) != LANGUAGES:
        raise ValueError("Змяніўся спіс моў у табліцы")
    count = number()
    if not 0 <= count < 10000:
        raise ValueError("Нечаканая колькасць радкоў у табліцы")
    rows, keys = [], set()
    for _ in range(count):
        if data[cursor:cursor + 2] != b"\0\x05":
            raise ValueError("Нечаканы тып радка ў табліцы")
        cursor += 2
        key = string()
        if key in keys or not re.fullmatch(r"[A-Za-z0-9_-]+", key) or number() != len(LANGUAGES):
            raise ValueError("Нечаканы ключ або колькасць моў у радку")
        keys.add(key)
        spans, texts = [], []
        for _ in LANGUAGES:
            start = cursor
            texts.append(string())
            spans.append((start, cursor))
        rows.append(Row(key, tuple(texts), tuple(spans)))
    if data[cursor:] != FOOTER:
        raise ValueError("Нечаканы канец тэкставай табліцы")
    return TextAsset(data, export_map, tuple(rows))
