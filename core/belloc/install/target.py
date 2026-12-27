"""Файл гульні, які мы перапісваем: <файл>.orig і <файл>.bel побач.

  .orig — арыгінал; ЗАЎСЁДЫ бярэцца за аснову, таму ўсталёўку можна паўтараць
          колькі заўгодна, а restore вяртае ўсё як было;
  .bel  — SHA-256 таго, што мы запісалі. Калі файл у гульні ўжо іншы (Steam абнавіў
          гульню або праверыў цэласнасць), .orig састарэў: за аснову бярэцца бягучы
          файл, інакш патч адкаціў бы абнаўленне. Выключэнне — файла няма, ён пусты або
          з адных нулёў: гэта пашкоджанне, і арыгінал бярэцца з .orig.

Новы файл збіраецца побач (.bel-tmp) і падмяняе стары адной аперацыяй, таму абрыў
усталёўкі ці выдалення ў любым месцы не губляе арыгінал: іх можна проста паўтарыць.

Рэжым праверкі (`out`): аснова чытаецца без пабочных эфектаў (source), вынік
пішацца ў іншае месца, гульня не чапаецца.

AppendTarget — для вялікіх архіваў, у якія мы дапісваем: без .orig, з памерам
арыгінала ў .bel; калі трэба перапісаць кавалак унутры (шрыфт на старым месцы), яго
арыгінальныя байты — у <файл>.parts.
"""
from __future__ import annotations

import contextlib
import filecmp
import gc
import hashlib
import json
import os
import shutil
import time

RETRIES = 6
TMP = ".bel-tmp"               # тое ж імя прыбірае журнал northlight/writes.py


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _retry(action, *args):
    """Замена або выдаленне файла, які хтосьці трымае адкрытым: антывірус або мы самі
    (UnityPy трымае файл, пакуль жывы яго env, — таму gc)."""
    for attempt in range(RETRIES):
        try:
            return action(*args)
        except PermissionError:
            if attempt == RETRIES - 1:
                raise
            gc.collect()
            time.sleep(0.1 * attempt)


def _replace(src: str, dst: str):
    try:
        _retry(os.replace, src, dst)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(src)
        raise


def _copy(src: str, dst: str):
    """Копія ў dst адной заменай: файл там заўсёды цэлы — або стары, або новы."""
    tmp = dst + TMP
    try:
        shutil.copyfile(src, tmp)
        _sync(tmp)
    except OSError:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise
    _replace(tmp, dst)


def _sync(path: str):
    with open(path, "r+b") as f:
        os.fsync(f.fileno())


def _remove(*paths: str):
    for p in paths:
        if os.path.exists(p):
            _retry(os.remove, p)


def _blank(path: str) -> bool:
    """Файла няма, ён пусты або з адных нулёў (так псуецца запіс пры адключэнні святла)."""
    if not os.path.exists(path):
        return True
    with open(path, "rb") as f:
        return not any(chunk.strip(b"\0") for chunk in iter(lambda: f.read(1 << 20), b""))


