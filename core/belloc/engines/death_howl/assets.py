# SPDX-License-Identifier: GPL-3.0-or-later
"""Серыялізаваныя файлы Unity 2022.3.62f2. Каардынаты для Steam 22568280."""

import json
from struct import pack, pack_into, unpack_from

META = {
    "resources.assets": (1616, 467),
    "level1": (2380, 1293),
    "level3": (10596, 14804),
    "sharedassets1.assets": (572, 379),
    "sharedassets3.assets": (9240, 27963),
}
# Палі інтэрфейсу па парадку ключоў CSV. Тытры сюды не ўваходзяць.
UI = [
    ("level1", 893),
    *(("level3", i) for i in (13264, 10079, 12387, 13590, 13919, 10319, 12656, 13598,
                              10463, 10729, 9771, 9798, 9846, 9927, 10356, 10403,
                              12341, 12202, 12955)),
    *(("level1", i) for i in (864, 898, 1029, 957)),
    *(("level3", i) for i in (10673, 11608, 13423)),
    *(("sharedassets3.assets", i) for i in (23121, 23334, 24512, 26646)),
    *(("level3", i) for i in (11581, 12517, 13980, 14275)),
]
LANGUAGE = [("level1", 921), ("level3", 12067)]
DICTIONARY = ("resources.assets", 82)
FONT = ("sharedassets1.assets", 131)
PANEL = ("level3", 7683)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def field(value):
    if isinstance(value, str):
        value = value.encode("utf-8")
    return pack("<I", len(value)) + value + bytes(-len(value) % 4)


def text(raw, pos=144):
    size = unpack_from("<I", raw, pos)[0]
    data = raw[pos + 4 : pos + 4 + size]
    require(raw[pos:] == field(data), "парушана мяжа тэкставага поля Unity")
    return data.decode("utf-8")


class Assets:
    def __init__(self, data, meta):
        self.data = data
        self.meta = meta
        start, count = meta
        size, self.base = unpack_from(">QQ", data, 24)
        require(start + count * 24 <= self.base <= size == len(data), "пашкоджаны загаловак Unity")
        self.index = {}
        for pos in range(start, start + count * 24, 24):
            pid, off, n = unpack_from("<qqI", data, pos)
            require(pid not in self.index and 0 <= off <= size - self.base - n, "пашкоджаны аб’ект Unity")
            self.index[pid] = self.base + off, n, pos

    def get(self, pid):
        start, n, _ = self.index[pid]
        return self.data[start : start + n]

    def rewrite(self, changes):
        require(changes.keys() <= self.index.keys(), "невядомы аб’ект Unity")
        out = bytearray(self.data[: self.base])
        end = self.base
        for pid, (start, size, pos) in sorted(self.index.items(), key=lambda item: item[1][0]):
            require(start >= end, "аб’екты Unity перакрываюцца")
            end = start + size
            raw = changes[pid] if pid in changes else self.get(pid)
            out.extend(bytes(-len(out) % 8))
            pack_into("<qI", out, pos + 8, len(out) - self.base, len(raw))
            out.extend(raw)
        pack_into(">Q", out, 24, len(out))
        return out

    def verify(self, data, changes):
        other = Assets(data, self.meta)
        require(self.index.keys() == other.index.keys(), "змяніўся спіс аб’ектаў Unity")
        for pid in self.index:
            expected = changes[pid] if pid in changes else self.get(pid)
            require(other.get(pid) == expected, f"не супала кантрольнае чытанне аб’екта {pid}")


def dictionary(raw):
    rows = json.loads(text(raw, 28))["rows"]
    header = rows[0]["translations"]
    require(len(rows) == 2558 and len(header) == 10 and header[0] == "en" and header[5] == "ru",
            "іншая версія слоўніка або парадак моў")
    require(all(len(r["translations"]) == 10 for r in rows), "няпоўны слоўнік")
    require(len({r["id"] for r in rows}) == len(rows), "паўторны ключ слоўніка")
    return rows


def changes(raw, rows, common, font):
    result = {k: {} for k in META}

    def put(key, value):
        name, pid = key
        result[name][pid] = value

    for i, key in enumerate(UI, 1):
        put(key, raw[key][:144] + field(common[i]))
    for key in LANGUAGE:
        text(raw[key])
        put(key, raw[key][:144] + field("Беларуская"))
    put(DICTIONARY, raw[DICTIONARY][:28] + field(json.dumps({"rows": rows}, ensure_ascii=False, indent=4)))
    obj = raw[FONT]
    n = unpack_from("<I", obj, 84)[0]
    tail = obj[88 + n :]
    require(n == 76636 and tail.count(field("Jersey 10")) == 1, "невядомы шрыфт дыялогаў")
    put(FONT, obj[:84] + field(font) + tail.replace(field("Jersey 10"), field("Vohlas BE")))
    # Унутры рамкі шырынёй 71 піксель. Памер шрыфту і цэнтр не мяняюцца.
    panel = raw[PANEL]
    put(PANEL, panel[:-16] + pack("<f", 68) + panel[-12:])
    return result
