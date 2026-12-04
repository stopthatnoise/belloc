"""payload, apply, restore, installed: наш пераклад → файлы гульні (або --out)."""
from __future__ import annotations

import os
import shutil

import UnityPy

from ...install.paths import inside, name
from ...install.target import Target
from . import table
from .common import SECTION, container, font_arrays, table_path, tables


def payload(loc) -> dict:
    return {"translation_xml": loc.section(SECTION), "source_lang": loc.source_lang}


def check_path(payload: dict) -> str:
    return payload["translation_xml"]["data_dir"]


def _files(s: dict) -> list[str]:
    return ["resources.assets", *s.get("fonts", {}).get("files", [])]


def _paths(game_dir: str, payload: dict) -> dict[str, str]:
    s = payload["translation_xml"]
    return {rel: inside(game_dir, s["data_dir"], name(rel)) for rel in _files(s)}


def _section_strings(strings: dict) -> dict[str, dict[str, str]]:
    """{табліца CSV: {ключ: bel}} → {секцыя XML: {ключ: bel}}."""
    res: dict[str, dict] = {s: {} for s in table.SECTIONS}
    for t, rows in strings.items():
        sec = "ui" if t == "ui" else "shipLog" if t.startswith("shiplog/") else "entry"
        res[sec].update(rows)
    return res


def patch_resources(s: dict, src_lang: str, data_dir: str, base: str, dest: str,
                    strings: dict) -> tuple[list[str], int]:
    """resources.assets: табліца слота target ← табліца арыгінала з нашым тэкстам.
    Вяртае (што зроблена, колькі перакладаў не знойдзена ў гульні)."""
    from ..unity.bundles import save
    src_folder, target = s["langs"][src_lang], s["target"]
    cont = container(data_dir)
    ids = {f: cont[table_path(f)] for f in (src_folder, target)}
    env = UnityPy.load(base)
    ta = tables(env, ids)
    tr = _section_strings(strings)
    new, n, seen = table.patch(ta[src_folder].m_Script, tr)
    got = table.read(new)
    bad = [(sec, k) for sec, kv in tr.items() for k, bel in kv.items()
           if k in got[sec] and got[sec][k][1].strip() != bel.replace("\r\n", "\n").replace("\r", "\n").strip()]
    if bad:
        raise SystemExit(f"пасля запісу не супадае: {bad[:3]}")
    ta[target].m_Script = new
    ta[target].save()
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    save(env, dest)
    missing = sum(1 for sec, kv in tr.items() for k in kv if (sec, k) not in seen)
    return [f"табліца {target}: {n} радкоў"], missing


def patch_scene_fonts(s: dict, base: str, dest: str) -> list[str]:
    """Сцэна з TextTranslation: у слоце мовы target масівы шрыфтоў (fonts.set:
    {поле: імя Font}) паказваюць на іншы шрыфт таго ж файла (sharedassets) — PPtr
    той жа даўжыні, файл правіцца на месцы."""
    f = s["fonts"]
    slot = f["slot"]
    env = UnityPy.load(base)
    data = bytearray(open(base, "rb").read())
    log = []
    for o in env.objects:
        if o.type.name != "MonoBehaviour":
            continue
        try:
            if o.read(check_read=False).m_Script.read().m_ClassName != "TextTranslation":
                continue
        except Exception:
            continue
        arrays = font_arrays(o.get_raw_data())
        for field, font_name in f["set"].items():
            off, fid, pid = arrays[field][slot]
            ext = o.assets_file.externals[fid - 1].path.replace("\\", "/").split("/")[-1]
            new_pid = _font_id(os.path.dirname(base), ext, font_name)
            if new_pid != pid:
                data[o.byte_start + off + 4:o.byte_start + off + 12] = new_pid.to_bytes(8, "little", signed=True)
                log.append(f"{field}[{slot}] → {font_name}")
    if not log:
        return []
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    with open(dest, "wb") as fh:
        fh.write(data)
    return log


_FONTS: dict[str, dict[str, int]] = {}


def _font_id(data_dir: str, file: str, font_name: str) -> int:
    path = Target(os.path.join(data_dir, name(file))).source()
    if path not in _FONTS:
        _FONTS[path] = {o.read().m_Name: o.path_id for o in UnityPy.load(path).objects
                        if o.type.name == "Font"}
    if font_name not in _FONTS[path]:
        raise SystemExit(f"у {file} няма шрыфта «{font_name}»")
    return _FONTS[path][font_name]


def apply(game_dir: str, payload: dict, out: str | None = None, log=print) -> dict:
    """Табліца мовы target і шрыфты яе слота ў сцэнах. out — папка для вынікаў, гульня не чапаецца."""
    s = payload["translation_xml"]
    data_dir = inside(game_dir, s["data_dir"])
    targets = {}
    for rel, path in _paths(game_dir, payload).items():
        if not os.path.exists(path):
            raise SystemExit(f"Няма файла гульні {rel} у {os.path.dirname(path)}")
        targets[rel] = Target(path)
    log(f"Тэкст (на месцы мовы {s['target']}) і шрыфты…")
    missing = 0
    for rel, target in targets.items():
        base = target.source() if out else target.base()
        dest = os.path.join(out, rel) if out else target.path
        if rel == "resources.assets":
            lines, missing = patch_resources(s, payload["source_lang"], data_dir, base, dest,
                                             payload["strings"])
        else:
            lines = patch_scene_fonts(s, base, dest)
        if not out:
            if not lines:
                shutil.copyfile(base, target.path)
            target.written()
        log(f"  {rel}: " + ("; ".join(lines) if lines else "без змен"))
    if missing:
        log(f"  не знойдзена ў гэтай версіі гульні радкоў: {missing}")
    return {"missing": missing}


def restore(game_dir: str, payload: dict, log=print):
    for rel, path in _paths(game_dir, payload).items():
        if os.path.exists(path) or os.path.exists(path + ".orig"):
            log(f"  {rel}: {Target(path).restore()}")


def installed(game_dir: str, payload: dict) -> bool:
    s = payload["translation_xml"]
    return Target(inside(game_dir, s["data_dir"], "resources.assets")).installed()
