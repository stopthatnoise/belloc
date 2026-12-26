"""Сутачны збор статыстыкі рэлізаў без запытаў да GitHub."""
import json
import unittest

from belloc import downloads


def release(tag, files, **values):
    return {"tag_name": tag, "draft": False, "prerelease": False,
            "assets": [{"name": name, "download_count": count, "state": "uploaded"}
                       for name, count in files.items()], **values}


class StatsTest(unittest.TestCase):
    def test_pagination_and_versions(self):
        games = {"demo": {"version": "1.1"}, "demo-2": {"version": "1.0"}}
        installers = {"demo": "Demo_BE", "demo-2": "Demo2-bel"}
        current = release("demo-v1.1", {"demo-1.1.zip": 4, "Demo_BE_1.1.zip": 7, "extra.zip": 15})
        first = release("demo-v1.0", {"demo-1.0.zip": 1, "Demo_BE_1.0.zip": 0})
        second = release("demo-2-v1.0", {"demo-2-1.0.zip": 0, "Demo2-bel_1.0.zip": 0})
        pages = [[current, release("launcher-v1.0", {}), release("demo-v2.0", {}, draft=True)],
                 [current, first, second, release("demo-v1.2", {}, prerelease=True)]]
        stats = downloads.collect(pages, {}, games, installers)
        self.assertEqual(stats["games"], {"demo": {"1.0": 1, "1.1": 11}, "demo-2": {"1.0": 0}})
        self.assertEqual(downloads.parse(json.dumps(stats).encode()), stats)

    def test_legacy_and_incomplete_release(self):
        games = {"silver-pines": {"version": "1.1"}}
        installers = {"silver-pines": "SilverPines_BE"}
        legacy = release("v1.0", {"SilverPines_BE_1.0.zip": 8, "SilverPines_BE_1.0_files.zip": 3})
        new = release("silver-pines-v1.1", {"silver-pines-1.1.zip": 3, "SilverPines_BE_1.1.zip": 1})
        stats = downloads.collect([[new]], legacy, games, installers)
        self.assertEqual(stats["games"]["silver-pines"], {"1.0": 11, "1.1": 4})
        with self.assertRaises(ValueError):
            downloads.collect([[]], legacy, games, installers)
        new["assets"].pop()
        with self.assertRaises(ValueError):
            downloads.collect([[new]], legacy, games, installers)

    def test_untrusted_data(self):
        for counts in ({"1.0": True}, {"1.0": -1}, {"1.0": 2**64}, {"1.0": 3.5}, {"path": 4}, {}, []):
            data = {"schema": 1, "date": downloads.today(), "games": {"demo": counts}}
            with self.subTest(counts=counts), self.assertRaises(ValueError):
                downloads.parse(json.dumps(data).encode())
        for data in (b"[]", b"broken", b'{"schema":1,"date":"9999-12-31","games":{"x":{"1":0}}}'):
            with self.assertRaises(ValueError):
                downloads.parse(data)
