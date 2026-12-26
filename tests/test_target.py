""".orig і .bel файлаў гульні (core/belloc/install/target.py).

    python -X utf8 -m unittest discover -s tests
"""
import contextlib
import io
import itertools
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "core"))

from belloc.install import target as target_mod  # noqa: E402
from belloc.install.target import Target, write_to  # noqa: E402


def put(path, data):
    with open(path, "wb") as f:
        f.write(data)


def get(path):
    with open(path, "rb") as f:
        return f.read()


def upper(base, dst):
    put(dst, get(base).upper())


class TargetTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.path = os.path.join(self.tmp, "data.bundle")
        put(self.path, b"original")
        self.t = Target(self.path)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_install_twice_and_restore(self):
        write_to(self.t, None, upper)
        write_to(self.t, None, upper)                 # паўтор бярэ .orig, а не наш файл
        self.assertEqual(get(self.path), b"ORIGINAL")
        self.assertTrue(self.t.installed())
        self.assertEqual(self.t.restore(), "вернуты арыгінал")
        self.assertEqual(get(self.path), b"original")
        self.assertFalse(os.path.exists(self.t.orig) or os.path.exists(self.t.mark))

    def test_steam_update(self):
        write_to(self.t, None, upper)
        put(self.path, b"updated")                    # Steam абнавіў гульню
        self.assertFalse(self.t.installed())
        write_to(self.t, None, upper)                 # аснова — новы файл, стары .orig адкінуты
        self.assertEqual(get(self.path), b"UPDATED")
        self.assertEqual(get(self.t.orig), b"updated")

    def test_steam_verify_then_restore(self):
        write_to(self.t, None, upper)
        put(self.path, b"original")                   # «праверка цэласнасці» вярнула арыгінал
        self.assertEqual(self.t.restore(), "у гульні ўжо арыгінал")
        self.assertEqual(get(self.path), b"original")

    def test_restore_keeps_foreign_tmp(self):
        """<файл>.tmp побач — не наш: restore яго не чапае, нават без перакладу."""
        put(self.path + ".tmp", b"foreign")
        self.t.restore()
        write_to(self.t, None, upper)
        self.t.restore()
        self.assertEqual(get(self.path + ".tmp"), b"foreign")

    def test_retry_after_abort_is_not_update(self):
        self.t.base()                                 # абрыў адразу пасля копіі арыгінала
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            write_to(self.t, None, upper)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(get(self.path), b"ORIGINAL")

    def test_out_does_not_touch_game(self):
        out = os.path.join(self.tmp, "out")
        dst = write_to(self.t, out, upper)
        self.assertEqual(get(dst), b"ORIGINAL")
        self.assertEqual(get(self.path), b"original")
        self.assertFalse(os.path.exists(self.t.orig) or os.path.exists(self.t.mark))


class Abort(BaseException):
    """Працэс спынены: ніякі except Exception яго не ловіць, прыбіраць няма каму."""


