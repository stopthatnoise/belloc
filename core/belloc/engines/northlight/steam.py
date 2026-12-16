# SPDX-License-Identifier: GPL-3.0-or-later
"""Усталёўка паўночных Steam-гульняў з моўнымі пакетамі COTR v2 і .bin/.rmdp."""
from __future__ import annotations

import json
import re
import shutil
import struct
import tempfile
import zlib
from pathlib import Path

from ... import payload as package, tables
from ...install.paths import inside
from ...install.target import Target, sha256
from . import alan_font, aw2_archive as cotr, firebreak, legacy, rmd
from .aw2_archive import require
from .writes import file_state, recover, transaction

SCHEMA = 6
TABLE = "strings"
FIREBREAK, CONTROL, ALAN_WAKE = "firebreak", "control", "alan-wake"
FORMATS = (FIREBREAK, CONTROL, ALAN_WAKE)
VERIFY = "Праверце цэласнасць гульні ў Steam і паўтарыце."
AW_TABLE = "/locale/en/string_table.bin"
AW_FONTS = ("customer_facing.binfnt", "customer_facing_typewriter.binfnt")
AW_DONORS = ("ep999-003-ru", "ep999-000-ru")
DATA_ERRORS = (ValueError, OSError, struct.error, zlib.error, IndexError, OverflowError)


def section(p):
    return p["northlight"]


def mode(p):
    return section(p).get("format")


def enabled(p):
    return mode(p) in FORMATS


def original_hashes(p):
    value = section(p).get("en_sha256")
    if not isinstance(value, list) or len(value) != 2 or not all(
            isinstance(item, str) and re.fullmatch(r"[0-9a-f]{64}", item) for item in value):
        raise SystemExit("Northlight: патрэбныя адбіткі арыгінальных .bin і .rmdp Alan Wake.")
    return value


def keep_source_keys(p):
    keys = section(p).get("keep_source_keys", [])
    if not isinstance(keys, list) or not all(isinstance(key, str) and key for key in keys):
        raise SystemExit("Northlight: keep_source_keys мусіць быць спісам ключоў.")
    return set(keys)


def payload(p):
    assets = []
    if mode(p) == ALAN_WAKE:
        original_hashes(p)
        assets = [alan_font.TYPEWRITER_ASSET, alan_font.TYPEWRITER_LICENSE]
    elif mode(p) == FIREBREAK:
        keep_source_keys(p)
        if firebreak.config(section(p)):
            assets = firebreak.assets()
    return {"schema": SCHEMA, "assets": assets}


def text_pair(root, kind, lang):
    if kind == FIREBREAK:
        directory, name = "data_pack2/pc", f"base-{lang}"
        suffixes = ".rmdtoc", "-000.rmdblob"
    elif kind == CONTROL:
        directory, name = "data_packfiles", f"ep100-000-generic-{lang}"
        suffixes = ".bin", ".rmdp"
    else:
        directory, name = "data", "ep999-004-en"
        suffixes = ".bin", ".rmdp"
    return [Target(inside(root, directory, name + ext)) for ext in suffixes]


def graphics_pair(root, p):
    if mode(p) != FIREBREAK or not firebreak.config(section(p)):
        return []
    return [Target(inside(root, "data_pack2/pc", name)) for name in (cotr.TOC_NAME, cotr.BLOB_NAME)]


def target_language(kind):
    return "en" if kind == ALAN_WAKE else "ru"


def check_path(p):
    kind = mode(p)
    return text_pair("", kind, target_language(kind))[0].path


def check_pair(pair):
    for target in pair:
        if not Path(target.path).is_file() or (Path(target.mark).is_file() and not Path(target.orig).is_file()):
            raise SystemExit(VERIFY)
    if pair[0].replaced() != pair[1].replaced():
        raise SystemExit(VERIFY)


def read_pair(pair, p, lang):
    check_pair(pair)
    files = [t.source() for t in pair]
    kind = mode(p)
    if kind == FIREBREAK:
        return cotr.read_text(*files, lang), None
    arc = legacy.Archive(*files, 2 if kind == ALAN_WAKE else 9)
    if kind == ALAN_WAKE:
        # Складзеныя старым фарматам запісы string_table могуць мець нестандартны CRC.
        require([sha256(f) for f in files] == original_hashes(p), "Англійскі пакет Alan Wake змяніўся")
        raw = arc.read(AW_TABLE, verify_crc=False)
    else:
        raw = arc.read("string_table.bin")
    return rmd.parse_st(raw), arc


def inputs(game_dir, p):
    kind = mode(p)
    target = text_pair(game_dir, kind, target_language(kind))
    source = target if kind == ALAN_WAKE else text_pair(game_dir, kind, "en")
    return source, target


