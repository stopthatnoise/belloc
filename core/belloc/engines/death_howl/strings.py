# SPDX-License-Identifier: GPL-3.0-or-later
"""Слоўнік, складзеныя апісанні і кароткія подпісы для PixelHowl."""

import re
from collections import Counter

from ...tables import src_hash
from .assets import require

# Нумары ў rows (0 — загаловак). Парадак фіксуе адбітак resources.assets.
CARDS = [i for i in range(11, 336) if i != 90]
PANEL = [i for i in range(336, 453) if i not in (372, 374, 376, 380, 415, 431)]
PANEL += [57, 65, 92, 233, 254, 255, 256, 257, 258, 259, 260]
SHORT = (356, 386, 11, 23, 60, 98, 136, 196, 199, 225, 230, 233, 301)
# Значкі, шматкроп’е і падстаноўкі без слоў застаюцца ў гульца.
KEEP = {765, 833, 1268, 2098}
# Лішнія прабелы пасля асобных назваў і апісанняў не ўваходзяць у пераклад.
# У арыгінальным ключы пошуку яны захоўваюцца разам з усімі пераносамі.
PADDING = {
    1771, 2080, 2097, 434, 435, 295, 2287, 2295, 2299, 2317, 2343, 456, 459, 465,
    468, 471, 487, 513, 521, 523, 524, 531, 542, 560, 562, 563, 565, 605, 624, 626,
    627, 628, 632, 651, 652, 666,
}
# У трох апісаннях гульня падстаўляе значэнне паміж фрагментамі.
PAIRS = (43, 67, 71)
MARK = re.compile(r"\[[^\[\]\n]+\]|\{[A-Z0-9_]+\}|</?[a-zA-Z][^>]*>|[¢¤¦®©{}]")
TERM = re.compile(r"(?<=\})\{([^{}]+)\}")
VISIBLE = re.compile(r"(?<=\})<term>([^{}<>]+)</term>")
WIDTHS = {ch: w for w, chars in {
    1: "'", 2: " !,.:i", 3: "();[]" + chr(96), 4: '"*+0123456789<>I^|×і', 5: "-Lefhjklxzь",
    6: "#/=?ABCDEFGHJKMNOPQRSTUVWXYZ_abcdgmnopqrstuvwy{}Ьабвгдежзийклмнопрстухцчшъэяёў",
    7: "\\«»щы—", 8: "$%&@~ЁІЎАБВГДЕЖЗИЙКЛМНОПРСТУФХЦЧШЪЫЭЯфю", 9: "Щ", 10: "Ю",
}.items() for ch in chars}


def display(value):
    """У пары {ключ}{назва} другая частка бачная гульцу. Лінтэр правярае яе як тэкст."""
    return TERM.sub(r"<term>\1</term>", value)


def game(value):
    return game_text(VISIBLE.sub(r"{\1}", value))


def units(main, extra):
    result = {"dictionary": {}, "short": {}, "interface": {}, "effects": {}}
    for i, text in main.items():
        if i in KEEP:
            continue
        if i in PADDING:
            text = re.sub(r"[ \t]+(?=\n?\Z)", "", text)
        result["dictionary"][str(i)] = display(text)
        if i in SHORT:
            result["short"][str(i)] = text
    for i, text in extra.items():
        if i - 1 in PAIRS:
            continue
        if i in PAIRS:
            text += "{0}" + extra[i + 1]
        result["interface" if i <= 35 else "effects"][str(i)] = display(text)
    return result


