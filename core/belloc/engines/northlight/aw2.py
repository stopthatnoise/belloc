# SPDX-License-Identifier: GPL-3.0-or-later
"""Усталёўка тэксту і заставак Alan Wake II з арыгінальных файлаў гульца."""
from __future__ import annotations

import json
import re
import shutil
import struct
import tempfile
from pathlib import Path

from ... import tables
from ...install.paths import inside
from ...install.target import Target
from . import aw2_archive as archive, rmd
from .generic import FormatError
from .writes import file_state, recover, transaction

SCHEMA = 6
DIR = "data_pack2/pc"
TABLE = "strings"
TEXT = ("base-en.rmdtoc", "base-en-000.rmdblob")
REPLACED = (*TEXT, archive.TOC_NAME)
NAMES = (*REPLACED, archive.BLOB_NAME)
VERIFY = "Праверце цэласнасць файлаў у Epic Games Launcher і паўтарыце."
LEGACY = "Спачатку выдаліце ранейшы беларусізатар Alan Wake II або праверце файлы ў Epic Games Launcher."


def enabled(p):
    return p["northlight"].get("format") == "aw2"


def _hashes(p):
    value = p["northlight"].get("ui_sha256")
    if (not isinstance(value, dict) or value.keys() != archive.UI_PATHS.keys()
            or not all(isinstance(h, str) and re.fullmatch("[0-9a-f]{64}", h) for h in value.values())):
        raise SystemExit("Northlight: патрэбныя адбіткі трох арыгінальных рэсурсаў Alan Wake II.")
    return value


def payload(p):
    _hashes(p)
    return {"schema": SCHEMA, "assets": archive.assets()}


def check_path(p):
    return inside("", DIR, TEXT[0])


def _files(root):
    return [Target(inside(root, DIR, name)) for name in NAMES]


def _complete(target):
    return Path(target.orig).is_file() and target.ours()


def installed(game_dir, p):
    *files, overlay = _files(game_dir)
    return all(_complete(t) for t in files) and overlay.ours()


def _verify_text_pair(pair):
    if not all(Path(t.path).is_file() for t in pair) or pair[0].replaced() != pair[1].replaced():
        raise SystemExit(VERIFY)


def _verify_ownership(files, overlay):
    for t in files:
        if Path(t.mark).exists() and not Path(t.orig).exists():
            raise SystemExit(VERIFY)
    if Path(overlay.orig).exists() or (Path(overlay.path).exists() and not overlay.ours()):
        raise SystemExit("Па шляху заставак ужо ляжыць чужы файл. " + VERIFY)


def _read_entries(files):
    try:
        return archive.read_text(*(t.source() for t in files))
    except (FormatError, rmd.PairMismatch, OSError, struct.error, UnicodeError, IndexError) as exc:
        raise SystemExit("Не ўдалося прачытаць англійскі пакет Alan Wake II. " + VERIFY) from exc


def extract(loc, p, out):
    a, b, generic, _ = _files(loc.game_dir)
    _verify_text_pair((a, b))
    if Path(generic.path).is_file():
        try:
            toc = archive.Archive(Path(generic.source()).read_bytes())
        except (FormatError, OSError, struct.error, UnicodeError, IndexError) as exc:
            raise SystemExit("Не ўдалося прачытаць інтэрфейс Alan Wake II. " + VERIFY) from exc
        if archive.LEGACY_OVERLAY in toc.blobs:
            raise SystemExit(LEGACY)
    entries = _read_entries((a, b))
    values = {}
    for key, text in entries:
        if key in values and values[key] != text:
            raise SystemExit("Northlight: розныя значэнні паўторнага ключа ў гульні.")
        values[key] = text
    dest = Path(out or loc.source)
    dest.mkdir(parents=True, exist_ok=True)
    with (dest / "en.json").open("w", encoding="utf-8", newline="\n") as f:
        json.dump({TABLE: values}, f, ensure_ascii=False, indent=1)
    with (dest / "meta.json").open("w", encoding="utf-8", newline="\n") as f:
        json.dump({"source": "game", "strings": {"en": len(values)}}, f, ensure_ascii=False, indent=1)


