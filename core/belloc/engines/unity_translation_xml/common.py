"""Агульнае для extract і apply: дзе ляжаць табліцы моў і масівы шрыфтоў."""
from __future__ import annotations

import os
import struct

import UnityPy

NAME = "unity-translation-xml"

SECTION = "translation_xml"

# TextTranslation (MonoBehaviour) — пасля загалоўка MonoBehaviour масівы PPtr<Font>
# па слотах моў у такім парадку, затым float[] інтэрвалаў і памераў
FONT_ARRAYS = ("m_fonts", "m_dynamicFonts", "m_languageFonts", "m_gameOverFonts")


def container(data_dir: str) -> dict[str, int]:
    """{шлях у Resources: path_id у resources.assets} з ResourceManager (globalgamemanagers)."""
    env = UnityPy.load(os.path.join(data_dir, "globalgamemanagers"))
    for o in env.objects:
        if o.type.name != "ResourceManager":
            continue
        ext = [e.path.replace("\\", "/").split("/")[-1].lower() for e in o.assets_file.externals]
        res = {}
        for path, ptr in o.read_typetree()["m_Container"]:
            fid = ptr["m_FileID"]
            if fid > 0 and ext[fid - 1] == "resources.assets":
                res[path] = ptr["m_PathID"]
        return res
    raise SystemExit("у globalgamemanagers няма ResourceManager")


def table_path(folder: str) -> str:
    return f"translation/{folder.lower()}/translation"


def tables(env, ids: dict[str, int]) -> dict[str, object]:
    """{папка мовы: TextAsset} — ids: {папка: path_id}."""
    by_id = {pid: lang for lang, pid in ids.items()}
    res = {}
    for o in env.objects:
        if o.type.name == "TextAsset" and o.path_id in by_id:
            res[by_id[o.path_id]] = o.read()
    missing = set(ids) - set(res)
    if missing:
        raise SystemExit(f"не знойдзены табліцы моў: {sorted(missing)}")
    return res


def font_arrays(raw: bytes) -> dict[str, list[tuple[int, int, int]]]:
    """Масівы шрыфтоў TextTranslation: {поле: [(зрух PPtr у raw, fileID, pathID)]}.

    MonoBehaviour: PPtr m_GameObject (12), m_Enabled (4), PPtr m_Script (12), m_Name
    (int32 + UTF-8, выраўнаванне 4), далей — масівы: int32 колькасць + PPtr (int32, int64)."""
    off = 28
    n = struct.unpack_from("<i", raw, off)[0]
    off = (off + 4 + n + 3) & ~3
    res = {}
    for field in FONT_ARRAYS:
        c = struct.unpack_from("<i", raw, off)[0]
        if not 0 < c <= 64:
            raise ValueError(f"{field}: дзіўная колькасць {c}")
        off += 4
        res[field] = [(off + 12 * i, *struct.unpack_from("<iq", raw, off + 12 * i)) for i in range(c)]
        off += 12 * c
    return res
