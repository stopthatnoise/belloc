# SPDX-License-Identifier: GPL-3.0-or-later
"""Unreal IoStore: табліцы LocalizeSystem у Drunken Goddess Reflux.

unreal_iostore.tables — {суфікс асета DA_LocalizeTextData: ID блока};
unreal_iostore.font — уключыць вольны Cormorant Garamond у пак шрыфту гульні.
Чытае табліцы з файлаў гульца і збірае тры файлы DGR_BE_P у ~mods. Мод замяняе
табліцы цалкам, таму ў метцы ёсць хэш .utoc, з якога ён сабраны: пасля абнаўлення
гульні installed() кажа «не», і лаўнчар прапануе паставіць пераклад нанова.
Збірае толькі на Windows (retoc.exe), выдаліць можна ўсюды.
"""

import json
import os
from pathlib import Path
import re
import struct
import tempfile

from ... import payload as package, retoc, tables
from ...install.paths import inside
from ...install.target import sha256
from ..unreal_locres import pak
from . import mod_files as mod, text_asset
from .container import Container

NAME = "unreal-iostore"
SECTION = "unreal_iostore"
WINDOWS_ONLY = True
TOC_NAME = mod.GAME + "-Windows.utoc"
FONT = "fonts/cormorant-garamond-semibold.ttf"
FONT_LICENSE = "fonts/OFL.txt"
FONT_TARGET = f"{mod.GAME}/Content/Bacchus/Gameplay/Font/Amarante-Regular/Amarante-Regular.ufont"
MOD_ID = 0x6E14A54F6BA80B7E  # CityHash64 ад UTF-16LE ніжняга рэгістра DGR_BE_P.
TOC_VERSION = "ReplaceIoChunkHashWithIoHash"
VERIFY_STEAM = "Праверце цэласнасць файлаў гульні ў Steam."
ERRORS = (OSError, RuntimeError, ValueError, TypeError, KeyError, AssertionError, struct.error)
PYINSTALLER = ["--collect-all", "ooz"] + [
    item for name in ("UnityPy", "cv2", "spylls", "fontTools", "PIL", "numpy")
    for item in ("--exclude-module", name)
]


def table_ids(section):
    ids = section.get("tables")
    if (not isinstance(ids, dict) or not 0 < len(ids) <= 32
            or any(not isinstance(name, str) or not re.fullmatch("[A-Za-z][A-Za-z0-9_]{0,40}", name)
                   or not isinstance(chunk, str) or not re.fullmatch("[0-9a-f]{22}01", chunk)
                   for name, chunk in ids.items())
            or len(set(ids.values())) != len(ids)):
        raise ValueError("Няправільны спіс тэкставых табліц Unreal IoStore")
    return ids


def payload(loc):
    section = loc.section(SECTION)
    try:
        table_ids(section)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    hashes = {tab: {row["key"]: row["src_hash"] for row in rows if row["bel"]}
              for tab, rows in tables.load_repo(loc).items()}
    assets = [FONT, FONT_LICENSE] if section.get("font") else []
    return {SECTION: section, "src_hash": hashes, "assets": assets}


def check_path(p):
    return os.path.join(*mod.PAKS, TOC_NAME)


def source_files(root):
    toc = Path(inside(str(root), *mod.PAKS, TOC_NAME))
    blob = Path(inside(str(root), *mod.PAKS, toc.with_suffix(".ucas").name))
    if not toc.is_file() or not blob.is_file():
        raise ValueError("Няма пары арыгінальных .utoc і .ucas. " + VERIFY_STEAM)
    return toc, blob


def source_stamp(files):
    try:
        return [(item.st_size, item.st_mtime_ns) for item in (path.stat() for path in files)]
    except FileNotFoundError as exc:
        raise ValueError("Файлы гульні змяніліся падчас зборкі. " + VERIFY_STEAM) from exc


def read_tables(root, ids):
    files = source_files(root)
    before = source_stamp(files)
    try:
        reader = Container(*files)
        result = {tab: text_asset.read_asset(reader.read(chunk)) for tab, chunk in ids.items()}
    except ERRORS as exc:
        raise ValueError(f"Не ўдалося прачытаць арыгіналы. {exc}. {VERIFY_STEAM}") from exc
    if before != source_stamp(files):
        raise ValueError("Файлы гульні змяніліся падчас чытання. Паўтарыце пасля абнаўлення.")
    return result


def extract(loc, out=None):
    try:
        source = read_tables(loc.game_dir, table_ids(loc.section(SECTION)))
        directory = Path(out or loc.source)
        directory.mkdir(parents=True, exist_ok=True)
        for lang, index in (("en", text_asset.EN), ("ru", text_asset.RU)):
            rows = {tab: {row.key: row.texts[index] for row in asset.rows} for tab, asset in source.items()}
            with (directory / f"{lang}.json").open("w", encoding="utf-8", newline="\n") as f:
                json.dump(rows, f, ensure_ascii=False, indent=1)
        with (directory / "meta.json").open("w", encoding="utf-8", newline="\n") as f:
            json.dump({"steam_buildid": loc.steam_buildid(), "source": "game"}, f)
    except ERRORS as exc:
        raise SystemExit(f"Unreal IoStore: {exc}") from exc


def changed_rows(asset, translated, expected):
    matching = {row.key: translated[row.key] for row in asset.rows if row.key in translated
                and expected.get(row.key) == tables.src_hash(row.texts[text_asset.EN])}
    return matching, len(translated) - len(matching)


