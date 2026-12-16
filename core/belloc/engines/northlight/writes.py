# SPDX-License-Identifier: GPL-3.0-or-later
"""Здымкі стану і адкат групы файлаў Northlight."""
from contextlib import contextmanager
import filecmp
import os
import shutil
import tempfile


def file_state(targets):
    snapshot = {}
    for target in targets:
        for path in (target.path, target.orig, target.mark):
            try:
                info = os.stat(path)
                snapshot[path] = info.st_size, info.st_mtime_ns
            except FileNotFoundError:
                snapshot[path] = None
    return snapshot


@contextmanager
def transaction(targets):
    """Адкаціць збой запісу: файлы і службовыя меткі разам."""
    with tempfile.TemporaryDirectory(prefix="belloc-northlight-rollback-") as temp:
        snapshot = []
        for i, target in enumerate(targets):
            files = []
            for j, path in enumerate((target.path, target.orig, target.mark)):
                backup = os.path.join(temp, f"{i}-{j}")
                exists = os.path.exists(path)
                if exists:
                    shutil.copyfile(path, backup)
                files.append((path, backup, exists))
            snapshot.append(files)
        try:
            yield
        except Exception as exc:
            failed = []
            for game, orig, mark in snapshot:
                if _put_back(*game):
                    failed += [f[0] for f in (orig, mark) if not _put_back(*f)]
                else:
                    # файл гульні сапсаваны: .orig без .bel застаецца для recover()
                    failed.append(game[0])
                    _put_back(mark[0], None, False)
            if failed:
                names = ", ".join(map(os.path.basename, failed))
                raise OSError(f"Не ўсе файлы вернутыя: {names}. Закрыйце гульню і паўтарыце") from exc
            raise


def _put_back(path, backup, exists):
    """Вярнуць адзін файл; False — не атрымалася, і ён не такі, як быў."""
    try:
        if exists:
            shutil.copyfile(backup, path)
        elif os.path.exists(path):
            os.remove(path)
    except OSError:
        try:
            return exists and filecmp.cmp(backup, path, shallow=False)
        except OSError:
            return False
    return True


def recover(pair, graphics=()):
    """Прыбраць сляды абарванай усталёўкі: .orig без .bel або blob заставак без .bel."""
    try:
        for group in (pair, graphics[:1]):
            kept = [t for t in group if os.path.exists(t.orig)]
            if all(os.path.exists(t.mark) for t in kept):
                continue
            for target in kept:
                shutil.copyfile(target.orig, target.path)
            for target in kept:
                if os.path.exists(target.mark):
                    os.remove(target.mark)
            for target in kept:
                os.remove(target.orig)
        if graphics:
            toc, overlay = graphics
            # blob пішацца апошнім, таму з меткай TOC і без сваёй ён дакладна наш
            if os.path.exists(toc.mark) and os.path.exists(overlay.path) and not os.path.exists(overlay.mark):
                os.remove(overlay.path)
    except OSError as exc:
        raise SystemExit(f"Northlight: не ўдалося вярнуць файлы пасля абарванай усталёўкі. {exc}") from exc
