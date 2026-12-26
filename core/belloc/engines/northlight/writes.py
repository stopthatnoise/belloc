# SPDX-License-Identifier: GPL-3.0-or-later
"""Запіс групы файлаў Northlight: адкат пасля збою і аднаўленне пасля абрыву.

Кожны файл пішацца побач і падмяняецца адной аперацыяй, таму ў гульні ён заўсёды цэлы:
арыгінал, наш стары вынік або наш новы. Перад першай зменай хэшы ўсіх трох кладуцца
ў журнал. Калі працэс абарваўся (адключэнне святла, зняты працэс), журнал застаецца,
і recover() па хэшах адрознівае наш файл ад файла, які тым часам абнавіла крама.
Пакуль журнал на месцы, пераклад не лічыцца ўсталяваным.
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
VERIFY = "Праверце цэласнасць файлаў гульні ў краме і паўтарыце."
GAME, OURS = "game", "ours"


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


def _name(target):
    return os.path.basename(target.path)


def journal_path(pair):
    """Журнал адзін на ўсю групу і ляжыць побач з першым файлам тэкставай пары."""
    return pair[0].path + JOURNAL


def unfinished(pair):
    """Усталёўка або выдаленне абарваліся: частка файлаў можа быць ад іншай версіі."""
    return os.path.exists(journal_path(pair))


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

    journal і plan — куды і што запісаць у журнал перад зменамі. Пасля поспеху журнал
    прыбірае той, хто яго завёў; пасля поўнага адкату — transaction().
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


def _plan(files, overlay, staged=()):
    """{імя файла: хэшы арыгінала, нашага цяперашняга выніку і таго, што запішам}."""
    targets = [*files, *([overlay] if overlay else [])]
    new = [sha256(src) for src in staged] or [None] * len(targets)
    plan = {}
    for target, digest in zip(targets, new, strict=True):
        plan[_name(target)] = {
            "orig": None if target is overlay else sha256(target.source()),
            "old": sha256(target.path) if target.ours() else None,
            "new": digest,
        }
    return targets, plan


def publish(staged, files, journal, overlay=None):
    """Паставіць гатовыя файлы ў гульню. overlay — наш дадатковы файл без арыгінала."""
    targets, plan = _plan(files, overlay, staged)
    with transaction(targets, journal, plan):
        for target in files:
            target.base()
            _sync(target.orig)
        for src, target in zip(staged, targets, strict=True):
            _put(src, target.path)
            _put_text(plan[_name(target)]["new"], target.mark)
    _forget(journal)


def remove(files, journal, overlay=None, pairs=1):
    """Вярнуць арыгіналы. Копіі і меткі сціраюцца толькі тады, калі ўсе файлы ўжо на месцы."""
    messages = []
    targets, plan = _plan(files, overlay)
    with transaction(targets, journal, plan):
        for target in files:
            if target.installed():
                _put(target.orig, target.path)
                messages.append("вернуты арыгінал")
            elif os.path.exists(target.orig):
                messages.append("у гульні ўжо арыгінал (крама абнавіла файл)")
    recover(files, journal, overlay, pairs)
    return messages


def recover(files, journal, overlay=None, pairs=1):
    """Разабраць сляды абарванай усталёўкі або выдалення.

    files — файлы гульні, якія мы замяняем: першыя 2 × pairs — пары, што мяняюцца толькі
    разам (першая — тэкставая), апошні спасылаецца на overlay. Пасля аднаўлення кожны
    або наш (з .orig і .bel), або файл гульні без нашых слядоў. Спачатку ўсё правяраецца,
    потым мяняецца: пры сумневе файлы застаюцца як ёсць.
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
        found = [(t, *_whose(t, plan)) for t in files]
        for i in range(0, 2 * pairs, 2):
            pair = {whose for _, _, whose in found[i:i + 2]}
            if None in pair and OURS in pair:
                raise SystemExit("Northlight: крама абнавіла толькі частку файлаў пары. " + VERIFY)
        for target, _, whose in found:
            if whose == OURS and not (os.path.exists(target.orig)
                                      and sha256(target.orig) == plan[_name(target)]["orig"]):
                raise SystemExit("Northlight: няма копіі арыгінала. " + VERIFY)
        for target, digest, whose in found:
            if whose == OURS:
                _put_text(digest, target.mark)
            else:
                # яшчэ не заменены, ужо вернуты або абноўлены крамай: сам файл і ёсць арыгінал
                _remove(target.orig, target.mark)
        if overlay:
            _recover_overlay(overlay, plan, os.path.exists(files[-1].mark))
        for target in [*files, *([overlay] if overlay else [])]:
            _remove(target.path + TMP, target.orig + TMP, target.orig + ".tmp", target.mark + TMP)
        _remove(journal + TMP, journal)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise SystemExit(f"Northlight: не ўдалося вярнуць файлы пасля абарванай усталёўкі. {exc}") from exc


def _whose(target, plan):
    """(хэш файла, чый ён): арыгінал гульні, наш вынік або None — такога мы не бачылі."""
    digest, known = sha256(target.path), plan[_name(target)]
    if digest == known["orig"]:
        return digest, GAME
    return digest, OURS if digest in (known["old"], known["new"]) else None


def _recover_overlay(overlay, plan, wanted):
    """Чужы файл на гэтым месцы не чапаем: свой пазнаём толькі па хэшы."""
    if not os.path.exists(overlay.path):
        _remove(overlay.mark)
        return
    digest, whose = _whose(overlay, plan)
    if whose != OURS:
        return
    if wanted:
        _put_text(digest, overlay.mark)
    else:
        _remove(overlay.path, overlay.mark)
