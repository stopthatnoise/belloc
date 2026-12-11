"""Гласарый уласных назваў — агульны фармат для ўсіх лакалізацый.

glossary.json:
  {
    "_about": "…",                       # секцыі на «_» — каментары
    "<секцыя>": {                        # characters, places, items, terms, …
      "<арыгінал>": {
        "bel": "…",                      # наш варыянт; пуста = не вырашана
        "gender": "м|ж|н|мн",            # неабавязкова
        "note": "…",                     # неабавязкова
        "alt": ["…"],                    # іншыя законныя перадачы (для лінтэра)
        "forms": ["…"],                  # склонавыя формы, якіх не ловіць аснова: Пётр → Пятра
        "aliases": ["…"],                # іншыя напісанні ў арыгінале (Motele, Motol)
        "status": "draft|verified",      # ці праверана рашэнне
        "sources": ["https://…"],        # адкуль рашэнне (карта, слоўнік, Вікіпедыя) або
                                         # пункт Правілаў: "pravapis:§12.7" (pravapis.py)
        "ru": "…", "de": "…", "key": "…"  # падказкі: як у RU/DE, дзе ў гульні
      }
    }
  }

Усе палі, акрамя bel, неабавязковыя.

Крыжаваныя спасылкі: "bel": "гл. <ключ>" — ключ мусіць існаваць.

Два слаі, як у перакладу (гл. AGENTS.md):
  games/<гульня>/glossary.json        публічны — назвы па некалькі слоў, без апісанняў і цытат
  local/<гульня>/glossary.local.json  лакальны, неабавязковы — той жа фармат: рашэнні, дзе
                                      ключ або заўвага — цытата тэксту гульні (дэвізы, рэплікі,
                                      фразы). Лінтэр, `glossary` і даведнікі бачаць абодва;
                                      аднолькавы ключ у той жа секцыі — бярэцца лакальны.

    python -m belloc glossary <гульня>            # праверка + local/<гульня>/build/glossary.md
    python -m belloc glossary <гульня> --check    # код 1, калі md састарэў

Рэальныя месцы правяраюцца па крыніцах (`belloc wiki`, карты, даведнікі):
праверанае — "status": "verified" і "sources". `glossary` называе запісы
секцыі places без праверкі — гэта не памылка (выдуманае месца крыніцы не мае),
а спіс, што яшчэ трэба паглядзець.

Назвы, дзе спрацаваў шаблон правапісу (pravapis.py: д/т, падвоеныя, -э на канцы,
часціцы…), `glossary` таксама называе — з пунктамі Правілаў, без іх тэксту; поўны спіс —
у build/pravapis.md. Назва знікае са спісу, калі ў sources ёсць "pravapis:§…" або
be.wikipedia, ці калі такая беларуская назва ёсць у dicts/wikipedia.json. Гэта не памылка,
а спіс для каардынатара паміж хвалямі: `belloc pravapis 12.7` дае тэкст пункта.
"""
from __future__ import annotations

import json
import os
import re

from . import pravapis
from .ortho import text_problems

TITLES = {
    "characters": "Персанажы", "places": "Месцы", "items": "Прадметы",
    "organizations": "Арганізацыі", "races": "Расы", "terms": "Тэрміны",
    "factions": "Фракцыі", "mechs": "Мехі", "vehicles": "Тэхніка",
    "ships": "Караблі",
}


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_layers(paths: list[str]) -> dict:
    """Слаі гласарыя (публічны, лакальны) у адзін: секцыі зліваюцца, наступны слой перамагае."""
    data: dict = {}
    for path in paths:
        for key, value in load(path).items():
            if isinstance(value, dict) and isinstance(data.get(key), dict):
                data[key] = {**data[key], **value}
            else:
                data[key] = value
    return data


def sections(data: dict):
    for key, entries in data.items():
        if not key.startswith("_") and isinstance(entries, dict):
            yield key, entries