class Target:
    def __init__(self, path: str):
        self.path, self.orig, self.mark = path, path + ".orig", path + ".bel"
        self.tmp = path + TMP

    def _hashes(self) -> list[str]:
        with open(self.mark) as f:
            return f.read().split()

    def ours(self) -> bool:
        """Ці ляжыць у гульні менавіта наш вынік."""
        if not (os.path.exists(self.mark) and os.path.exists(self.path)):
            return False
        return sha256(self.path) in self._hashes()

    def replaced(self) -> bool:
        """У гульні ўжо не наш файл (абнаўленне, праверка цэласнасці): .orig састарэў."""
        return os.path.exists(self.mark) and not self.ours()

    def installed(self) -> bool:
        return os.path.exists(self.orig) and not self.replaced()

    def damaged(self) -> bool:
        """Файла няма, ён пусты або запоўнены нулямі."""
        return _blank(self.path)

    def has_backup(self) -> bool:
        """Копія існуе і не пустая. Калі ёсць журнал, адбітак звяраецца асобна."""
        return not _blank(self.orig)

    def _keep(self) -> bool:
        """Ці трэба браць .orig: ён сапраўдны або ад файла гульні нічога не засталося."""
        return self.installed() or os.path.exists(self.orig) and self.damaged()

    def source(self) -> str:
        """Арыгінал для чытання, нічога не мяняючы: .orig, калі ён сапраўдны, інакш файл гульні."""
        return self.orig if self._keep() else self.path

    def base(self) -> str:
        """Арыгінал для патча ў гульні: сапраўдны .orig або свежая копія бягучага файла."""
        if self._keep():
            return self.orig
        if os.path.exists(self.orig):
            if filecmp.cmp(self.orig, self.path, shallow=False):
                return self.orig         # абарваная ўсталёўка: копія ўжо роўная файлу гульні
            print("файл гульні абноўлены — стары .orig адкінуты:", os.path.basename(self.path))
        if not os.path.exists(self.mark):
            # пустая метка: пакуль наш файл не на месцы, арыгінал — сам файл гульні
            self._write_mark()
        _copy(self.path, self.orig)
        return self.orig

    def commit(self):
        """Гатовы self.tmp → файл гульні. Хэш новага файла трапляе ў .bel да замены, побач
        са старым: калі працэс абарвецца, і стары, і новы файл пазнаюцца як нашы, а
        арыгінал — не, і .orig не згубіцца."""
        _sync(self.tmp)
        new = sha256(self.tmp)
        old = sha256(self.path) if os.path.exists(self.mark) and os.path.exists(self.path) else None
        self._write_mark(*([old] if old and old in self._hashes() else []), new)
        _replace(self.tmp, self.path)
        self._write_mark(new)

    def _write_mark(self, *hashes: str):
        tmp = self.mark + TMP
        with open(tmp, "w") as f:
            f.write("\n".join(hashes))
            f.flush()
            os.fsync(f.fileno())
        _replace(tmp, self.mark)

    def written(self):
        """Файл ужо запісаны на месцы (без put і commit)."""
        self._write_mark(sha256(self.path))

    def restore(self) -> str:
        if self.installed():
            _copy(self.orig, self.path)
            state = "вернуты арыгінал"
        elif not os.path.exists(self.orig):
            state = "пераклад не ўсталяваны"
        elif self.damaged():
            _copy(self.orig, self.path)
            state = "файл быў пашкоджаны, вернуты арыгінал з копіі; праверце цэласнасць файлаў гульні ў краме"
        elif filecmp.cmp(self.orig, self.path, shallow=False):
            state = "у гульні ўжо арыгінал"
        else:
            # абнаўленне ад пашкоджання не адрозніць, а стары .orig адкаціў бы абнаўленне
            state = ("файл змяніўся пасля ўсталёўкі (звычайна гэта абнаўленне гульні) і пакінуты як ёсць; "
                     "калі гульня працуе з памылкамі, праверце цэласнасць файлаў у краме")
        # .bel — апошнім: .orig без .bel лічыцца сапраўдным арыгіналам
        # .orig.tmp — так капіяваў .orig belloc да версіі з .bel-tmp
        _remove(self.tmp, self.orig + TMP, self.orig + ".tmp", self.mark + TMP, self.orig, self.mark)
        return state


