"""Збірае batches.json для CK3 з тэксту гульні (local/crusader-kings-3/source/en.json).

Аднаразовы скрыпт, не падтрымліваецца: пасля абнаўлення гульні можна перазапусціць
(extract → wave8.py → sync → гэты скрыпт), але слайсы вялікіх табліц тады зрушацца — пачкі, што
ўжо ў рабоце, правяраць па `batch status`.

    $env:PYTHONPATH = "core"
    python -X utf8 games/crusader-kings-3/research/make_batches.py

Хвалі:
  1 — інтэрфейс і тэрміны (gui, паняцці, рысы, мадыфікатары, законы, тытулы-рангі…):
      з іх збіраецца гласарый;
  2 — астатнія сістэмныя табліцы базавай гульні (апісанні, кантракты, навучанне…);
  3 — падзеі базавай гульні;
  4 — DLC: сістэмныя табліцы;
  5 — DLC: падзеі;
  8 — склонавыя формы, падстаноўкі і прыметнікі асобных рускіх табліц;
  9 — імёны персанажаў і дынастый, назвы зямель.
"""
from __future__ import annotations

import json
import os
import re
import sys

from belloc import config
from wave8 import wave8_batches

GAME = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(config.load(GAME).source, "en.json")

LIMIT = 12000          # слоў на пачку (прыкладна)
REF = re.compile(r"\$[^$]*\$|\[[^\]]*\]|#\w+|#!|@\w+!|\\n")

# хваля 9 — імёны і назвы зямель
NAMES_TABLES = r"^(?:names|dynasties)/|^titles_cultural_names$"
LAND_TABLES = (r"^(?:titles|dlc/gdp/gdp_(?:starting_)?merchant_titles"
               r"|dlc/tgp/dlc_tgp_(?:other|japan|korea)_titles)$")
# у табліцах зямель — усё, апроч шаблонаў TITLE_* і падказак: ключы бываюць b_Warka, c_SuMa_buru-sula,
# WEST_FRANCIA, NAME_ANGKOR, title_kaifeng (старая ўмова ^[bcdkeh]_[a-z0-9_]+$ іх прапускала)
LAND_TEMPLATE = r"^TITLE_|_tooltip$"

# хваля 1: тэрміны, з якіх збіраецца гласарый (акрамя gui/ і кароткіх табліц)
W1_TABLES = re.compile(
    r"^(?:gui/|modifiers/|triggers/|opinions/|lifestyles/|culture/culture_titles$|"
    r"game_concepts|traits|core|laws|succession_laws|elective_succession|government|"
    r"court_positions(?:_2)?|council(?:_tasks)?|factions|wars|regiment|combat|schemes|"
    r"interactions$|decisions$|effects$|messages|message_filters|settings|game_rules|"
    r"relations$|focuses|nicknames|holdings|religion/(?:religion_)?(?:tenets|doctrines|rites)|"
    r"buildings$|regular_buildings|resource_buildings|achievements|my_realm_window|"
    r"royal_court_window|map_items|vassal_stances|house_relations)")


def words(s: str) -> int:
    return len(REF.sub(" ", s).split())


def is_event(t: str) -> bool:
    return t.startswith("event_localization/") or "event" in t.rsplit("/", 1)[-1]


def wave(t: str, rows: dict) -> int:
    if t.startswith("dlc/"):
        return 5 if is_event(t) else 4
    if is_event(t):
        return 3
    if W1_TABLES.search(t):
        return 1
    ws = [words(v) for v in rows.values()]
    if ws and sum(ws) / len(ws) <= 5 and sum(ws) < 3000:
        return 1
    return 2


def group(t: str) -> str:
    """Тэматычная група для назвы пачкі: dlc/ep3, event_localization/activities, gui…"""
    p = t.split("/")
    if p[0] == "dlc":
        return "/".join(p[:2])
    if p[0] == "event_localization" and len(p) > 2:
        return "/".join(p[:2])
    return p[0] if len(p) > 1 else "root"