def validate(data: dict) -> list[str]:
    errors = []
    keys = {en for _, entries in sections(data) for en in entries}
    # «armor class» → ключ «armor class (AC)» / «black mage, black magician»
    heads = {k.lower() for k in keys} | {re.split(r" \(|, ", k.lower())[0] for k in keys}
    for sec, entries in sections(data):
        for en, info in entries.items():
            if not isinstance(info, dict):
                errors.append(f"{sec}/{en}: запіс мусіць быць аб'ектам")
                continue
            if "bel" not in info:
                errors.append(f"{sec}/{en}: няма поля bel")
            # «1) гл. dexterity 2) …» — нумар наступнага значэння не частка ключа
            for ref in re.findall(r"гл\.(?: тс\.)? ([^,;()]+?)(?=\s+\d+\)|[,;()]|$)",
                                  info.get("bel", "")):
                if ref.strip().lower() not in heads:
                    errors.append(f"{sec}/{en}: спасылка на неіснуючы ключ «{ref.strip()}»")
            if info.get("gender", "м") not in ("м", "ж", "н", "мн", ""):
                errors.append(f"{sec}/{en}: невядомы род «{info['gender']}»")
            for name in ("alt", "forms", "aliases", "sources"):
                value = info.get(name, [])
                if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
                    errors.append(f"{sec}/{en}: {name} мусіць быць спісам непустых радкоў")
            if info.get("status", "draft") not in ("draft", "verified"):
                errors.append(f"{sec}/{en}: невядомы status «{info['status']}»")
            for url in info.get("sources", []) if isinstance(info.get("sources"), list) else []:
                if not isinstance(url, str):
                    continue
                if url.startswith("pravapis:"):
                    if pravapis.available() and not pravapis.exists(url):
                        errors.append(f"{sec}/{en}: такога пункта ў Правілах няма — {url} "
                                      f"(фармат pravapis:§12.7)")
                elif not url.startswith("https://"):
                    errors.append(f"{sec}/{en}: крыніца не https і не pravapis:§… — {url}")
            for alias in info.get("aliases", []) if isinstance(info.get("aliases"), list) else []:
                if isinstance(alias, str) and alias[:1].islower():
                    errors.append(f"{sec}/{en}: aliases «{alias}» з малой літары — гэта агульнае "
                                  f"слова, а не назва; лінтэр яго не ўлічвае")
            bel = info.get("bel", "")
            if isinstance(bel, str):
                for msg in text_problems(bel):
                    errors.append(f"{sec}/{en}: {msg}")
            for form in info.get("forms", []) if isinstance(info.get("forms"), list) else []:
                if isinstance(form, str):
                    for msg in text_problems(form):
                        errors.append(f"{sec}/{en}: forms «{form}»: {msg}")
    return errors


def unverified(data: dict, section: str = "places") -> list[tuple[str, str]]:
    """Запісы секцыі без праверкі: [(арыгінал, bel)].

    Праверка — "status": "verified" і хоць адна крыніца ў "sources".
    Крыжаваныя спасылкі («гл. …») не лічацца: правяраецца запіс, на які яны вядуць.
    """
    out = []
    for en, info in (data.get(section) or {}).items():
        if not isinstance(info, dict):
            continue
        bel = info.get("bel", "")
        if isinstance(bel, str) and bel.startswith("гл."):
            continue
        if info.get("status") != "verified" or not info.get("sources"):
            out.append((en, bel if isinstance(bel, str) else ""))
    return out


def _wiki_names() -> set[str]:
    """Беларускія назвы артыкулаў са слоўніка dicts/wikipedia.json."""
    from . import wiki
    try:
        entries = wiki.load()["entries"]
    except (OSError, ValueError):
        return set()
    # «Пётр (апостал)» — назва ў тэксце «Пётр»
    return {wiki.norm(re.sub(r"\s*\([^)]*\)$", "", e["be"])) for e in entries.values() if e.get("be")}


def _common_words(words: set[str]) -> set[str]:
    """Тыя з words (ніжні рэгістр), што ёсць у беларускім слоўніку local/dicts/be_BY.

    Слоўніка няма (не спампаваны) або няма чым яго чытаць — пусты набор: спіс правапісу
    тады проста шырэйшы.
    """
    from . import dicts
    if not words or not os.path.exists(dicts.path("be_BY.dic")):
        return set()
    try:
        from .lint import hunspell_unknown
        return words - hunspell_unknown(words, dicts.path("be_BY"))
    except (SystemExit, OSError):
        return set()