def apply(game_dir, p, out, log):
    hashes = _hashes(p)
    a, b, generic, overlay = targets = _files(game_dir)
    if not out:
        recover((a, b), (generic, overlay))
    _verify_ownership((a, b, generic), overlay)
    _verify_text_pair((a, b))
    if not Path(generic.path).is_file():
        raise SystemExit(VERIFY)
    if out:
        destinations = [Path(t.path) for t in _files(out)]
        source_paths = {Path(t.path).resolve() for t in targets}
        if any(f.resolve() in source_paths for f in destinations):
            raise SystemExit("Northlight: --out не можа перапісваць зыходныя файлы гульні.")
    original_state = file_state(targets)
    pc = Path(generic.path).parent
    translations = p.get("strings", {}).get(TABLE, {})
    expected = p.get("src_hash", {}).get(TABLE, {})
    try:
        toc = archive.Archive(Path(generic.source()).read_bytes())
        if archive.LEGACY_OVERLAY in toc.blobs or archive.OVERLAY_PATH in toc.blobs:
            raise SystemExit(LEGACY)
        donors = [Target(str(archive.blob_path(pc, name))) for name in toc.blobs]
        donor_state = file_state(donors)
        toc.verify_blob_headers(pc)
        result, changed, stale, foreign = [], set(), set(), set()
        for key, text in _read_entries((a, b)):
            translated = translations.get(key)
            if translated:
                if expected.get(key) == tables.src_hash(text):
                    text = translated
                    changed.add(key)
                else:
                    stale.add(key)
                    if translated == text and re.search("[А-Яа-яЁёІіЎў]", text):
                        foreign.add(key)
            result.append((key, text))
        if foreign:
            raise SystemExit(LEGACY)
        if not changed:
            raise SystemExit("Ніводны зыходны радок перакладу не супаў з гульнёй. " + VERIFY)
        with tempfile.TemporaryDirectory(prefix="belloc-aw2-") as temp:
            stage = Path(temp)
            log("Northlight: збіраю тэкст і застаўкі Alan Wake II…")
            archive.write_text(result, a.source(), b.source(), *(stage / name for name in TEXT))
            archive.build_title_cards(pc, toc, p, hashes, stage)
            if file_state(targets) != original_state or file_state(donors) != donor_state:
                raise SystemExit(VERIFY)
            if out:
                for name, dest in zip(NAMES, destinations, strict=True):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(stage / name, dest)
            else:
                with transaction(targets):
                    for t in (a, b, generic):
                        t.base()
                    for name, target in zip(NAMES, targets, strict=True):
                        shutil.copyfile(stage / name, target.path)
                        target.written()
    except (FormatError, rmd.PairMismatch, OSError, struct.error, UnicodeError, IndexError, KeyError) as exc:
        raise SystemExit(f"Northlight: не ўдалося сабраць Alan Wake II. {exc}. {VERIFY}") from exc
    log(f"Northlight: {len(changed)} замен, {len(stale)} змененых арыгіналаў прапушчана.")
    return {"strings": len(changed), "stale": len(stale), "title_cards": len(archive.assets())}


def restore(game_dir, p, log):
    a, b, generic, overlay = targets = _files(game_dir)
    recover((a, b), (generic, overlay))
    if not any(Path(t.mark).exists() or Path(t.orig).exists() for t in targets):
        log("Northlight: пераклад ужо выдалены")
        return
    _verify_ownership((a, b, generic), overlay)
    _verify_text_pair((a, b))
    if not Path(generic.path).is_file():
        raise SystemExit(VERIFY)
    if Path(overlay.mark).exists() and not _complete(generic):
        if not generic.replaced():
            raise SystemExit(VERIFY)
        try:
            toc = archive.Archive(Path(generic.path).read_bytes())
        except (FormatError, OSError, struct.error, UnicodeError, IndexError) as exc:
            raise SystemExit(VERIFY) from exc
        if archive.OVERLAY_PATH in toc.blobs:
            raise SystemExit(VERIFY)
    with transaction(targets):
        messages = [t.restore() for t in (a, b, generic) if Path(t.mark).exists()]
        if overlay.ours():
            Path(overlay.path).unlink()
        Path(overlay.mark).unlink(missing_ok=True)
    for message in messages:
        log(message.replace("Steam", "Epic Games"))
    log("Northlight: застаўкі Alan Wake II выдаленыя")
