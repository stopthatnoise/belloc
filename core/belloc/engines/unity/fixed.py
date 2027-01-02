# SPDX-License-Identifier: GPL-3.0-or-later
"""Unity для пэўнай зборкі Steam. Арыгіналы, журнал і адкат усяго набору файлаў."""

import json
import os
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ...install.paths import inside
from ...install.target import TMP, Target, sha256
from ..northlight import writes

ERRORS = (OSError, ValueError, KeyError, IndexError, TypeError, struct.error, OverflowError)
VERIFY = "Закрыйце гульню і праверце цэласнасць файлаў у Steam."


@dataclass(frozen=True)
class FixedBuild:
    title: str
    build: int
    data: str
    original: dict
    standalone: dict
    switch: str
    menu: str
    stage: Callable

    def targets(self, root):
        files = []
        for name in self.original:
            path = Path(inside(root, self.data, *name.split("/")))
            if not path.parent.resolve().is_relative_to(Path(root).resolve()):
                raise ValueError("шлях па-за гульнёй")
            t = Target(str(path))
            paths = [t.path, t.orig, t.mark, t.tmp, t.orig + TMP, t.orig + ".tmp", t.mark + TMP]
            if not files:
                paths.extend((writes.journal_path([t]), writes.journal_path([t]) + TMP))
            for item in paths:
                if os.path.islink(item) or (
                    os.path.exists(item) and (not os.path.isfile(item) or os.stat(item).st_nlink > 1)
                ):
                    raise ValueError("замест файла знойдзена спасылка або папка")
            files.append(t)
        return files

    def _recover(self, files):
        journal = writes.journal_path(files)
        if os.path.exists(journal):
            plan = json.loads(Path(journal).read_bytes())
            expected = {Path(k).name: v for k, v in self.original.items()}
            if (
                not isinstance(plan, dict)
                or plan.keys() != expected.keys()
                or not all(isinstance(plan[n], dict) and plan[n].get("orig") == h for n, h in expected.items())
            ):
                raise ValueError("пашкоджаны журнал аперацыі")
            for t, h in zip(files, self.original.values(), strict=True):
                if os.path.exists(t.orig) and sha256(t.orig) != h:
                    raise ValueError("пашкоджана рэзервовая копія")
            writes.recover(files, journal, pairs=0)
        return journal

    def _check_original(self, name, source):
        actual = sha256(source) if source.is_file() else None
        if name in self.standalone and actual == self.standalone[name]:
            raise SystemExit(self.switch)
        if actual != self.original[name]:
            raise ValueError(f"{name} — патрэбны арыгінал са Steam, зборка {self.build}")

    def sources(self, files):
        sources = {}
        for (name, h), t in zip(self.original.items(), files, strict=True):
            if os.path.exists(t.orig):
                if not os.path.exists(t.mark) or sha256(t.orig) != h:
                    raise ValueError(f"{name} — чужая або пашкоджаная копія .orig")
            elif os.path.exists(t.mark):
                raise ValueError(f"{name} — страчана копія .orig")
            if os.path.exists(t.mark) and not re.fullmatch(
                rb"[0-9a-f]{64}(?:\r?\n[0-9a-f]{64})?\r?\n?", Path(t.mark).read_bytes()
            ):
                raise ValueError(f"{name} — пашкоджана метка .bel")
            source = Path(t.source())
            self._check_original(name, source)
            sources[name] = source
        return sources

    def apply(self, game_dir, p, out=None, log=print):
        try:
            files = self.targets(game_dir)
            if out:
                dest = self.targets(out)
                if writes.unfinished(files) or any(
                    Path(a.path).resolve() == Path(b.path).resolve() for a, b in zip(files, dest, strict=True)
                ):
                    raise ValueError("праверце журнал або выберыце іншую выходную папку")
            else:
                dest = files
                journal = self._recover(files)
            before = writes.file_state(files + dest)
            sources = self.sources(files)
            with tempfile.TemporaryDirectory(prefix="belloc-unity-") as tmp:
                staged, count = self.stage(sources, p, Path(tmp))
                if writes.file_state(self.targets(game_dir) + self.targets(out or game_dir)) != before:
                    raise ValueError("падчас зборкі файлы змяніліся. Паўтарыце ўсталёўку")
                if out:
                    with writes.transaction(dest):
                        for src, target in zip(staged, dest, strict=True):
                            Path(target.path).parent.mkdir(parents=True, exist_ok=True)
                            writes._put(src, target.path)
                else:
                    writes.publish(staged, files, journal)
            log(f"{self.title}: запісана {count} радкоў. Выберыце {self.menu}.")
            return {"strings": count, "stale": 0}
        except ERRORS as exc:
            raise SystemExit(f"{self.title}: {exc}. {VERIFY}") from exc

    def installed(self, game_dir, p):
        try:
            files = self.targets(game_dir)
            return not writes.unfinished(files) and all(
                t.ours() and os.path.exists(t.orig) and sha256(t.orig) == h
                for t, h in zip(files, self.original.values(), strict=True)
            )
        except ERRORS:
            return False

    def restore(self, game_dir, p, log=print):
        try:
            files = self.targets(game_dir)
            journal = self._recover(files)
            if not any(os.path.exists(t.mark) for t in files):
                # Без метак belloc нельга паабяцаць, што гульня ўжо з арыгіналамі.
                for name, t in zip(self.original, files, strict=True):
                    self._check_original(name, Path(t.path))
                log(f"{self.title}: пераклад belloc не ўсталяваны.")
                return
            self.sources(files)
            writes.remove(files, journal, pairs=0)
            log(f"{self.title}: арыгіналы адноўленыя.")
        except ERRORS as exc:
            raise SystemExit(f"{self.title}: {exc}. {VERIFY}") from exc