def unique(rows, *, allow_empty_duplicates=False):
    values = {}
    for key, text in rows:
        previous = values.setdefault(key, text)
        if allow_empty_duplicates and not (previous and text):
            values[key] = previous or text
        else:
            require(previous == text, "Розныя значэнні паўторнага ключа")
    return values


def extract(loc, p, out):
    kind = mode(p)
    source, target = inputs(loc.game_dir, p)
    try:
        en = unique(read_pair(source, p, "en")[0])
        data = {"en": en}
        if kind != ALAN_WAKE:
            ru = unique(read_pair(target, p, "ru")[0], allow_empty_duplicates=kind == CONTROL)
            data["ru"] = ru
            if kind == FIREBREAK:
                data["en"] = {key: en[key] for key in ru if key in en}
    except DATA_ERRORS as exc:
        raise SystemExit(f"Northlight: не ўдалося прачытаць табліцы. {exc}. {VERIFY}") from exc
    dest = Path(out or loc.source)
    dest.mkdir(parents=True, exist_ok=True)
    meta = {"steam_buildid": loc.steam_buildid(), "source": "game",
            "strings": {lang: len(values) for lang, values in data.items()}}
    for name, values in {**{lang: {TABLE: rows} for lang, rows in data.items()}, "meta": meta}.items():
        with (dest / f"{name}.json").open("w", encoding="utf-8", newline="\n") as f:
            json.dump(values, f, ensure_ascii=False, indent=1)


def translated_rows(kind, en, rows, p):
    translations = p.get("strings", {}).get(TABLE, {})
    hashes = p.get("src_hash", {}).get(TABLE, {})
    keep = keep_source_keys(p) if kind == FIREBREAK else set()
    old = unique(rows, allow_empty_duplicates=kind == CONTROL)
    if kind == CONTROL:
        rows = [*rows, *((key, "") for key in en if key not in old)]
    result, done, stale = [], set(), set()
    for key, value in rows:
        source = en.get(key)
        if kind == CONTROL:
            source = source or old.get(key)
            value = en.get(key, value)
        translated = translations.get(key)
        if key in keep and source is not None:
            value = source
        elif translated:
            if source and hashes.get(key) == tables.src_hash(source):
                value = translated
                done.add(key)
            else:
                stale.add(key)
        result.append((key, value))
    require(bool(done), "Ніводны зыходны радок перакладу не супаў з гульнёй")
    return result, len(done), len(stale)


def alan_donors(root):
    return [[Target(inside(root, "localization/ru", name + ext)) for ext in (".bin", ".rmdp")]
            for name in AW_DONORS]


def alan_fonts(donors, p):
    wanted = {f"/fonts/locale/ru/{name}" for name in AW_FONTS}
    values = {}
    for pair in donors:
        exists = [Path(t.path).is_file() for t in pair]
        require(exists[0] == exists[1], "Рускі пакет са шрыфтамі няпоўны")
        if all(exists):
            arc = legacy.Archive(*(t.path for t in pair), 2)
            for name in (wanted - values.keys()) & arc.entries.keys():
                values[name] = arc.read(name)
        if values.keys() == wanted:
            break
    require(values.keys() == wanted, "Няма рускіх шрыфтоў Alan Wake")
    first, second = (values[f"/fonts/locale/ru/{name}"] for name in AW_FONTS)
    first = alan_font.patch_font(first)
    alan_font.check_letters(first)
    with open(package.asset(p, alan_font.TYPEWRITER_ASSET), "rb") as f:
        asset = f.read(4 * 1024 * 1024 + 1)
    require(len(asset) <= 4 * 1024 * 1024, "Рэсурс TT2020 завялікі")
    second = alan_font.typewriter(second, asset)
    return {f"/fonts/locale/en/{name}": font for name, font in zip(AW_FONTS, (first, second), strict=True)}


def check_graphics(generic, overlay):
    if not Path(generic.path).is_file() or (Path(generic.mark).is_file() and not Path(generic.orig).is_file()):
        raise SystemExit(VERIFY)
    if Path(overlay.orig).exists() or (Path(overlay.path).exists() and not overlay.ours()):
        raise SystemExit("Па шляху заставак ужо ляжыць чужы файл. " + VERIFY)
    if Path(overlay.mark).is_file() and generic.ours() != overlay.ours() and not (
            generic.replaced() and overlay.ours()):
        raise SystemExit(VERIFY)


def installed(game_dir, p):
    kind = mode(p)
    files = text_pair(game_dir, kind, target_language(kind))
    graphics = graphics_pair(game_dir, p)
    if graphics:
        toc, overlay = graphics
        if not (toc.ours() and overlay.ours() and Path(toc.orig).is_file()):
            return False
    return all(Path(t.orig).is_file() and t.ours() for t in files)


