"""Шматмоўны Localization.csv гульні 7 Days to Die.

Гульня выкарыстоўвае адзін CSV у Data/Config. Мяняем толькі english, арыгінал
і іншыя мовы застаюцца ў гульца. У payload няма шляхоў для запісу.
"""
from __future__ import annotations

import codecs
import csv
import hashlib
import io
import json
import os
import re
import tempfile
from pathlib import Path

from ... import tables
from ...install.paths import inside
from ...install.target import Target

NAME = "seven-days-csv"
SECTION = "seven_days_csv"
TABLE = "strings"
FILE = ("Data", "Config", "Localization.csv")
VERIFY = "Праверце цэласнасць файлаў гульні ў Steam."
PYINSTALLER = ["--exclude-module", "UnityPy", "--exclude-module", "cv2", "--exclude-module", "spylls",
               "--exclude-module", "fontTools", "--exclude-module", "PIL", "--exclude-module", "numpy"]


def check_path(p):
    return os.path.join(*FILE)


def _target(root):
    path = Path(inside(root, *FILE))
    if not path.parent.resolve().is_relative_to(Path(root).resolve()):
        raise SystemExit("7 Days to Die: папка з тэкстам па-за гульнёй.")
    t = Target(str(path))
    for f in (t.path, t.orig, t.mark):
        if os.path.islink(f) or (os.path.exists(f) and not os.path.isfile(f)):
            raise SystemExit("7 Days to Die: нечаканы тып файла ў Data/Config.")
    return t


def _check_pair(t):
    """Асобны стары .orig без меткі можа належаць іншай праграме."""
    orig, mark = Path(t.orig), Path(t.mark)
    if mark.exists() != orig.exists():
        raise ValueError("няпоўная пара .orig і .bel. Праверце рэзервовую копію")
    if mark.exists() and not re.fullmatch("[0-9a-f]{64}", mark.read_text(encoding="ascii").strip()):
        raise ValueError("няправільная метка .bel")


def _read(raw):
    text = raw.decode("utf-8-sig")
    eol = "\r\n" if text.partition("\n")[0].endswith("\r") else "\n"
    rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    if len(rows) < 2:
        raise ValueError("пустая табліца")
    header = rows[0]
    if len(set(header)) != len(header) or not {"Key", "english", "NoTranslate"} <= set(header):
        raise ValueError("невядомы загаловак Localization.csv")
    key, en, skip = map(header.index, ("Key", "english", "NoTranslate"))
    index, seen = {}, set()
    for n, row in enumerate(rows[1:], 2):
        if len(row) != len(header) or not row[key].strip() or row[key] in seen:
            raise ValueError(f"пашкоджаны радок або паўтор ключа ў радку {n}")
        seen.add(row[key])
        if row[skip].strip().lower() in ("", "false", "0") and row[en]:
            index[row[key]] = row
    return rows, index, en, eol


def _encode(raw, rows, eol):
    buf = io.StringIO(newline="")
    csv.writer(buf, lineterminator=eol).writerows(rows)
    text = buf.getvalue()
    if not raw.endswith(b"\n"):
        text = text.removesuffix(eol)
    return (codecs.BOM_UTF8 if raw.startswith(codecs.BOM_UTF8) else b"") + text.encode("utf-8")


def extract(loc, out=None):
    try:
        t = _target(loc.game_dir)
        _check_pair(t)
        rows, index, en, _ = _read(Path(t.source()).read_bytes())
        folder = Path(out or loc.source)
        folder.mkdir(parents=True, exist_ok=True)
        ru = rows[0].index("russian") if "russian" in rows[0] else None
        for name, col in (("en", en), ("ru", ru)):
            data = {k: row[col] for k, row in index.items()} if col is not None else {}
            with (folder / f"{name}.json").open("w", encoding="utf-8", newline="\n") as f:
                json.dump({TABLE: data}, f, ensure_ascii=False, indent=1)
        with (folder / "meta.json").open("w", encoding="utf-8", newline="\n") as f:
            json.dump({"steam_buildid": loc.steam_buildid(), "source": "game"}, f)
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"7 Days to Die: {exc}. {VERIFY}") from exc


def payload(loc):
    hashes = {r["key"]: r["src_hash"] for r in tables.load_repo(loc)[TABLE] if r["bel"]}
    return {SECTION: {}, "src_hash": {TABLE: hashes}}