class InterruptedTest(unittest.TestCase):
    """Пасля абрыву ў любым месцы арыгінал не губляецца, а паўтор і выдаленне працуюць."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        self.path = os.path.join(self.tmp, "data.bundle")
        self.t = Target(self.path)

    def fresh(self, state):
        for f in os.listdir(self.tmp):
            os.remove(os.path.join(self.tmp, f))
        put(self.path, b"original")
        if state != "clean":
            write_to(self.t, None, lambda base, dst: put(dst, b"bel 1"))
        if state == "updated":
            put(self.path, b"updated")
        return b"updated" if state == "updated" else b"original"

    def aborted(self, action, stop):
        """Спыніць action перад аперацыяй з файламі нумар stop; False — ён паспеў скончыцца."""
        left = [stop]

        def step(real):
            def call(*args):
                if not left[0]:
                    raise Abort
                left[0] -= 1
                return real(*args)
            return call

        with mock.patch.object(target_mod.os, "replace", step(os.replace)), \
                mock.patch.object(target_mod.os, "remove", step(os.remove)):
            try:
                action()
            except Abort:
                return True
        return False

    def check(self, state, action):
        for after in ("restore", "install"):
            stop = 0
            while True:
                original = self.fresh(state)
                if not self.aborted(action, stop):
                    break
                with self.subTest(state=state, stop=stop, after=after):
                    self.assertIn(get(self.path), (original, b"bel 1", b"bel 2"))
                    self.assertEqual(get(self.t.source()), original)
                    if after == "install":
                        write_to(self.t, None, lambda base, dst: put(dst, get(base) + b" bel"))
                        self.assertEqual(get(self.path), original + b" bel")
                        self.assertTrue(self.t.ours())
                    self.t.restore()
                    self.assertEqual(get(self.path), original)
                    self.assertEqual(os.listdir(self.tmp), ["data.bundle"])
                stop += 1
            self.assertGreater(stop, 1)

    def test_install(self):
        for state in ("clean", "installed", "updated"):
            self.check(state, lambda: write_to(self.t, None, lambda base, dst: put(dst, b"bel 2")))

    def test_restore(self):
        for state in ("installed", "updated"):
            self.check(state, self.t.restore)

    def test_failed_build_changes_nothing(self):
        def broken(base, dst):
            put(dst, b"half")
            raise error("новы фармат")

        for state, error in itertools.product(("clean", "installed", "updated"), (ValueError, SystemExit)):
            with self.subTest(state=state, error=error):
                original = self.fresh(state)
                before = get(self.path)
                with self.assertRaises(error):
                    write_to(self.t, None, broken)
                self.assertEqual(get(self.path), before)
                self.assertEqual(get(self.t.source()), original)
                if state != "installed":
                    self.assertEqual(os.listdir(self.tmp), ["data.bundle"])
                    put(self.path, b"next update")            # наступнае абнаўленне не адкочваецца
                    self.t.restore()
                    self.assertEqual(get(self.path), b"next update")

    def test_locked_backup_does_not_roll_back_later_update(self):
        """Няўдалая зборка трымае .orig адкрытым: ён застаўся, але арыгіналам не лічыцца."""
        self.fresh("clean")
        real = os.remove

        def locked(path):
            if path == self.t.orig:
                raise PermissionError("заняты")
            real(path)

        def broken(base, dst):
            raise SystemExit("новы фармат")

        with mock.patch.object(target_mod.os, "remove", locked), mock.patch.object(target_mod.time, "sleep"):
            with self.assertRaises(SystemExit):
                write_to(self.t, None, broken)
        self.assertTrue(os.path.exists(self.t.orig))
        put(self.path, b"next update")
        self.assertFalse(self.t.installed())
        self.t.restore()
        self.assertEqual(get(self.path), b"next update")
        self.assertEqual(os.listdir(self.tmp), ["data.bundle"])

    def test_damaged_file(self):
        for name, damage in (("няма", os.remove), ("пусты", lambda p: put(p, b"")),
                             ("нулі", lambda p: put(p, bytes(3 << 20)))):
            for reinstall in (False, True):
                with self.subTest(name, reinstall=reinstall):
                    self.fresh("installed")
                    damage(self.path)
                    if reinstall:
                        write_to(self.t, None, upper)
                        self.assertEqual(get(self.path), b"ORIGINAL")
                    else:
                        self.assertIn("вернуты арыгінал", self.t.restore())
                        self.assertEqual(get(self.path), b"original")
                        self.assertEqual(os.listdir(self.tmp), ["data.bundle"])

    def test_changed_file_is_kept_with_advice(self):
        self.fresh("updated")
        message = self.t.restore()
        self.assertIn("праверце", message)
        self.assertNotIn("ўжо арыгінал", message)
        self.assertEqual(get(self.path), b"updated")

    def test_waits_for_locked_file(self):
        self.fresh("installed")
        real, calls = os.replace, []

        def busy(src, dst):
            calls.append(dst)
            if len(calls) < 3:
                raise PermissionError("заняты")
            real(src, dst)

        with mock.patch.object(target_mod.os, "replace", busy), mock.patch.object(target_mod.time, "sleep"):
            self.t.restore()
        self.assertEqual(get(self.path), b"original")


if __name__ == "__main__":
    unittest.main()
