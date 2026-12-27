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
import re
import shutil
import tempfile

from ...install.target import sha256

TMP = ".bel-tmp"
JOURNAL = ".bel-journal"
VERIFY = "Праверце цэласнасць файлаў гульні ў краме і паўтарыце."
GAME, OURS, DAMAGED, CHANGED = "game", "ours", "damaged", "changed"


def check_pair(pair, message=VERIFY):
    """Пашкоджанне можна выправіць з копіі, але нельга змешваць яе з абнаўленнем крамы."""
    changed = []
    for t in pair:
        if os.path.exists(t.path) and not os.path.isfile(t.path):
            raise SystemExit(message)
        damaged = t.damaged()
        if (damaged or os.path.exists(t.mark)) and not t.has_backup():
            raise SystemExit(message)
        changed.append(not damaged and t.replaced())
    if any(changed) and not all(changed):
        raise SystemExit(message)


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
        original = None
        if target is not overlay:
            source = target.source()
            if source == target.orig and not target.has_backup() or source == target.path and target.damaged():
                raise SystemExit("Northlight: няма спраўнай копіі арыгінала. " + VERIFY)
            original = sha256(source)
        plan[_name(target)] = {
            "orig": original,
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


def _restore_original(target, plan):
    _put(target.orig, target.path)
    if sha256(target.path) != plan[_name(target)]["orig"]:
        raise OSError("Northlight: адноўлены файл не супадае з копіяй")


def remove(files, journal, overlay=None, pairs=1, message=VERIFY):
    """Вярнуць арыгіналы. Копіі і меткі сціраюцца толькі тады, калі ўсе файлы ўжо на месцы."""
    messages = []
    for i in range(0, 2 * pairs, 2):
        check_pair(files[i:i + 2], message)
    targets, plan = _plan(files, overlay)
    with transaction(targets, journal, plan):
        for target in files:
            if target.damaged() or target.installed():
                _restore_original(target, plan)
                messages.append("вернуты арыгінал")
            elif os.path.exists(target.orig):
                messages.append("файл змяніўся пасля ўсталёўкі і пакінуты як ёсць")
    recover(files, journal, overlay, pairs)
    return messages


def _participants(files, overlay, pairs, plan):
    """Стары журнал можа ахопліваць толькі частку цяперашніх груп.
    Шляхі бяром выключна з адаптара. Асобны індэкс і overlay таксама непадзельныя.
    """
    groups = [files[i:i + 2] for i in range(0, 2 * pairs, 2)]
    extra = [*files[2 * pairs:], *([overlay] if overlay else [])]
    allowed = {_name(t) for t in [*files, *([overlay] if overlay else [])]}
    if not isinstance(plan, dict) or not plan or not plan.keys() <= allowed:
        raise SystemExit("Northlight: невядомы склад журнала. " + VERIFY)
    for group in [*groups, extra]:
        present = [_name(t) in plan for t in group]
        if any(present) and not all(present):
            raise SystemExit("Northlight: няпоўная група файлаў у журнале. " + VERIFY)
    for name, row in plan.items():
        if not isinstance(row, dict) or row.keys() != {"orig", "old", "new"}:
            raise SystemExit("Northlight: пашкоджаны запіс журнала. " + VERIFY)
        if (row["orig"] is None) != bool(overlay and name == _name(overlay)) or any(
                h is not None and (not isinstance(h, str) or not re.fullmatch("[0-9a-f]{64}", h))
                for h in row.values()):
            raise SystemExit("Northlight: няправільны адбітак у журнале. " + VERIFY)
    count = sum(_name(group[0]) in plan for group in groups)
    return ([t for t in files if _name(t) in plan],
            overlay if overlay and _name(overlay) in plan else None, count)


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
    try:
        with open(journal, encoding="utf-8") as f:
            plan = json.load(f)
        files, overlay, pairs = _participants(files, overlay, pairs, plan)
        found = [(t, *_whose(t, plan)) for t in files]
        for i in range(0, 2 * pairs, 2):
            pair = {whose for _, _, whose in found[i:i + 2]}
            if CHANGED in pair and len(pair) > 1:
                raise SystemExit("Northlight: крама абнавіла толькі частку файлаў пары. " + VERIFY)
        for target, _, whose in found:
            if whose in (OURS, DAMAGED) and not (target.has_backup()
                                                 and sha256(target.orig) == plan[_name(target)]["orig"]):
                raise SystemExit("Northlight: няма копіі арыгінала. " + VERIFY)
        # Спачатку вярнуць і праверыць усе пашкоджаныя файлы. Пры абрыве журнал
        # і копіі застануцца, а вернутыя файлы наступны раз пазнаюцца як GAME.
        for target, _, whose in found:
            if whose == DAMAGED:
                _restore_original(target, plan)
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
    """Змест файла адносна аперацыі, запісанай у журнале."""
    if target.damaged():
        return None, DAMAGED
    digest, known = sha256(target.path), plan[_name(target)]
    if digest == known["orig"]:
        return digest, GAME
    return digest, OURS if digest in (known["old"], known["new"]) else CHANGED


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