def container_header(chunks):
    ids = sorted(int.from_bytes(bytes.fromhex(chunk)[:8], "little") for chunk in chunks)
    # Загаловак v5, асеты гэтай гульні без імпартаваных пакетаў і карт шэйдараў.
    header = bytearray(struct.pack("<4siQI", b"nCoI", 5, MOD_ID, len(ids)))
    for package_id in ids:
        header.extend(struct.pack("<Q", package_id))
    header.extend(struct.pack("<I", 16 * len(ids)))
    header.extend(bytes(16 * len(ids) + 20))
    header.extend(struct.pack("<qqB", len(header) + 16, 1, 0))
    header.extend(bytes(-len(header) % 16))
    return bytes(header)


def font_pak(p, target):
    files = {}
    if p[SECTION].get("font"):
        with open(package.asset(p, FONT), "rb") as f:
            raw = f.read((2 << 20) + 1)
        if not 12 <= len(raw) <= 2 << 20 or raw[:4] not in (b"\0\x01\0\0", b"OTTO"):
            raise ValueError("Не ўдалося прачытаць TTF для перакладу")
        count, = struct.unpack_from(">H", raw, 4)
        if 12 + count * 16 > len(raw) or b"fvar" in (raw[i:i + 4] for i in range(12, 12 + count * 16, 16)):
            raise ValueError("Патрэбны статычны шрыфт")
        files[FONT_TARGET] = struct.pack("<I", len(raw)) + raw + bytes(4)
    pak.write(str(target), files)
    check = pak.Pak(str(target))
    try:
        if any(check.read(name) != data for name, data in files.items()):
            raise ValueError("Кантрольнае чытанне шрыфту не супала")
    finally:
        check.close()


def build(root, p, stage, work):
    ids = table_ids(p[SECTION])
    translated, expected = p["strings"], p["src_hash"]
    if not translated.keys() <= ids.keys():
        raise ValueError("Пераклад спасылаецца на невядомую табліцу")
    tool = retoc.executable()
    source = read_tables(root, {tab: chunk for tab, chunk in ids.items() if tab in translated})
    raw = work / "raw"
    chunks = raw / "chunks"
    chunks.mkdir(parents=True)
    entries = {}
    done = stale = 0
    for tab, asset in source.items():
        edits, skipped = changed_rows(asset, translated[tab], expected.get(tab, {}))
        stale += skipped
        if not edits:
            continue
        done += len(edits)
        chunk = ids[tab]
        (chunks / chunk).write_bytes(asset.replace(edits))
        entries[chunk] = f"../../../{mod.GAME}/Content/Bacchus/Text/DA_LocalizeTextData_{tab}.uasset"
    if not done:
        raise ValueError("Ніводны радок перакладу не супаў з арыгіналам гульні")
    header_id = struct.pack("<Q", MOD_ID).hex() + "00000006"
    (chunks / header_id).write_bytes(container_header(entries))
    with (raw / "manifest.json").open("w", encoding="utf-8", newline="\n") as f:
        json.dump({"chunk_paths": entries, "version": TOC_VERSION, "mount_point": "../../../"}, f)
    target = stage / (mod.STEM + ".utoc")
    retoc.command(tool, "pack-raw", raw, target)
    check = Container(target, target.with_suffix(".ucas"))
    if check.container_id != MOD_ID:
        raise ValueError("ID сабранага кантэйнера не супадае з імем мода")
    retoc.command(tool, "verify", target)
    for chunk in chunks.iterdir():
        if check.read(chunk.name) != chunk.read_bytes():
            raise ValueError("Кантрольнае чытанне блока IoStore не супала")
    font_pak(p, stage / (mod.STEM + ".pak"))
    return {"strings": done, "stale": stale}


def apply(game_dir, p, out=None, log=print):
    try:
        root = Path(game_dir).resolve(strict=True)
        folder = mod.mod_dir(root)
        originals = source_files(root)
        before = source_stamp(originals)
        source = sha256(str(originals[0]))
        if out:
            dest = Path(out).resolve()
            if dest.is_relative_to(root):
                raise ValueError("Для --out выберыце папку па-за гульнёй")
            dest.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".belloc-dgr-", dir=dest if out else root) as path:
            work = Path(path)
            stage = work / "stage"
            stage.mkdir()
            if not out:
                mod.owned(folder)
            result = build(root, p, stage, work)
            if out:
                if before != source_stamp(originals):
                    raise ValueError("Файлы гульні змяніліся падчас зборкі. Паўтарыце пасля абнаўлення.")
                for name, file in mod.paths(dest).items():
                    os.replace(stage / name, file)
            else:
                with mod.lock(root):
                    if before != source_stamp(originals):
                        raise ValueError("Файлы гульні змяніліся падчас зборкі. Паўтарыце пасля абнаўлення.")
                    folder.mkdir(parents=True, exist_ok=True)
                    mod.install(folder, stage, work / "backup", source)
    except ERRORS as exc:
        raise SystemExit(f"Unreal IoStore: {exc}") from exc
    log(f"Unreal IoStore: {result['strings']} замен, {result['stale']} прапушчана па адбітку арыгінала.")
    return result


def installed(game_dir, p):
    try:
        return mod.installed(mod.mod_dir(game_dir), Path(inside(str(game_dir), *mod.PAKS, TOC_NAME)))
    except SystemExit:
        return False


def restore(game_dir, p, log=print):
    try:
        folder = mod.mod_dir(game_dir)
        if folder.exists():
            with mod.lock(game_dir):
                mod.restore(folder)
    except ERRORS as exc:
        raise SystemExit(f"Unreal IoStore: {exc}") from exc
    log("Файлы перакладу Unreal IoStore выдаленыя.")