def validate(source, p):
    data, hashes = p["strings"], p["src_hash"]
    require(isinstance(data, dict) and isinstance(hashes, dict)
            and data.keys() == hashes.keys() == source.keys(), "не супадаюць табліцы")
    result = {}
    for table, rows in source.items():
        dst, index = data[table], hashes[table]
        require(isinstance(dst, dict) and isinstance(index, dict)
                and dst.keys() == rows.keys() == index.keys(), f"{table} — не супадаюць ключы")
        result[table] = {}
        for key, original in rows.items():
            label = f"{table}/{key}"
            value = dst[key]
            require(src_hash(original) == index[key], f"{label} — зменены арыгінал")
            require(isinstance(value, str) and value.strip() and len(value) <= 8192
                    and not any(c in value for c in "\r\0"), f"{label} — недапушчальны тэкст")
            require(original.count("{0}") == value.count("{0}"),
                    f"{label} — зменена колькасць падстановак {{0}}")
            for before, after in zip(original.split("{0}"), value.split("{0}"), strict=True):
                require(Counter(MARK.findall(before)) == Counter(MARK.findall(after)),
                        f"{label} — змяніліся значкі, тэгі ці падстаноўкі")
                require(display(game(after)) == game_text(after), f"{label} — памылка ў пазнацы тэрміна")
                require(re.findall(r"\{[A-Z0-9_]+\}<term>", before) ==
                        re.findall(r"\{[A-Z0-9_]+\}<term>", after), f"{label} — іншы ключ тэрміна")
            result[table][int(key)] = game(value)
    return result


def game_text(value):
    return value.replace("…", "...").replace("’", "'").replace("ʼ", "'")


def width(s):
    require(all(c in WIDTHS for c in s), "невядомы знак у назве PixelHowl")
    return sum(WIDTHS[c] for c in s)


def two_lines(s, limit):
    if "\n" in s:
        lines = s.split("\n")
        return s if len(lines) == 2 and all(x and width(x) <= limit for x in lines) else None
    if width(s) <= limit:
        return s
    options = []
    for j, ch in enumerate(s):
        if ch not in " -":
            continue
        left, right = s[:j + (ch == "-")], s[j + 1:]
        if left and right and max(width(left), width(right)) <= limit:
            options.append((abs(width(left) - width(right)), left + "\n" + right))
    return min(options)[1] if options else None


def labels(main, short):
    result = {"panel": {}, "card": {}}
    for kind, numbers, limit in (("panel", PANEL, 68), ("card", CARDS, 73)):
        for i in numbers:
            current = main[i]
            value = current.strip()
            if kind == "panel":
                if value.isupper() or value.startswith("СТАРЭЙШ"):
                    value = value.capitalize()
                else:
                    value = value[:1].upper() + value[1:]
            layout = two_lines(short.get(i, value), limit)
            if not layout and i not in short and kind == "panel":
                layout = two_lines(re.sub(r"^Старэйш(?:ы|ая) ", "Ст. ", value), limit)
            require(layout, f"{kind}/{i} — назва не змяшчаецца ў два радкі па {limit} пікселяў")
            if kind == "card" and i not in short:
                layout = current  # Звычайны перанос назваў карт робіць сама гульня.
            require(result[kind].setdefault(current, layout) == layout, f"{kind}/{i} — розныя подпісы")
    return result


def translate(rows, main, extra, p):
    checked = validate(units(main, extra), p)
    values = checked["dictionary"]
    labels_by_kind = labels(values, checked["short"])
    header = rows[0]["translations"]
    header[0] = "source"
    header.append("en")
    for i, row in enumerate(rows[1:], 1):
        row["translations"].append(values[i] if i not in KEEP else main[i])
    effects = checked["effects"]
    for i in PAIRS:
        effects[i], effects[i + 1] = effects[i].split("{0}")
    seen = {}
    existing = set(main.values())
    for i, value in sorted(effects.items()):
        text = extra[i]
        require(text not in existing, f"effects/{i} — канфлікт са слоўнікам")
        if text in seen:
            require(seen[text] == value, f"effects/{i} — розныя пераклады аднаго фрагмента")
        else:
            seen[text] = value
            rows.append({"id": f"BE_literal_{i}", "translations": [text] + [""] * 9 + [value]})
    return checked["interface"], labels_by_kind