def pravapis_todo(data: dict, wiki_names: set[str] | None = None,
                  common: set[str] | None = None) -> list[tuple[str, str, str, list[str]]]:
    """Назвы, дзе спрацаваў шаблон правапісу і рашэння яшчэ няма: [(секцыя, арыгінал, bel, пункты)].

    Назва — bel з вялікай літары. Рашэнне — "pravapis:§…" або be.wikipedia у sources,
    або такая назва беларускага артыкула ў dicts/wikipedia.json. Агульныя словы ў назве
    (Майстэрня, Тэатр — ёсць у слоўніку be_BY) шаблоны літар не глядзяць.
    """
    from .wiki import norm
    if wiki_names is None:
        wiki_names = _wiki_names()
    if common is None:
        common = _common_words({p.lower() for _, entries in sections(data) for info in entries.values()
                                if isinstance(info, dict) and isinstance(info.get("bel"), str)
                                for p in pravapis.parts(info["bel"])})
    out = []
    for sec, entries in sections(data):
        for en, info in entries.items():
            if not isinstance(info, dict):
                continue
            bel = info.get("bel")
            if not isinstance(bel, str) or not bel[:1].isupper() or bel.startswith("гл."):
                continue
            sources = info.get("sources") if isinstance(info.get("sources"), list) else []
            if any(isinstance(s, str) and s.startswith(("pravapis:", "https://be.wikipedia.org"))
                   for s in sources):
                continue
            if norm(bel) in wiki_names:
                continue
            refs: list[str] = []
            for _, rs, _ in pravapis.check(bel, common):
                refs += [r for r in rs if r not in refs]
            if refs:
                out.append((sec, en, bel, refs))
    return out


def render_pravapis(todo: list[tuple[str, str, str, list[str]]], title: str) -> str:
    out = [f"# Правапіс: праверыць — {title}\n",
           "> Назвы гласарыя, дзе спрацаваў шаблон правапісу (core/belloc/pravapis.py).",
           "> Гэта не памылкі: пункт кажа, што прачытаць. Тэкст пункта — `belloc pravapis 12.7`.",
           "> Рашэнне — у sources запісу: \"pravapis:§12.7\" (або спасылка на be.wikipedia).\n",
           "| Секцыя | Арыгінал | Беларуская | Пункты |", "|---|---|---|---|"]
    for sec, en, bel, refs in todo:
        out.append(row(sec, en, bel, ", ".join(pravapis.label(r) for r in refs)))
    return "\n".join(out) + "\n"


def row(*cells: str) -> str:
    return "|" + "|".join(f" {c.replace('|', chr(92) + '|')} " if c else " "
                          for c in cells) + "|"


def render(data: dict, title: str) -> str:
    out = [f"# Гласарый — {title} (беларускі пераклад)\n",
           "> Уласныя назвы і тэрміны. Поле «род»: м/ж/н/мн.",
           "> Файл генеруецца з `glossary.json` — праўкі ўносьце туды.\n"]
    for sec, entries in sections(data):
        if not entries:
            continue
        out += ["---\n", f"## {TITLES.get(sec, sec)}\n",
                "| Арыгінал | Беларуская | Род | Заўвага |", "|---|---|---|---|"]
        for en in sorted(entries):
            info = entries[en]
            out.append(row(en, info.get("bel", ""), info.get("gender", ""), info.get("note", "")))
        out.append("")
    return "\n".join(out)


def run(glossary_paths: list[str], md_path: str, title: str, check: bool) -> int:
    data = load_layers(glossary_paths)
    errors = validate(data)
    for e in errors:
        print("  памылка:", e)
    total = sum(len(e) for _, e in sections(data))
    empty = sum(1 for _, e in sections(data) for i in e.values()
                if isinstance(i, dict) and not i.get("bel"))
    print(f"запісаў {total}, без bel {empty}, памылак {len(errors)}")
    todo = unverified(data)
    if todo:
        print(f"месцаў без праверкі (status verified + sources): {len(todo)}")
        for en, bel in todo[:20]:
            print(f"  {en} → {bel or '—'}")
        if len(todo) > 20:
            print(f"  … і яшчэ {len(todo) - 20}")
    pv = pravapis_todo(data)
    pv_path = os.path.join(os.path.dirname(os.path.abspath(md_path)), "pravapis.md")
    if pv:
        print(f"правапіс — назваў праверыць: {len(pv)} (поўны спіс — {pv_path})")
        for _, en, bel, refs in pv[:20]:
            print(f"  {en} → {bel} — {', '.join(pravapis.label(r) for r in refs)}")
        if len(pv) > 20:
            print(f"  … і яшчэ {len(pv) - 20}")
    text = render(data, title)
    if check:
        current = open(md_path, encoding="utf-8").read() if os.path.exists(md_path) else None
        if current != text:
            print(f"{md_path} састарэў")
            return 1
        return 1 if errors else 0
    os.makedirs(os.path.dirname(os.path.abspath(md_path)), exist_ok=True)
    with open(md_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("запісана:", md_path)
    if pv:
        with open(pv_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(render_pravapis(pv, title))
    elif os.path.exists(pv_path):
        os.remove(pv_path)
    return 1 if errors else 0