def _render(raw, p):
    rows, index, en, eol = _read(raw)
    words = p["strings"][TABLE]
    hashes = p["src_hash"][TABLE]
    done = 0
    for key, value in words.items():
        row = index.get(key)
        if row is None or hashes.get(key) != tables.src_hash(row[en]):
            continue
        if not isinstance(value, str) or not value or any(c in value for c in "\0\r\n"):
            raise ValueError("недапушчальны тэкст у перакладзе")
        row[en] = value
        done += 1
    if not done:
        raise ValueError("ніводны радок не супаў. Выдаліце асобны пераклад, калі ён усталяваны")
    return _encode(raw, rows, eol), rows, {"strings": done, "stale": len(words) - done}


def _snapshot(t):
    """Заўважыць замену файла Steam падчас падрыхтоўкі перакладу."""
    result = {}
    for name in (t.path, t.orig, t.mark):
        path = Path(name)
        if path.exists():
            s = path.stat()
            result[path] = (s.st_ino, s.st_size, s.st_mtime_ns)
    return result


def _commit(t, before, changes, expected=None):
    """Запіс адной табліцы і яе службовых файлаў з адкатам пры памылцы."""
    undo = []
    with tempfile.TemporaryDirectory(dir=next(iter(changes)).parent, prefix=".belloc-") as tmp:
        for dest, data in changes.items():
            if data is not None:
                staged = Path(tmp, dest.name)
                staged.write_bytes(data)
                if staged.read_bytes() != data:
                    raise ValueError("не супала кантрольнае чытанне " + dest.name)
        if expected is not None:
            staged = Path(tmp, FILE[-1])
            if _read(staged.read_bytes())[0] != expected:
                raise ValueError("не супала кантрольнае чытанне CSV")
        if _snapshot(t) != before:
            raise ValueError("файлы змяніліся падчас падрыхтоўкі. Паўтарыце аперацыю")
        try:
            for dest, data in changes.items():
                old = Path(tmp, "old-" + dest.name)
                if dest.exists():
                    old.write_bytes(dest.read_bytes())
                if data is None:
                    dest.unlink(missing_ok=True)
                else:
                    os.replace(Path(tmp, dest.name), dest)
                undo.append((dest, old))
        except OSError:
            for dest, old in reversed(undo):
                if old.exists():
                    os.replace(old, dest)
                else:
                    dest.unlink(missing_ok=True)
            raise


def apply(game_dir, p, out=None, log=print):
    try:
        t = _target(game_dir)
        dest = _target(out) if out else t
        before = _snapshot(dest)
        _check_pair(t)
        if out and Path(dest.path).resolve() == Path(t.path).resolve():
            raise ValueError("папка для праверкі супадае з гульнёй")
        raw = Path(t.source()).read_bytes()
        result, expected, stats = _render(raw, p)
        file = Path(dest.path)
        file.parent.mkdir(parents=True, exist_ok=True)
        changes = {file: result}
        if not out:
            changes = {Path(t.orig): raw, file: result, Path(t.mark): hashlib.sha256(result).hexdigest().encode("ascii")}
        _commit(dest, before, changes, expected)
        log(f"7 Days to Die: заменена {stats['strings']}, прапушчана {stats['stale']}.")
        return stats
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as exc:
        raise SystemExit(f"7 Days to Die: {exc}. {VERIFY}") from exc


def installed(game_dir, p):
    try:
        t = _target(game_dir)
        return os.path.isfile(t.orig) and t.ours()
    except (OSError, ValueError):
        return False


def restore(game_dir, p, log=print):
    try:
        t = _target(game_dir)
        before = _snapshot(t)
        _check_pair(t)
        changes = {}
        if Path(t.orig).exists() and not Path(t.path).exists():
            raise ValueError("файл знік, рэзервовая копія захаваная")
        if t.installed():
            raw = Path(t.orig).read_bytes()
            _read(raw)
            changes[Path(t.path)] = raw
        if os.path.exists(t.orig) or os.path.exists(t.mark):
            changes.update({Path(t.mark): None, Path(t.orig): None})
            _commit(t, before, changes)
        log("7 Days to Die: пераклад выдалены.")
    except (OSError, ValueError, csv.Error) as exc:
        raise SystemExit(f"7 Days to Die: {exc}. {VERIFY}") from exc
