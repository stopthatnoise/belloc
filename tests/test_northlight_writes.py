"""Абрыў запісу Northlight на кожнай файлавай аперацыі: пасля яго ўсё аднаўляецца само."""
import os
import shutil
import tempfile
import unittest
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from belloc.engines.northlight import writes
from belloc.install.target import Target


class Killed(BaseException):
    """Працэс зняты: ні адкату, ні прыбірання за сабой."""


@contextmanager
def killed_at(step, root):
    """Абарваць працу перад аперацыяй нумар step у папцы root.

    Копія абрываецца напалову запісанай. Пасля абрыву «мёртвы» працэс файлы не чапае, хоць
    блокі finally у Python яшчэ выконваюцца. Калі аперацый меней за step, абрыву няма.
    """
    real = {name: getattr(os, name) for name in ("replace", "remove", "unlink")}
    copy, root = shutil.copyfile, os.path.realpath(root)
    count, dead = 0, False

    def tick(path):
        """True — выканаць, False — працэс ужо мёртвы."""
        nonlocal count, dead
        if not os.path.realpath(path).startswith(root + os.sep):
            return True
        if dead:
            return False
        count += 1
        if count > step:
            dead = True
            raise Killed
        return True

    def replace(src, dst, **kwargs):
        if tick(dst):
            real["replace"](src, dst, **kwargs)

    def remover(name):
        def remove(path, **kwargs):
            if tick(path):
                real[name](path, **kwargs)
        return remove

    def copyfile(src, dst, **kwargs):
        try:
            alive = tick(dst)
        except Killed:
            data = Path(src).read_bytes()
            Path(dst).write_bytes(data[:len(data) // 2])
            raise
        return copy(src, dst, **kwargs) if alive else dst

    with patch.object(os, "replace", replace), patch.object(os, "remove", remover("remove")), \
            patch.object(os, "unlink", remover("unlink")), patch.object(shutil, "copyfile", copyfile):
        yield


def every_step(prepare, action):
    """Абарваць action на кожным кроку па чарзе; prepare кожны раз дае свежую папку."""
    for step in range(200):
        root = prepare()
        try:
            with killed_at(step, root), redirect_stdout(StringIO()):
                action(root)
        except Killed:
            yield step, root
        else:
            return
    raise AssertionError("занадта шмат крокаў: абрыў не спыняецца")


NAMES = ("text.toc", "text.blob", "generic.toc")
OVERLAY = "belloc.blob"


class InterruptedWrites(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name)
        fsync = patch.object(os, "fsync")       # абрыў тут мадэлюецца на аперацыях, дыск не патрэбны
        fsync.start()
        self.addCleanup(fsync.stop)
        self.count = 0

    def game(self, root, version):
        for name in NAMES:
            (root / name).write_bytes(f"game {version} {name}".encode())

    def fresh(self):
        self.count += 1
        root = self.temp / str(self.count)
        root.mkdir()
        self.game(root, 1)
        return root

    def files(self, root):
        return [Target(str(root / name)) for name in NAMES], Target(str(root / OVERLAY))

    def recover(self, root):
        files, overlay = self.files(root)
        writes.recover(files, writes.journal_path(files), overlay)

    def install(self, root, translation="new"):
        self.recover(root)
        files, overlay = self.files(root)
        with tempfile.TemporaryDirectory() as temp:
            staged = []
            for target in [*files, overlay]:
                source = target.path if target is overlay else target.source()
                name = Path(target.path).name
                data = name.encode() if target is overlay else Path(source).read_bytes()
                staged.append(Path(temp) / name)
                staged[-1].write_bytes(translation.encode() + b" " + data)
            writes.publish(staged, files, writes.journal_path(files), overlay)

    def installed_old(self):
        root = self.fresh()
        self.install(root, "old")
        return root

    def remove(self, root):
        self.recover(root)
        files, overlay = self.files(root)
        with writes.transaction([*files, overlay], writes.journal_path(files)):
            for target in files:
                writes.give_back(target)
            if overlay.ours():
                os.remove(overlay.path)
            if os.path.exists(overlay.mark):
                os.remove(overlay.mark)

    def check_clean(self, root, version):
        self.assertEqual(sorted(p.name for p in root.iterdir()), sorted(NAMES))
        for name in NAMES:
            self.assertEqual((root / name).read_bytes(), f"game {version} {name}".encode())

    def check_recovered(self, root, version):
        """Кожны файл або наш з правільным арыгіналам, або нечапаны файл гульні."""
        files, overlay = self.files(root)
        for target in files:
            original = f"game {version} {Path(target.path).name}".encode()
            if os.path.exists(target.mark):
                self.assertTrue(target.ours())
                self.assertEqual(Path(target.orig).read_bytes(), original)
            else:
                self.assertFalse(os.path.exists(target.orig))
                self.assertEqual(Path(target.path).read_bytes(), original)
        self.assertEqual(os.path.exists(overlay.path), os.path.exists(overlay.mark))
        if os.path.exists(overlay.path):
            self.assertTrue(overlay.ours())
            self.assertTrue(os.path.exists(files[-1].mark))
        self.assertEqual([p.name for p in root.iterdir() if "tmp" in p.name or "journal" in p.name], [])

    def crash_everywhere(self, prepare, action):
        # што зрабіла крама паміж абрывам і наступным запускам лаўнчара
        for event, version in (("nothing", 1), ("verified", 1), ("updated", 2)):
            steps = 0
            for step, root in every_step(prepare, action):
                steps += 1
                with self.subTest(event=event, step=step):
                    for target in self.files(root)[0]:
                        # недапісаных файлаў у гульні не бывае
                        self.assertRegex(Path(target.path).read_bytes(), rb"^(?:(?:old|new) )?game 1 \S+$")
                    if event != "nothing":
                        self.game(root, version)
                    started = os.path.exists(writes.journal_path(self.files(root)[0]))
                    self.recover(root)
                    if started:         # без журнала ў гульні яшчэ нічога не мянялася
                        self.check_recovered(root, version)
                    with redirect_stdout(StringIO()):
                        self.install(root)
                    files, overlay = self.files(root)
                    self.assertTrue(all(t.ours() and os.path.exists(t.orig) for t in files) and overlay.ours())
                    self.check_recovered(root, version)
                    self.remove(root)
                    self.check_clean(root, version)
            self.assertGreater(steps, 8)

    def test_first_install(self):
        self.crash_everywhere(self.fresh, self.install)

    def test_reinstall(self):
        self.crash_everywhere(self.installed_old, self.install)

    def test_remove(self):
        self.crash_everywhere(self.installed_old, self.remove)

    def test_crash_during_recovery(self):
        """Абрыў самога аднаўлення: наступнае даводзіць справу да канца."""
        def interrupted():
            root = self.fresh()
            try:
                with killed_at(12, root):     # другі файл ужо наш, але яшчэ без меткі
                    self.install(root)
            except Killed:
                return root
            raise AssertionError("усталёўка не абарвалася")

        steps = 0
        for step, root in every_step(interrupted, self.recover):
            steps += 1
            with self.subTest(step=step):
                self.recover(root)
                self.check_recovered(root, 1)
        self.assertGreater(steps, 1)

    def test_locked_file_keeps_journal_for_recovery(self):
        """Гульня трымае файл, і адкат не даходзіць да канца: журнал застаецца для recover()."""
        root = self.fresh()
        files, overlay = self.files(root)
        replace, replaced = os.replace, set()

        def locked(src, dst, **kwargs):
            if dst == overlay.path or (dst == files[0].path and dst in replaced):
                raise PermissionError("synthetic lock")
            replaced.add(dst)
            replace(src, dst, **kwargs)

        with patch.object(os, "replace", locked), self.assertRaisesRegex(OSError, "Не ўсе файлы вернутыя"):
            self.install(root)
        self.assertTrue(os.path.exists(writes.journal_path(files)))
        self.recover(root)
        self.check_recovered(root, 1)
        self.remove(root)
        self.check_clean(root, 1)

    def test_foreign_overlay_is_left_alone(self):
        root = self.fresh()
        files, overlay = self.files(root)
        Path(writes.journal_path(files)).write_text('{"belloc.blob": "%s"}' % ("0" * 64), encoding="utf-8")
        Path(overlay.path).write_bytes(b"foreign")
        self.recover(root)
        self.assertEqual(Path(overlay.path).read_bytes(), b"foreign")

    def test_missing_game_file_waits_for_verification(self):
        root = self.installed_old()
        files, _ = self.files(root)
        journal = Path(writes.journal_path(files))
        journal.write_text("{}", encoding="utf-8")
        Path(files[1].path).unlink()
        self.recover(root)
        self.assertTrue(journal.exists() and os.path.exists(files[1].orig))


if __name__ == "__main__":
    unittest.main()
