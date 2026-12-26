# SPDX-License-Identifier: GPL-3.0-or-later
"""Адаптар Northlight; арыгіналы захоўвае стандартны Target belloc."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from pathlib import Path

from ... import tables
from ...install import paths, state
from ...install.target import Target
from . import aw2, districts, rmd, steam
from .generic import FormatError
from .writes import file_state as _file_state, journal_path, publish, recover, remove, unfinished

NAME, SECTION = "northlight", "northlight"
TABLE = "strings"
STEAM_CHANGED = "Northlight: файлы змяніліся звонку. Спачатку праверце цэласнасць гульні ў Steam."


def _profile(p):
    if aw2.enabled(p):
        return aw2
    if steam.enabled(p):
        return steam
    if steam.mode(p) is not None:
        raise SystemExit("Northlight: невядомы фармат моўнага пакета")
    return None


def _config(p):
    s = p[SECTION]
    # Гэты варыянт фармату правераны толькі для гэтых двух моўных слотаў.
    if s.get("target", "ru") != "ru" or s.get("source", "en") != "en":
        raise SystemExit("northlight: падтрымліваюцца толькі en → ru")
    return s


def _files(root, p, lang):
    s = _config(p)
    return [paths.inside(root, s.get("dir", "data_pack2/pc"), n)
            for n in (f"base-{lang}.rmdtoc", f"base-{lang}-000.rmdblob")]


def check_path(p):
    profile = _profile(p)
    if profile:
        return profile.check_path(p)
    return _files("", p, "ru")[0]


def _read(root, p, lang):
    a, b = [Target(f).source() for f in _files(root, p, lang)]
    try:
        raw, _ = rmd.read_string_table(a, b)
    except rmd.PairMismatch as exc:
        raise SystemExit(STEAM_CHANGED) from exc
    entries = rmd.parse_st(raw)
    seen = {}
    for key, text in entries:
        if key in seen and seen[key] != text:
            raise SystemExit("northlight: розныя значэнні паўторнага ключа ў гульні")
        seen[key] = text
    return entries


def payload(loc):
    hashes = {r["key"]: r["src_hash"] for r in tables.load_repo(loc).get(TABLE, []) if r["bel"]}
    section = loc.section(SECTION)
    data = {SECTION: section, "src_hash": {TABLE: hashes}}
    profile = _profile(data)
    if profile:
        return {**data, **profile.payload(data)}
    settings = districts.config(section)
    if settings:
        data.update(schema=districts.SCHEMA, assets=districts.assets(settings))
    return data


def extract(loc, out=None):
    p = {SECTION: loc.section(SECTION)}
    profile = _profile(p)
    if profile:
        return profile.extract(loc, p, out)
    dest = Path(out or loc.source)
    texts = {lang: dict(_read(loc.game_dir, p, lang)) for lang in ("en", "ru")}
    # Мэта перакладу — рускі слот; EN-only не дадаюцца ў яго без праверкі.
    keys = texts["ru"].keys()
    data = {lang: {TABLE: {k: values.get(k, "") for k in keys}} for lang, values in texts.items()}
    meta = {"steam_buildid": loc.steam_buildid(), "source": "game",
            "strings": {lang: len(values[TABLE]) for lang, values in data.items()}}
    dest.mkdir(parents=True, exist_ok=True)
    for name, values in {**data, "meta": meta}.items():
        with (dest / f"{name}.json").open("w", encoding="utf-8", newline="\n") as f:
            json.dump(values, f, ensure_ascii=False, indent=1)


def installed(game_dir, p):
    profile = _profile(p)
    if profile:
        return profile.installed(game_dir, p)
    text = [Target(f) for f in _files(game_dir, p, "ru")]
    if unfinished(text) or not all(_installed(t) for t in text):
        return False
    settings = districts.config(_config(p))
    if not settings:
        return True
    graphics = districts.targets(game_dir, settings)
    mark = state.read(game_dir)
    # Для тэкставай 0.9 лаўнчар прапануе абнаўленне.
    expected = isinstance(mark, dict) and mark.get("engine") == NAME \
        and mark.get("payload_schema") == districts.SCHEMA
    return (not expected and not _tracked(graphics)) or all(_installed(t) for t in graphics)


def _installed(target):
    return target.ours() and target.installed()


def _tracked(targets):
    return any(os.path.exists(f) for t in targets for f in (t.orig, t.mark))


def _recover(targets):
    """Сляды абарванай усталёўкі або выдалення — па журнале, адзін на ўсе пары."""
    recover(targets, journal_path(targets), pairs=len(targets) // 2)


def _check_pair(targets):
    if not all(os.path.exists(t.path) for t in targets):
        raise SystemExit("Northlight: няма поўнай пары файлаў. Праверце цэласнасць гульні ў Steam.")
    replaced = [t.replaced() for t in targets]
    if any(replaced) and not all(replaced):
        raise SystemExit(STEAM_CHANGED)
    return replaced


def apply(game_dir, p, out=None, log=print):
    profile = _profile(p)
    if profile:
        return profile.apply(game_dir, p, out, log)
    settings = districts.config(_config(p))
    text_targets = [Target(f) for f in _files(game_dir, p, "ru")]
    graphics = districts.targets(game_dir, settings) if settings else []
    targets = text_targets + graphics
    if out:
        destinations = _files(out, p, "ru")
        if settings:
            destinations.extend(t.path for t in districts.targets(out, settings))
        source_paths = {Path(t.path).resolve() for t in targets}
        if any(Path(f).resolve() in source_paths for f in destinations):
            raise SystemExit("Northlight: --out не можа перапісваць зыходныя файлы гульні")
    else:
        _recover(targets)
    _check_pair(text_targets)
    if graphics:
        _check_pair(graphics)
    inputs = targets + [Target(f) for f in _files(game_dir, p, "en")]
    original_state = _file_state(inputs)
    en = dict(_read(game_dir, p, "en"))
    ru = _read(game_dir, p, "ru")
    translations = p.get("strings", {}).get(TABLE, {})
    hashes = p.get("src_hash", {}).get(TABLE, {})
    result, done, stale = [], 0, 0
    for key, text in ru:
        if key == "EULA_TEXT" or key in p[SECTION].get("keep_source_keys", []):
            text = en.get(key, text)  # арыгінал чытаецца ў гульца, у пакет не кладзецца
        elif key in translations and translations[key]:
            if key not in en or not hashes.get(key) or tables.src_hash(en[key]) != hashes[key]:
                stale += 1
            else:
                text = translations[key]
                done += 1
        result.append((key, text))
    raw = rmd.build_st(result)
    # Спачатку поўная зборка і кантрольнае чытанне, толькі потым запіс у гульню.
    with tempfile.TemporaryDirectory(prefix="belloc-northlight-") as temp:
        staged = [os.path.join(temp, os.path.basename(t.path)) for t in targets]
        try:
            rmd.pack(raw, *(t.source() for t in text_targets), *staged[:2])
            if rmd.read_string_table(*staged[:2])[0] != raw:
                raise SystemExit("northlight: кантрольнае чытанне не супала")
            if settings:
                log("Northlight: збіраю застаўкі раёнаў…")
                districts.stage(game_dir, p, settings, temp)
        except rmd.PairMismatch as exc:
            raise SystemExit(STEAM_CHANGED) from exc
        except (FormatError, UnicodeError) as exc:
            raise SystemExit(f"Northlight: не ўдалося сабраць застаўкі раёнаў. {exc}.") from exc
        if _file_state(inputs) != original_state:
            raise SystemExit(STEAM_CHANGED)
        if out:
            for src, dest in zip(staged, destinations, strict=True):
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copyfile(src, dest)
        else:
            publish(staged, targets, journal_path(targets))
    log(f"Northlight: перакладзена {done}; прапушчана праз зменены або невядомы арыгінал: {stale}")
    result = {"strings": done, "stale": stale}
    if settings:
        result["districts"] = len(settings["zones"])
        log(f"Northlight: застаўкі раёнаў — {result['districts']}")
    return result


def restore(game_dir, p, log=print):
    profile = _profile(p)
    if profile:
        return profile.restore(game_dir, p, log)
    groups = [[Target(f) for f in _files(game_dir, p, "ru")]]
    settings = districts.config(_config(p))
    if settings:
        groups.append(districts.targets(game_dir, settings))
    _recover([t for pair in groups for t in pair])
    targets = []
    for pair in groups:
        if not _tracked(pair):
            continue
        replaced = _check_pair(pair)
        # файл без .orig і .bel — ужо арыгінал: так бывае пасля абарванай усталёўкі
        if not all(replaced) and not all(t.installed() for t in pair if _tracked([t])):
            raise SystemExit("Northlight: няма поўнай пары рэзервовых копій для выдалення")
        targets.extend(pair)
    if not targets:
        log("Northlight: пераклад ужо выдалены")
        return
    for message in remove(targets, journal_path(groups[0]), pairs=len(targets) // 2):
        log(message)
