"""extract: табліцы моў гульні → local/<гульня>/source/."""
from __future__ import annotations

import json
import os

import UnityPy

from ...config import Loc
from ...install.target import Target
from . import sources, table
from .common import SECTION, container, table_path, tables


def _write_json(path: str, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def extract(loc: Loc, out: str | None = None):
    from ..unity.bundles import unity_version
    s = loc.section(SECTION)
    out = out or loc.source
    os.makedirs(out, exist_ok=True)
    data_dir = loc.game(s["data_dir"])
    langs = s["langs"]                                  # {мова: папка}, напр. {"en": "ENG"}
    ids = {}
    cont = container(data_dir)
    for folder in {*langs.values(), s["target"]}:
        p = table_path(folder)
        if p not in cont:
            raise SystemExit(f"у Resources няма {p}")
        ids[folder] = cont[p]
    path = Target(os.path.join(data_dir, "resources.assets")).source()     # не наш патч
    assets = tables(UnityPy.load(path), ids)
    parsed = {f: table.read(a.m_Script) for f, a in assets.items()}

    src = parsed[langs[loc.source_lang]]
    keys = {sec: [k for k, _ in rows.values()] for sec, rows in src.items()}
    srcs = sources.scan(data_dir)
    where = sources.classify(keys, srcs)

    # табліцы ў парадку сыходных файлаў: спачатку дыялогі, номаі, журнал, потым астатняе
    order = {"dialogue": 0, "nomai": 1, "shiplog": 2, "misc": 3, "ui": 4}
    rows = []
    for sec, kv in src.items():
        for pub, (key, _) in kv.items():
            t, ctx = where[sec][key]
            rows.append((order[t.split("/")[0]], t, sec, pub, key, ctx))
    pos = {}
    for sec, kv in src.items():
        pos.update({(sec, pub): i for i, pub in enumerate(kv)})
    # унутры табліцы — парадак, у якім радкі ідуць у сыходных XML (размова, сцяна номаі,
    # запіс журнала чытаюцца па парадку); чаго там няма — па парадку табліцы гульні
    first_seen = {}
    for sec, items in sources.origins(srcs).items():
        for i, (text, _, _) in enumerate(items):
            first_seen.setdefault((sec, sources.norm(text)), i)
    rows.sort(key=lambda r: (r[0], r[1], first_seen.get((r[2], sources.norm(r[4])), 10 ** 9),
                             pos[(r[2], r[3])]))

    by_lang: dict[str, dict] = {l: {} for l in langs}
    ctx_out: dict[str, dict] = {}
    for _, t, sec, pub, key, ctx in rows:
        for l, folder in langs.items():
            by_lang[l].setdefault(t, {})[pub] = parsed[folder][sec].get(pub, ("", ""))[1].strip()
        if ctx:
            ctx_out.setdefault(t, {})[pub] = ctx
    for l in langs:
        _write_json(os.path.join(out, f"{l}.json"), by_lang[l])
    _write_json(os.path.join(out, "context.json"), ctx_out)
    meta = {"unity": unity_version(data_dir), "steam_buildid": loc.steam_buildid(),
            "rows": len(rows), "sections": {sec: len(kv) for sec, kv in src.items()},
            "tables": {t: len(v) for t, v in by_lang[loc.source_lang].items()},
            "with_context": sum(len(v) for v in ctx_out.values())}
    _write_json(os.path.join(out, "meta.json"), meta)
    print(f"радкоў {len(rows)} ({', '.join(f'{k} {v}' for k, v in meta['sections'].items())}) "
          f"у {len(meta['tables'])} табліцах, з кантэкстам {meta['with_context']}; "
          f"Unity {meta['unity']}, buildid {meta['steam_buildid']}")

