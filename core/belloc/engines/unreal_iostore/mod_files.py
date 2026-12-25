# SPDX-License-Identifier: GPL-3.0-or-later
"""Усталёўка трох файлаў IoStore з праверкай таго, каму яны належаць."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from ...install.paths import inside
from ...install.target import sha256

GAME = "PUKEY_GODDESS_SHOT_TRICK"
PAKS = (GAME, "Content", "Paks")
STEM = "DGR_BE_P"
FILES = tuple(STEM + ext for ext in (".pak", ".ucas", ".utoc"))
MARK = STEM + ".bel"
GENERATIONS = ("current", "pending")


def mod_dir(root):
    return Path(inside(str(root), *PAKS, "~mods"))


def paths(folder):
    return {name: Path(inside(str(folder), name)) for name in FILES}


def hashes(files):
    return {name: sha256(str(path)) for name, path in files.items() if path.exists()}


def mark_at(folder):
    return Path(inside(str(folder), MARK))


def is_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def generations(mark):
    return [mark[name] for name in GENERATIONS if name in mark]


def read_mark(folder):
    try:
        with mark_at(folder).open(encoding="utf-8") as f:
            mark = json.load(f)
    except FileNotFoundError:
        return {}
    if (not isinstance(mark, dict) or not mark.keys() & set(GENERATIONS)
            or not mark.keys() <= {*GENERATIONS, "source"} or not is_hash(mark.get("source", "0" * 64))):
        raise ValueError("Некарэктная метка ўсталёўкі " + MARK)
    for generation in generations(mark):
        if (not isinstance(generation, dict) or not generation.keys() <= set(FILES)
                or not all(map(is_hash, generation.values()))):
            raise ValueError("Некарэктныя кантрольныя сумы ў " + MARK)
    return mark


def owned(folder):
    mark = read_mark(folder)
    current = hashes(paths(folder))
    for name, digest in current.items():
        check_hash(mark, name, digest)
    return mark, current


def check_hash(mark, name, digest):
    if not any(values.get(name) == digest for values in generations(mark)):
        raise ValueError("Ужо існуе чужы або зменены мод DGR_BE_P. "
                         "Выдаліце яго сваім усталёўшчыкам або адсуньце з ~mods.")


def write_mark(folder, mark):
    path = mark_at(folder)
    if not mark:
        path.unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(dir=folder, prefix=".dgr-", suffix=".tmp", delete=False,
                                     mode="w", encoding="utf-8", newline="\n") as f:
        staged = Path(f.name)
        json.dump(mark, f)
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


@contextmanager
def lock(root):
    """Блакіроўка здымаецца і пры аварыйным спыненні працэсу."""
    path = Path(inside(str(root), ".belloc-dgr.lock"))
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            try:
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise ValueError("Пераклад ужо ўсталёўваецца або выдаляецца") from exc
        else:
            import fcntl
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Пераклад ужо ўсталёўваецца або выдаляецца") from exc
        yield


def install(folder, stage, backup, source):
    """source — хэш .utoc гульні, з якога сабраны мод."""
    existing, previous = owned(folder)
    incoming = hashes(paths(stage))
    if incoming.keys() != set(FILES):
        raise ValueError("Зборка IoStore няпоўная")
    backup.mkdir()
    targets = paths(folder)
    for name in previous:
        shutil.copyfile(targets[name], backup / name)
    # Метка дазваляе паўтарыць ці выдаліць усталёўку, нават калі працэс спынілі паміж файламі.
    write_mark(folder, {"current": previous, "pending": incoming})
    moved = []
    try:
        for name in FILES:
            os.replace(stage / name, targets[name])
            moved.append(name)
        write_mark(folder, {"current": incoming, "source": source})
    except BaseException:
        rollback_errors = []
        for name in moved:
            try:
                if name in previous:
                    os.replace(backup / name, targets[name])
                else:
                    targets[name].unlink(missing_ok=True)
            except OSError as exc:
                rollback_errors.append(str(exc))
        if rollback_errors:
            raise ValueError("Адкат няпоўны. Зачыніце гульню і паўтарыце: " +
                             " | ".join(rollback_errors)) from None
        write_mark(folder, existing)
        raise


def installed(folder, toc):
    """Ці стаіць наш мод і ці сабраны ён з цяперашніх файлаў гульні (toc — яе .utoc)."""
    try:
        mark = read_mark(folder)
        saved = mark.get("current", {})
        return ("pending" not in mark and saved.keys() == set(FILES) and hashes(paths(folder)) == saved
                and mark.get("source") == sha256(str(toc)))
    except (OSError, ValueError, SystemExit):
        return False


def restore(folder):
    mark = read_mark(folder)
    failures, verified = [], []
    for name, path in paths(folder).items():
        if not path.exists():
            continue
        try:
            digest = sha256(str(path))
        except FileNotFoundError:
            continue
        except OSError as exc:
            failures.append(str(exc))
            continue
        check_hash(mark, name, digest)
        verified.append(path)
    for path in verified:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            failures.append(str(exc))
    if failures:
        raise ValueError("Частка файлаў занятая. Зачыніце гульню і паўтарыце: " +
                         " | ".join(failures))
    write_mark(folder, {})
