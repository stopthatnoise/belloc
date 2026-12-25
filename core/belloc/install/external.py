"""Знешні пераклад для лаўнчара. З ZIP аўтара бярэм адзін гатовы мод Unreal.

Шлях у архіве і ў гульні аднолькавы, зададзены ў падпісаным каталогу.
Пры абнаўленні і выдаленні звяраем файл з меткай папярэдняй усталёўкі.
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import zipfile

from . import paths, state
from .target import sha256

NAME = "external-pak"
CONFLICT = "Мод або метка belloc не адпавядае ўсталёўцы. Лаўнчар пакіне файлы без змен. Праверце папку гульні."
MOD = re.compile(r"[\w-]+/Content/Paks/~mods/[\w.-]+\.pak")
HASH = re.compile(r"[0-9a-f]{64}")


def valid(e: dict, limit: int) -> bool:
    probe, pkg = e.get("probe"), e.get("package")
    if not isinstance(probe, dict) or not isinstance(pkg, dict):
        return False
    if not all(isinstance(e.get(k), str) and e[k] for k in ("name", "version", "exe", "language_name", "credits")):
        return False
    if not all(isinstance(obj.get("sha256"), str) and HASH.fullmatch(obj["sha256"]) for obj in (probe, pkg)):
        return False
    return bool(isinstance(probe.get("mod"), str) and MOD.fullmatch(probe["mod"])
                and type(pkg.get("size")) is int
                and 0 < pkg["size"] <= limit and isinstance(pkg.get("url"), str)
                and pkg["url"].split("?")[0].lower().endswith(".zip")
                and re.fullmatch(r"[\w.-]+\.exe", e["exe"], re.I))


def _under(root: str, *parts: str) -> str:
    path = root
    for part in parts:
        path = paths.inside(path, paths.name(part))
        if os.path.islink(path) or os.path.isjunction(path):
            raise SystemExit("Сімвальная спасылка ў шляху мода або меткі.")
    return path


def _parts(e: dict) -> list[str]:
    mod = e["probe"]["mod"]
    if not MOD.fullmatch(mod):
        raise SystemExit("Недапушчальны шлях знешняга мода.")
    return mod.split("/")


def fits(root: str, e: dict) -> bool:
    """У It Takes Two exe ляжыць на тры ўзроўні глыбей за корань гульні."""
    try:
        parts = _parts(e)
        return (os.path.isdir(_under(root, *parts[:3]))
                and os.path.isfile(_under(root, parts[0], "Binaries", "Win64", e["exe"])))
    except SystemExit:
        return False


def status(root: str, gid: str, e: dict) -> tuple[str, dict | None]:
    try:
        dest = _under(root, *_parts(e))
        mark_path = _under(root, state.MARK)
        if not os.path.lexists(mark_path):
            return ("conflict" if os.path.lexists(dest) else "none"), None
        if not os.path.isfile(mark_path):
            return "conflict", None
        mark = state.read(root)
        if (isinstance(mark, dict) and mark.get("game_id") == gid and mark.get("engine") == NAME
                and mark.get("mod") == e["probe"]["mod"] and mark.get("by") == "launcher"
                and isinstance(mark.get("version"), str) and HASH.fullmatch(str(mark.get("mod_sha256")))):
            if not os.path.lexists(dest):
                return "wiped", mark
            if os.path.isfile(dest) and sha256(dest) == mark["mod_sha256"]:
                return "installed", mark
    except (OSError, SystemExit):
        pass
    return "conflict", None


def _unpack(archive: str, probe: dict, dest: str, limit: int, max_files: int):
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        if len(infos) > max_files or sum(i.file_size for i in infos) > limit:
            raise SystemExit("Архіў мода завялікі пасля распакоўкі.")
        files = [i for i in infos if i.filename == probe["mod"]]
        if len(files) != 1:
            raise SystemExit("У архіве няма патрэбнага мода або яго імя паўтараецца.")
        info = files[0]
        if (info.orig_filename != info.filename or info.flag_bits & 1 or not info.file_size
                or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
            raise SystemExit("Недапушчальны запіс мода ў архіве.")
        with z.open(info) as src, open(dest, "xb") as out:
            while chunk := src.read(1 << 20):
                out.write(chunk)
    if sha256(dest) != probe["sha256"]:
        raise SystemExit("Кантрольная сума мода не супадае з каталогам.")


def install(root: str, gid: str, e: dict, archive: str, limit: int, max_files: int):
    if not fits(root, e):
        raise SystemExit("Не знойдзены файлы гульні. Праверце папку гульні.")
    probe = e["probe"]
    dest = _under(root, *_parts(e))
    mark = state.marker(root, {"game_id": gid, "engine": NAME, "version": e["version"],
                               "steam_appid": e.get("stores", {}).get("steam")}, "launcher")
    mark.update(mod=probe["mod"], mod_sha256=probe["sha256"])
    with tempfile.TemporaryDirectory(dir=root, prefix=".belloc-") as tmp:
        staged = paths.inside(tmp, "mod")
        try:
            _unpack(archive, probe, staged, limit, max_files)
        except (zipfile.BadZipFile, NotImplementedError) as err:
            raise SystemExit("Не ўдалося прачытаць ZIP з модам.") from err
        with open(state.path(tmp), "w", encoding="utf-8", newline="\n") as f:
            json.dump(mark, f, ensure_ascii=False, indent=1)
        current, _ = status(root, gid, e)
        if current == "conflict":
            raise SystemExit(CONFLICT)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        backup = paths.inside(tmp, "previous")
        if current == "installed":
            os.replace(dest, backup)
        try:
            os.replace(staged, dest)
            os.replace(state.path(tmp), state.path(root))
        except OSError:
            if current == "installed":
                os.replace(backup, dest)
            elif not os.path.exists(staged):
                os.remove(dest)
            raise


def remove(root: str, gid: str, e: dict):
    current, _ = status(root, gid, e)
    if current == "conflict":
        raise SystemExit(CONFLICT)
    if current == "installed":
        os.remove(_under(root, *_parts(e)))
    state.remove(root)
