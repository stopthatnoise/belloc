"""game_running на Linux: гульню Steam пазнаём па reaper SteamLaunch AppId=<appid> у /proc."""
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "core"))

from belloc.install.process import game_running  # noqa: E402


@unittest.skipUnless(sys.platform == "linux", "/proc — толькі Linux")
class SteamLaunchTest(unittest.TestCase):
    def test_appid(self):
        # як reaper: ... SteamLaunch AppId=<appid> -- <гульня>
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)",
                              "SteamLaunch", "AppId=424242", "--", "Game.exe"])
        self.addCleanup(p.wait)
        self.addCleanup(p.kill)
        self.assertTrue(game_running("Game.exe", "/games/x", 424242))
        self.assertFalse(game_running("Game.exe", "/games/x", 4242420))   # не прэфікс
        self.assertFalse(game_running("Game.exe", "/games/x", None))       # без appid не ведаем
        p.kill()
        p.wait()
        self.assertFalse(game_running("Game.exe", "/games/x", 424242))


if __name__ == "__main__":
    unittest.main()
