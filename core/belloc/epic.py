"""Пошук гульняў у Windows па маніфестах Epic (*.item) і журнале Epic v2 (installations.jsonl).

Гульню пазнаём па CatalogNamespace: ён адзін на гульню, яе выданні і дадаткі і бачны ў
адкрытых даных крамы. У game.json і ў каталогу — "epic": {"namespace": "…", "slug": "…"},
slug — хвост адраса старонкі store.epicgames.com/p/<slug>.

Маніфест піша чужая праграма, таму ён для нас — даныя: бітыя файлы, адносныя шляхі і
дзіўныя ID прапускаюцца, а адрас запуску складаецца толькі з правераных ID.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys

from .install.paths import inside

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
SLUG_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")
MAX_MANIFEST = 1 << 20
MAX_JOURNAL = 16 << 20


def ids(x) -> dict | None:
    """{"namespace", "slug"} з game.json або каталога, калі яны правільныя, інакш None."""
    if not isinstance(x, dict) or not _id(x.get("namespace")):
        return None
    slug = x.get("slug")
    ok = isinstance(slug, str) and SLUG_RE.fullmatch(slug)
    return {"namespace": x["namespace"], "slug": slug if ok else None}


def _id(x) -> bool:
    return isinstance(x, str) and ID_RE.fullmatch(x) is not None


def data_dirs() -> list[str]:
    """Папкі даных лаўнчара Epic: з рэестра і звычайная."""
    if sys.platform != "win32":
        return []
    out = []
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Epic Games\EpicGamesLauncher") as k:
            out.append(str(winreg.QueryValueEx(k, "AppDataPath")[0]))
    except OSError:
        pass
    out.append(os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data"))
    return out


def journal_path() -> str | None:
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local:
        return os.path.join(local, "com.epicgames.eglv2", "installations.jsonl")
    return None


def installed() -> bool:
    """Ці ёсць на камп'ютары лаўнчар Epic."""
    path = journal_path()
    if path and os.path.isfile(path):
        return True
    return any(os.path.isdir(os.path.join(d, "Manifests")) for d in data_dirs())


def _game(namespace, item, app, folder, executable=None) -> dict | None:
    """Аднолькавая праверка для абодвух фарматаў. З файлаў Epic нічога не запускаем."""
    if not all(map(_id, (namespace, item, app))) or not isinstance(folder, str) or "\0" in folder:
        return None
    path = folder.replace("\\", "/")
    if not os.path.isabs(folder) or path.startswith("//") or ".." in path.split("/"):
        return None
    if os.name == "nt" and not re.match(r"^[A-Za-z]:/", path):
        return None
    if not os.path.isdir(folder):
        return None
    if executable is not None:
        if not isinstance(executable, str) or ".." in executable.replace("\\", "/").split("/"):
            return None
        try:
            if not os.path.isfile(inside(folder, executable.replace("\\", "/"), strict=True)):
                return None
        except (SystemExit, ValueError, OSError):
            return None
    return {"namespace": namespace, "item": item, "app": app, "dir": os.path.normpath(folder)}


def _journal() -> list[dict]:
    """Змены запісваюцца ў канец. Выдаленне можа змяшчаць толькі installationId і deleted."""
    path = journal_path()
    if not path:
        return []
    latest = {}
    try:
        with open(path, "rb") as stream:
            raw = stream.read(MAX_JOURNAL + 1)
        if len(raw) > MAX_JOURNAL:
            return []
        header, *records = raw.decode("utf-8-sig").split("\n")
        meta = json.loads(header)
        if not isinstance(meta, dict) or type(meta.get("version")) is not int or meta["version"] != 1:
            return []
        for line in records:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not _id(row.get("installationId")):
                return []
            latest[row["installationId"]] = row
    except (OSError, ValueError, RecursionError):
        return []  # У абарваным канцы магло быць выдаленне.
    games = []
    for row in latest.values():
        if row.get("platform") != "Windows" or row.get("complete") is not True or row.get("deleted", False) is not False:
            continue
        game = _game(row.get("namespace"), row.get("itemId"), row.get("artifactId"),
                     row.get("dir"), row.get("launchExecutable"))
        if game:
            games.append(game)
    return games


def _read(path: str) -> dict | None:
    """Гульня з маніфеста або None: не гульня, дадатак, недастаўленая ці бітая."""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_MANIFEST + 1)
        m = json.loads(raw.decode("utf-8-sig")) if len(raw) <= MAX_MANIFEST else None
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(m, dict) or m.get("bIsIncompleteInstall") is True:
        return None
    app, main, folder = m.get("AppName"), m.get("MainGameAppName"), m.get("InstallLocation")
    if main and main != app:
        return None                         # дадатак: ляжыць у папцы асноўнай гульні
    return _game(m.get("CatalogNamespace"), m.get("CatalogItemId"), app, folder)


def installed_apps() -> dict[str, list[dict]]:
    """Усталяваныя гульні Epic: {namespace: [{"dir", "app", "item", "namespace"}]}."""
    games = _journal()
    for folder in data_dirs():
        for path in sorted(glob.glob(os.path.join(glob.escape(folder), "Manifests", "*.item"))):
            if game := _read(path):
                games.append(game)
    out, seen = {}, set()
    for game in games:
        key = os.path.normcase(game["dir"])
        if key not in seen:
            seen.add(key)
            out.setdefault(game["namespace"], []).append(game)
    return out


def find_game(namespace: str | None) -> str | None:
    """Папка гульні па namespace або None."""
    found = installed_apps().get(namespace) if namespace else None
    return found[0]["dir"] if found else None


def launch_url(game: dict) -> str | None:
    """Адрас, па якім лаўнчар Epic запускае гульню."""
    parts = [game.get(k) for k in ("namespace", "item", "app")]
    if not all(map(_id, parts)):
        return None
    return f"com.epicgames.launcher://apps/{'%3A'.join(parts)}?action=launch&silent=true"


def page_url(slug: str | None) -> str | None:
    """Старонка гульні ў краме Epic."""
    return f"https://store.epicgames.com/p/{slug}" if isinstance(slug, str) and SLUG_RE.fullmatch(slug) else None