class AppendTarget:
    """Вялікі файл, у які мы дапісваем у канец (архіў гульні на сотні МБ): поўнай копіі
    .orig няма. У .bel — JSON: `size` (памер арыгінала), `end` (памер з нашым хвастом),
    `tail` (SHA-256 апошніх ≤ 1 МБ хваста), `parts` — кавалкі, перапісаныя на месцы:
    [зрух, даўжыня, SHA-256 нашых байт]; іх арыгінальныя байты — у .parts, па чарзе.
    Паўторная ўсталёўка і restore вяртаюць .parts на месца і абразаюць файл да `size`.
    Калі памер, хвост або кавалкі не тыя — Steam падмяніў файл, і бягучы файл і ёсць
    арыгінал."""

    TAIL = 1 << 20

    def __init__(self, path: str):
        self.path, self.mark, self.parts = path, path + ".bel", path + ".parts"

    def _mark(self) -> dict | None:
        if not os.path.exists(self.mark):
            return None
        try:
            with open(self.mark, encoding="utf-8") as f:
                m = json.load(f)
            return m if {"size", "end", "tail"} <= set(m) else {}
        except (ValueError, OSError):
            return {}

    def _sha(self, start: int, end: int) -> str:
        with open(self.path, "rb") as f:
            f.seek(start)
            return hashlib.sha256(f.read(end - start)).hexdigest()

    def _tail(self, size: int, end: int) -> str:
        return self._sha(max(size, end - self.TAIL), end)

    def ours(self) -> bool:
        m = self._mark()
        if not m or not os.path.exists(self.path) or os.path.getsize(self.path) != m["end"]:
            return False
        if self._tail(m["size"], m["end"]) != m["tail"]:
            return False
        parts = m.get("parts", [])
        if parts and (not os.path.exists(self.parts) or os.path.getsize(self.parts) != sum(n for _, n, _ in parts)):
            return False
        return all(self._sha(off, off + n) == h for off, n, h in parts)

    def replaced(self) -> bool:
        return os.path.exists(self.mark) and not self.ours()

    def installed(self) -> bool:
        return self.ours()

    def source(self) -> str:
        """Чытаць можна з самога файла: арыгінальныя байты на месцы, наш хвост — пасля іх
        (апроч кавалкаў, перапісаных на месцы: гл. originals, original)."""
        return self.path

    def size(self) -> int:
        """Памер арыгінала."""
        return self._mark()["size"] if self.ours() else os.path.getsize(self.path)

    def originals(self) -> list[tuple[int, bytes]]:
        """Арыгінальныя байты кавалкаў, якія наш патч перапісаў на месцы: [(зрух, байты)]."""
        parts = self._mark().get("parts", []) if self.ours() else []
        out = []
        if not parts:
            return out
        with open(self.parts, "rb") as f:
            for off, n, _ in parts:
                out.append((off, f.read(n)))
        return out

    def original(self, offset: int, n: int) -> bytes:
        """n байт арыгінала з offset — нават калі там ужо наш кавалак."""
        with open(self.path, "rb") as f:
            f.seek(offset)
            data = bytearray(f.read(n))
        for off, part in self.originals():
            lo, hi = max(off, offset), min(off + len(part), offset + n)
            if lo < hi:
                data[lo - offset:hi - offset] = part[lo - off:hi - off]
        return bytes(data)

    def _put_back(self, path: str):
        with open(path, "r+b") as f:
            for off, part in self.originals():
                f.seek(off)
                f.write(part)

    def _drop(self):
        for p in (self.mark, self.parts):
            if os.path.exists(p):
                os.remove(p)

    def base(self) -> int:
        """Вярнуць файлу арыгінал (кавалкі і памер) перад новай усталёўкай; вынік — памер."""
        if self.ours():
            size = self._mark()["size"]
            self._put_back(self.path)
            with open(self.path, "r+b") as f:
                f.truncate(size)
        elif os.path.exists(self.mark):
            print("файл абноўлены Steam — старая метка адкінута:", os.path.basename(self.path))
        self._drop()
        return os.path.getsize(self.path)

    def keep(self, parts: list[tuple[int, int]]):
        """Перад запісам на месцы: арыгінальныя байты кавалкаў [(зрух, даўжыня)] — у .parts."""
        with open(self.path, "rb") as src, open(self.parts, "wb") as f:
            for off, n in parts:
                src.seek(off)
                f.write(src.read(n))

    def written(self, size: int, parts: list[tuple[int, int]] = ()):
        end = os.path.getsize(self.path)
        mark = {"size": size, "end": end, "tail": self._tail(size, end)}
        if parts:
            mark["parts"] = [[off, n, self._sha(off, off + n)] for off, n in parts]
        with open(self.mark, "w", encoding="utf-8", newline="\n") as f:
            json.dump(mark, f)

    def restore(self) -> str:
        if self.ours():
            size = self._mark()["size"]
            self._put_back(self.path)
            with open(self.path, "r+b") as f:
                f.truncate(size)
            state = "вернуты арыгінал"
        elif os.path.exists(self.mark):
            state = "у гульні ўжо арыгінал (Steam абнавіў файл)"
        else:
            state = "пераклад не ўсталяваны"
        self._drop()
        return state


def append_to(target: AppendTarget, out_dir: str | None, blobs: list[bytes],
              name: str | None = None, patches: list[tuple[int, bytes]] = ()) -> tuple[str, list[int]]:
    """Дапісаць blobs у канец арыгінала, а patches ([(зрух, байты)] унутры арыгінала)
    запісаць на месца: у гульні (з .bel і .parts) або, з out_dir, у копію ў іншай папцы.
    Вынік — шлях і зрух кожнага blob."""
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        dst = os.path.join(out_dir, name or os.path.basename(target.path))
        size = left = target.size()
        with open(target.source(), "rb") as src, open(dst, "wb") as f:
            while left:
                chunk = src.read(min(left, 1 << 24))
                if not chunk:
                    raise SystemExit(f"{target.path}: файл карацейшы за {size} байт")
                f.write(chunk)
                left -= len(chunk)
        target._put_back(dst)
    else:
        dst, size = target.path, target.base()
    parts = [(off, len(data)) for off, data in patches]
    if any(off < 0 or off + n > size for off, n in parts):
        raise SystemExit(f"{target.path}: кавалак па-за арыгіналам")
    if parts and not out_dir:
        target.keep(parts)
    offsets, pos = [], size
    with open(dst, "r+b") as f:
        for off, data in patches:
            f.seek(off)
            f.write(data)
        f.seek(size)
        for blob in blobs:
            offsets.append(pos)
            f.write(blob)
            pos += len(blob)
    if not out_dir:
        target.written(size, parts)
    return dst, offsets


def write_to(target: Target, out_dir: str | None, write, name: str | None = None) -> str:
    """Запісаць файл: у гульню (з .orig і .bel) або, з out_dir, у іншую папку.

    write(base, dst) — чытае арыгінал base і піша вынік у dst.
    """
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        dst = os.path.join(out_dir, name or os.path.basename(target.path))
        write(target.source(), dst)
        return dst
    kept = target._keep()
    base = target.orig if kept else target.base()
    try:
        write(base, target.tmp)
        target.commit()
    except (Exception, SystemExit):              # SystemExit — так рухавікі кажуць пра чужы фармат
        with contextlib.suppress(OSError):
            _remove(target.tmp)
            if not kept and not target.ours():       # файл гульні не крануты
                _remove(target.orig, target.mark)
        raise
    return target.path