def wave9_batches():
    """Падзел табліц імёнаў і тытулаў у версіі 1.21.2."""
    result = {}

    def add(name, title, rows):
        result["w9-" + name] = {"wave": 9, "title": title, "rows": rows}

    def parts(name, title, table, starts):
        for i, (start, end) in enumerate(zip(starts, starts[1:] + [None]), 1):
            rule = {"table": table, "slice": [start, end]}
            if table == "titles":
                rule["exclude"] = LAND_TEMPLATE
            add(f"{name}-{i:02d}", f"{title}, частка {i}", [rule])

    add("china", "Кітайскія імёны, прозвішчы і галіны родаў", [
        {"table": "names/chinese_character_names"},
        {"table": "dynasties/chinese_dynasty_names"},
        {"table": "dynasties/chinese_house_name"},
    ])
    # Гэтыя ключы з titles трапляюць у пачку раней за зрэзы ўсёй табліцы.
    add("families", "Сямейныя і купецкія тытулы, кампаніі", [
        {"table": "dlc/gdp/gdp_merchant_titles"},
        {"table": "dlc/gdp/gdp_starting_merchant_titles"},
        {"table": "dlc/tgp/dlc_tgp_japan_titles"},
        {"table": "dlc/tgp/dlc_tgp_korea_titles"},
        {"table": "dlc/tgp/dlc_tgp_other_titles"},
        {"table": "titles", "match": "^c_(?:nf_|merchant_|republic_suffix$)"},
    ])
    add("realms", "Назвы дынастый і іх дзяржаў", [{"table": "names/culture_dynasty_title_names"}])
    parts("cultural", "Культурныя назвы зямель", "titles_cultural_names", [0, 1625])
    # Для большасці першых баронстваў назвы ўжо падабраны разам з прыметнікамі хвалі 8.
    parts("lands", "Назвы зямель і прыметнікі", "titles", [
        0, 12602, 13938, 15291, 16662, 17977, 19277, 20579, 21884, 23190, 24492, 26110, 27793, 29787,
    ])
    parts("dynasties", "Дынастыі і роды", "dynasties/dynasty_names", list(range(0, 12500, 1300)))
    parts("names", "Імёны персанажаў", "names/character_names", list(range(0, 46000, 1560)))
    return result


def main():
    with open(SRC, encoding="utf-8") as f:
        src = json.load(f)
    land_tmpl = re.compile(LAND_TEMPLATE)
    names_re, land_re = re.compile(NAMES_TABLES), re.compile(LAND_TABLES)

    # табліцы → (хваля, група) і словы па радках (без хвалі 9)
    plan: dict[tuple[int, str], list[tuple[str, list[int]]]] = {}
    for t in sorted(src):
        rows = src[t]
        if names_re.search(t):
            continue
        ws = [0 if (land_re.search(t) and not land_tmpl.search(k)) else words(v) for k, v in rows.items()]
        plan.setdefault((wave(t, rows), group(t)), []).append((t, ws))

    out = {
        "_about": "Пачкі CK3 (core/belloc/batch.py). Збіраюцца скрыптам research/make_batches.py — "
                  "правіць лепш яго. Радок бярэ першая пачка ў парадку файла, таму першай стаіць "
                  "хваля 9 (імёны, дынастыі і назвы зямель). "
                  "Хвалі: 1 — інтэрфейс і тэрміны, 2 — астатняе базавае, 3 — падзеі, 4 — DLC, "
                  "5 — падзеі DLC, 8 — склонавыя формы і прыметнікі асобных рускіх табліц. Паўторы (_repeats) — толькі ў табліцах падзей: кароткія радкі "
                  "інтэрфейсу (займеннікі her → яе/ёй) з аднолькавым англійскім тэкстам патрабуюць розных перакладаў.",
        "_repeats": [{"tables": r"^event_localization/|^(?!names/|dynasties/)(?:.*/)?[^/]*event[^/]*$", "by": ["en"]}],
        **wave9_batches(),
    }
    for (wv, grp) in sorted(plan):
        tabs = plan[(wv, grp)]
        cur, cur_w, n = [], 0, 0

        def flush():
            nonlocal cur, cur_w, n
            if cur:
                n += 1
                slug = re.sub(r"[^a-z0-9]+", "-", grp.lower().replace("@", "at-")).strip("-")
                name = f"w{wv}-{slug}-{n:02d}"
                tlist = sorted({r.get("table") for r in cur})
                title = ", ".join(tlist[:4]) + (f" і яшчэ {len(tlist) - 4}" if len(tlist) > 4 else "")
                out[name] = {"wave": wv, "title": f"{title} (~{cur_w} сл.)", "rows": cur}
            cur, cur_w = [], 0

        for t, ws in tabs:
            total = sum(ws)
            if total <= LIMIT:
                if cur_w + total > LIMIT:
                    flush()
                cur.append({"table": t})
                cur_w += total
                continue
            # вялікая табліца — кавалкамі па LIMIT слоў
            flush()
            lo, acc = 0, 0
            for i, w in enumerate(ws):
                acc += w
                if acc >= LIMIT:
                    cur.append({"table": t, "slice": [lo, i + 1]})
                    cur_w = acc
                    flush()
                    lo, acc = i + 1, 0
            if lo < len(ws):
                cur.append({"table": t, "slice": [lo, None]})
                cur_w = acc
        flush()

    out.update(wave8_batches())
    path = os.path.join(GAME, "batches.json")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    counts = {}
    for k, v in out.items():
        if not k.startswith("_"):
            counts[v["wave"]] = counts.get(v["wave"], 0) + 1
    print(f"{path}: пачак па хвалях {dict(sorted(counts.items()))}", file=sys.stderr)


if __name__ == "__main__":
    main()
