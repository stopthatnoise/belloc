# SPDX-License-Identifier: GPL-3.0-or-later
"""Запіс групы файлаў Northlight: адкат пасля збою і аднаўленне пасля абрыву.

Кожны файл пішацца побач і падмяняецца адной аперацыяй, таму ў гульні ён заўсёды цэлы:
арыгінал, наш стары вынік або наш новы. Перад першай зменай у журнал кладуцца хэшы
таго, што мы збіраемся запісаць. Калі працэс абарваўся (адключэнне святла, зняты
працэс), журнал застаецца, і recover() па хэшах адрознівае наш файл ад файла,
які тым часам абнавіла крама.
"""
from contextlib import contextmanager, suppress
import filecmp
import json
import os
import shutil
import tempfile

from ...install.target import sha256

TMP = ".bel-tmp"
JOURNAL = ".bel-journal"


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


def journal_path(pair):
    """Журнал адзін на ўсю групу і ляжыць побач з першым файлам тэкставай пары."""
    return pair[0].path + JOURNAL


def _sync(path):
    with open(path, "r+b") as f:
        os.fsync(f.fileno())


def _remove(*names):
    for name in names:
        if os.path.exists(name):
            os.remove(name)


def _put(src, path):
    """Падмяніць файл цалкам: чытач бачыць або стары змест, або новы."""
    tmp = path + TMP
    try:
        shutil.copyfile(src, tmp)
        _sync(tmp)
        os.replace(tmp, path)
    finally:
        _remove(tmp)


def _put_text(text, path):
    tmp = path + TMP
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        _remove(tmp)


@contextmanager
def transaction(targets, journal=None, plan=None):
    """Адкаціць збой запісу: файлы і службовыя меткі разам.

    journal — дзе трымаць журнал, пакуль ідзе запіс; plan — {імя файла: хэш новага зместу}.
    """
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
            if journal:
                _put_text(json.dumps(plan or {}), journal)
            yield
        except Exception as exc:
            failed = []
            for game, orig, mark in snapshot:
                if _put_back(*game):
                    failed += [f[0] for f in (orig, mark) if not _put_back(*f)]
                else:
                    failed.append(game[0])
                    if not journal:
                        # без журнала арыгіналам лічыцца .orig без .bel
                        _put_back(mark[0], None, False)
            if failed:
                # журнал застаецца: па ім recover() разбярэцца з файламі, якія не вярнуліся
                names = ", ".join(map(os.path.basename, failed))
                raise OSError(f"Не ўсе файлы вернутыя: {names}. Закрыйце гульню і паўтарыце") from exc
            _forget(journal)
            raise
        _forget(journal)


def _forget(journal):
    """Прыбраць журнал. Калі не выйшла, не страшна: recover() убачыць, што ўсё на месцы."""
    if journal:
        with suppress(OSError):
            _remove(journal)


def _put_back(path, backup, exists):
    """Вярнуць адзін файл; False — не атрымалася, і ён не такі, як быў."""
    try:
        if exists:
            _put(backup, path)
        else:
            _remove(path)
    except OSError:
        try:
            return exists and filecmp.cmp(backup, path, shallow=False)
        except OSError:
            return False
    return True


def publish(staged, files, journal, overlay=None):
    """Паставіць гатовыя файлы ў гульню. overlay — наш дадатковы файл без арыгінала."""
    targets = [*files, *([overlay] if overlay else [])]
    hashes = [sha256(src) for src in staged]
    plan = {os.path.basename(t.path): digest for t, digest in zip(targets, hashes, strict=True)}
    with transaction(targets, journal, plan):
        for target in files:
            target.base()
            _sync(target.orig)
        for src, target, digest in zip(staged, targets, hashes, strict=True):
            _put(src, target.path)
            _put_text(digest, target.mark)


def give_back(target):
    """Target.restore(), але файл гульні падмяняецца цалкам."""
    if not target.installed():
        return target.restore()
    _put(target.orig, target.path)
    _remove(target.mark, target.orig)
    return "вернуты арыгінал"


def recover(files, journal, overlay=None):
    """Разабраць сляды абарванай усталёўкі або выдалення.

    files — файлы гульні, якія мы замяняем; апошні з іх спасылаецца на overlay. Пасля
    аднаўлення кожны або наш (з .orig і .bel), або файл гульні без нашых слядоў.
    """
    if not os.path.exists(journal):
        with suppress(OSError):
            _remove(journal + TMP)      # абрыў да першай змены: у гульні ўсё як было
        return
    if not all(os.path.exists(t.path) for t in files):
        return          # файл гульні знік: спачатку праверка цэласнасці, журнал пачакае
    try:
        with open(journal, encoding="utf-8") as f:
            plan = json.load(f)
        for target in files:
            digest = sha256(target.path)
            if os.path.exists(target.orig) and digest == plan.get(os.path.basename(target.path)):
                _put_text(digest, target.mark)
            elif not target.ours():
                # яшчэ не заменены, ужо вернуты або абноўлены крамай: сам файл і ёсць арыгінал
                _remove(target.orig, target.mark)
        if overlay:
            _recover_overlay(overlay, plan, os.path.exists(files[-1].mark))
        for target in [*files, *([overlay] if overlay else [])]:
            _remove(target.path + TMP, target.orig + ".tmp", target.mark + TMP)
        _remove(journal + TMP, journal)
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Northlight: не ўдалося вярнуць файлы пасля абарванай усталёўкі. {exc}") from exc


def _recover_overlay(overlay, plan, wanted):
    """Чужы файл на гэтым месцы не чапаем: свой пазнаём толькі па хэшы."""
    if not os.path.exists(overlay.path):
        _remove(overlay.mark)
        return
    digest = sha256(overlay.path)
    if digest == plan.get(os.path.basename(overlay.path)):
        _put_text(digest, overlay.mark)
    if overlay.ours() and not wanted:
        _remove(overlay.path, overlay.mark)
