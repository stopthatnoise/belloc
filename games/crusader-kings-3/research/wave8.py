"""Далучае да лакальнага ru.json дзве табліцы, якіх няма ў англійскай лакалізацыі.

Запускаць пасля belloc extract і да belloc sync. Прабег з --check нічога не
піша, правярае адсутнасць канфліктаў, склад і парадак ключоў ды змест крыніцы.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from belloc import config, tables
from belloc.engines.paradox.extract import LINE, files, game_version, parse

FORMS = "custom_localization/ru_custom_loc"
LANDS = "custom_localization/ru_custom_loc_title_adjectives"
SIZES = {FORMS: 4217, LANDS: 13238}


def wave8_batches():
    """Межы для 1.21.2 — у парадку ключоў лакалізацыі, пачынаючы з нуля."""
    result = {}

    def add(name, title, table, *ranges):
        result["w8-" + name] = {
            "wave": 8, "title": title,
            "rows": [{"table": table, "slice": list(span)} for span in ranges],
        }

    add("forms-01", "Мясціны, прадметы, кветкі і імёны святых", FORMS,
        (123, 594), (1061, 1181), (3934, 3943))
    add("forms-02", "Жывёлы, колеры і ўзгадненне канчаткаў", FORMS,
        (594, 1061), (3847, 3934), (3943, 3949))
    add("forms-03", "Міфічныя істоты, сваяцтва і лагер", FORMS,
        (2635, 3105), (3949, 4217))
    add("goods", "Тавары, катэгорыі і адзінкі вымярэння", FORMS,
        (3169, 3749))
    add("epidemics", "Эпідэміі, тытулы, мясцовасць", FORMS,
        (35, 52), (1181, 1187))
    add("court", "Пасады пры двары", FORMS,
        (98, 118), (2626, 2633))
    add("systems", "Паняцці, узрост, лад жыцця, васалы і задумы", FORMS,
        (0, 35), (52, 98), (118, 123), (2633, 2635), (3105, 3169), (3834, 3847))
    add("markets", "Падстаноўкі тавараў для рынку і будаўніцтва", FORMS,
        (3749, 3834))
    add("east-01", "Усходнія землі і тытулы", FORMS,
        (1187, 1900))
    add("east-02", "Усходнія землі і роды", FORMS,
        (1900, 2626))
    for i in range(14):
        end = (i + 1) * 820 if i < 13 else 11492
        add(f"lands-{i + 1:02d}", f"Прыметнікі ад назваў зямель, частка {i + 1}",
            LANDS, (i * 820, end))
    add("houses", "Тытулы купецкіх родаў і асобныя землі", LANDS,
        (11492, 13238))
    return result


def read_extra(loc, en):
    existing = {k for rows in en.values() for k in rows}
    extra = {}
    other = set()
    for table, path in files(loc.game_dir, loc.section("paradox"), "ru"):
        if table not in SIZES:
            other.update(parse(path))
            continue
        if table in extra or table in en:
            raise ValueError(f"Дубль табліцы {table}")
        raw = Path(path).read_text(encoding="utf-8-sig")
        counts = Counter(m[1] for line in raw.splitlines() if (m := LINE.match(line)))
        rows = parse(path)
        conflicts = {k for k, n in counts.items() if n > 1} | existing.intersection(rows)
        if conflicts:
            raise ValueError(f"{table} — паўтараюцца ключы {sorted(conflicts)[:8]}")
        if len(rows) != SIZES[table] or any(not v.strip() for v in rows.values()):
            raise ValueError(f"{table} — праверце склад пачак для новай версіі")
        extra[table] = rows
        existing.update(rows)
    if extra.keys() != SIZES.keys():
        raise ValueError("Няпоўны набор табліц хвалі 8")
    duplicates = other.intersection(k for rows in extra.values() for k in rows)
    if duplicates:
        raise ValueError(f"Дубль у іншай рускай табліцы {sorted(duplicates)[:8]}")
    return extra


def store(path, data, indent):
    tmp = path.with_suffix(".w8.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent) + "\n",
                   encoding="utf-8", newline="\n")
    tmp.replace(path)


def supplement(loc, check=False):
    if loc.fallback_lang != "ru":
        raise ValueError("Другая крыніца ў game.json мусіць быць ru")
    root = Path(loc.source)
    meta = json.loads((root / "meta.json").read_text(encoding="utf-8"))
    if meta["game_version"] != game_version(loc.game_dir):
        raise ValueError("Версія гульні змянілася, спачатку зрабіце extract")
    en = tables._source(loc, "en")
    ru = tables._source(loc, "ru")
    if not en or en.keys() - ru.keys() or ru.keys() - en.keys() - SIZES.keys():
        raise ValueError("Праверце набор табліц у source/")
    extra = read_extra(loc, en)
    for t, m in extra.items():
        old = tables.read_csv(tables.table_path(loc, t))
        if old and list(m) != [r["key"] for r in old]:
            raise ValueError(f"{t} — парадак ключоў змяніўся, праверце межы пачак")
        if check:
            if not old:
                raise ValueError(f"{t} — няма табліцы перакладу")
            if list(m.items()) != list(ru.get(t, {}).items()):
                raise ValueError(f"{t} — трэба абнавіць лакальную крыніцу")
            if any(r["src_hash"] != tables.src_hash(m[r["key"]]) for r in old):
                raise ValueError(f"{t} — трэба праверыць сінхранізацыю")
    if check and (meta.get("fallback_tables") != SIZES or
                  meta["strings"]["ru"] != sum(len(rows) for rows in ru.values())):
        raise ValueError("Трэба абнавіць метаданыя хвалі 8")
    ru.update(extra)
    meta["strings"]["ru"] = sum(len(rows) for rows in ru.values())
    meta["fallback_tables"] = SIZES
    if not check:
        store(root / "ru.json", ru, 0)
        store(root / "meta.json", meta, 1)
    print("Хваля 8 — праверана ключоў", sum(SIZES.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    supplement(config.load("crusader-kings-3"), parser.parse_args().check)
