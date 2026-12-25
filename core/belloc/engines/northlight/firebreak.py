# SPDX-License-Identifier: GPL-3.0-or-later
"""Застаўкі місій Firebreak у рускіх SVG рэсурсу ui.ui."""
import hashlib
import re
import struct

from ...install.target import Target
from . import aw2_archive as archive, districts
from .aw2_archive import require

UI = "data/uiresources/game/ui/ui.ui"
JOBS = ("jobsite_01", "jobsite_02", "jobsite_03", "jobsite_04", "jobsite_06", "jobsite_07", "jobsite_firefight")
SVG_DIR = "uiresources/game/symbols/job_titles/"


def config(section):
    if "ui_sha256" not in section:
        return None
    digest = section["ui_sha256"]
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise SystemExit("Northlight: патрэбны адбітак арыгінальнага ui.ui Firebreak.")
    return digest


def assets():
    return [f"mission_titles/{job}_be.svg" for job in JOBS]


def donors(pc, toc):
    require(archive.OVERLAY_PATH not in toc.blobs and archive.LEGACY_OVERLAY not in toc.blobs,
            "У файлах Firebreak ужо ёсць іншы пакет заставак")
    names = toc.resource_blobs(toc.file(UI)[1])
    return names, [Target(str(archive.blob_path(pc, name))) for name in names]


def patch_ui(original, p):
    ui = archive.UiResources(original, allow_gaps=True)
    data = bytearray(original)
    replacements = {}
    for job, relative in zip(JOBS, assets(), strict=True):
        name = f"{SVG_DIR}{job}/ru.svg"
        require(name in ui.embedded, "Няма SVG для місіі " + job)
        offset, size, position = ui.embedded[name]
        start = ui.start + offset
        old = ui.get(name)
        require(old.lstrip().startswith(b"<svg") and old.rstrip().endswith(b"</svg>"),
                "Не знойдзены зыходны SVG для місіі " + job)
        svg = districts._read_svg(p, relative, min(size, 512 * 1024))
        data[start:start + size] = svg.ljust(size, b" ")
        struct.pack_into("<Q", data, position + 8, len(svg))
        replacements[name] = svg
    patched = bytes(data)
    check = archive.UiResources(patched, allow_gaps=True)
    require(len(patched) == len(original) and check.embedded.keys() == ui.embedded.keys()
            and all(check.get(name) == (replacements[name] if name in replacements else ui.get(name))
                    for name in ui.embedded), "Не супалі рэсурсы Firebreak пасля запісу")
    return patched


def stage(pc, toc, names, p, digest, output):
    toc.verify_blob_headers(pc, names)

    def transform(_, original):
        require(hashlib.sha256(original).hexdigest() == digest, "Арыгінальны ui.ui Firebreak змяніўся")
        return patch_ui(original, p)

    archive.build_ui_overlay(pc, toc, {"missions": UI}, transform, output)