def apply(game_dir, p, out, log):
    kind = mode(p)
    source, target = inputs(game_dir, p)
    graphics = graphics_pair(game_dir, p)
    fonts = alan_donors(game_dir) if kind == ALAN_WAKE else []
    files = [*source, *target, *graphics, *(t for pair in fonts for t in pair)]
    if not out:
        recover(target, graphics)
    original = file_state(files)
    try:
        donors = []
        if graphics:
            toc_target, overlay = graphics
            check_graphics(toc_target, overlay)
            pc = Path(toc_target.path).parent
            toc = cotr.Archive(Path(toc_target.source()).read_bytes())
            blob_names, donors = firebreak.donors(pc, toc)
        donor_state = file_state(donors)
        en_rows, en_archive = read_pair(source, p, "en")
        rows, original_archive = (en_rows, en_archive) if kind == ALAN_WAKE else read_pair(target, p, "ru")
        result, changed, stale = translated_rows(kind, unique(en_rows), rows, p)
        with tempfile.TemporaryDirectory(prefix="belloc-northlight-steam-") as temp:
            stage = Path(temp)
            staged = [stage / Path(t.path).name for t in target + graphics]
            if kind == FIREBREAK:
                cotr.write_text(result, *(t.source() for t in target), *staged[:2], "ru")
            else:
                name = AW_TABLE if kind == ALAN_WAKE else "string_table.bin"
                data = rmd.build_st(result)
                replacements = {name: data}
                if fonts:
                    replacements.update(alan_fonts(fonts, p))
                original_archive.write(replacements, *staged[:2])
                verify = legacy.Archive(*staged[:2], original_archive.version)
                require(all(verify.read(key) == value for key, value in replacements.items()),
                        "Не прайшло кантрольнае чытанне .bin і .rmdp")
            if graphics:
                firebreak.stage(pc, toc, blob_names, p, firebreak.config(section(p)), stage)
            if file_state(files) != original or file_state(donors) != donor_state:
                raise SystemExit(VERIFY)
            publish(game_dir, p, out, target, graphics, staged, files + donors)
    except DATA_ERRORS as exc:
        raise SystemExit(f"Northlight: не ўдалося сабраць пераклад. {exc}. {VERIFY}") from exc
    log(f"Northlight: {changed} замен, {stale} змененых арыгіналаў прапушчана.")
    report = {"strings": changed, "stale": stale}
    if graphics:
        report["mission_titles"] = len(firebreak.JOBS)
    if fonts:
        report["fonts"] = len(AW_FONTS)
    return report


def publish(game_dir, p, out, target, graphics, staged, inputs):
    files = target + graphics
    if out:
        kind = mode(p)
        outs = text_pair(out, kind, target_language(kind)) + graphics_pair(out, p)
        if Path(game_dir).resolve() == Path(out).resolve():
            raise SystemExit("Northlight: --out не можа перапісваць файлы гульні.")
        for t in outs:
            dest = Path(t.path)
            for source in inputs:
                for name in (source.path, source.orig, source.mark):
                    other = Path(name)
                    if dest.resolve() == other.resolve() or (dest.exists() and other.exists() and dest.samefile(other)):
                        raise SystemExit("Northlight: --out не можа перапісваць файлы гульні.")
        for src, t in zip(staged, outs, strict=True):
            Path(t.path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, t.path)
        return
    with transaction(files):
        for t in target + graphics[:1]:
            t.base()
        for src, t in zip(staged, files, strict=True):
            shutil.copyfile(src, t.path)
            t.written()


def restore(game_dir, p, log):
    kind = mode(p)
    target = text_pair(game_dir, kind, target_language(kind))
    graphics = graphics_pair(game_dir, p)
    recover(target, graphics)
    text_tracked = any(Path(x).exists() for t in target for x in (t.mark, t.orig))
    graphics_tracked = any(Path(x).exists() for t in graphics for x in (t.mark, t.orig))
    if text_tracked:
        check_pair(target)
    if graphics_tracked:
        generic, overlay = graphics
        check_graphics(generic, overlay)
        if generic.replaced():
            try:
                current = cotr.Archive(Path(generic.path).read_bytes())
                require(cotr.OVERLAY_PATH not in current.blobs, "Мета захоўвае спасылку на застаўкі")
            except DATA_ERRORS as exc:
                raise SystemExit(VERIFY) from exc
    files = (target if text_tracked else []) + (graphics if graphics_tracked else [])
    with transaction(files):
        messages = [t.restore() for t in target if text_tracked]
        if graphics_tracked:
            messages.append(generic.restore())
            if overlay.ours():
                Path(overlay.path).unlink()
            Path(overlay.mark).unlink(missing_ok=True)
    for message in messages:
        log(message)
    if not files:
        log("Northlight: пераклад ужо выдалены")
