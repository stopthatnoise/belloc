"""XML у Unity TextAsset. Усе прыклады сінтэтычныя."""
import unittest
import xml.etree.ElementTree as ET

from belloc.engines.unity_textasset_csv.textasset_csv import key_hash, layout, patched_text


CONF = {"format": "xml", "langs": {"en": "en_us", "ru": "ru_ru"}, "target": "ru"}
XML = ('<?xml version="1.0" encoding="utf-8"?>\r\n<Root>\r\n'
       '<string value="A"><en_us>one</en_us><ru_ru>alpha</ru_ru><it_it>uno</it_it></string>\r\n'
       '<string value="a"><en_us>two</en_us></string>\r\n</Root>')


class XmlTableTest(unittest.TestCase):
    def test_exact_key_separate_from_source(self):
        self.assertEqual(layout(CONF, "en", XML), [
            (1, "strings", "A", {"en": "one", "ru": "alpha"}, ""),
            (2, "strings", "a", {"en": "two", "ru": ""}, ""),
        ])

    def test_roundtrip(self):
        tr = {"strings": {key_hash("A"): "І & Ў", key_hash("a"): "<два>"}}
        out, count = patched_text(CONF, "en", XML, tr, key_hash)
        self.assertEqual(count, 2)
        self.assertEqual(out.count("\r\n"), XML.count("\r\n"))
        self.assertEqual(ET.fromstring(out)[0].findtext("it_it"), "uno")
        rows = layout(CONF, "en", out)
        self.assertEqual([r[3]["en"] for r in rows], ["one", "two"])
        self.assertEqual([r[3]["ru"] for r in rows], ["І & Ў", "<два>"])
        self.assertEqual(patched_text(CONF, "en", out, tr, key_hash), (out, 2))

    def test_partial(self):
        self.assertEqual(patched_text(CONF, "en", XML, {}), (XML, 0))
        out, count = patched_text(CONF, "en", XML, {"strings": {"A": "адзін"}})
        self.assertEqual(count, 1)
        self.assertEqual(out, XML.replace("alpha", "адзін"))

    def test_invalid_input(self):
        for bad in (XML.replace('value="a"', 'value="A"'), XML.replace("en_us", "fr_fr"),
                    XML.replace("it_it", "ru_ru"), XML.replace("one", "<tag/>"),
                    XML.replace("<Root>", "<!DOCTYPE Root><Root>"), XML[:-1]):
            with self.subTest(bad=bad), self.assertRaises(SystemExit):
                layout(CONF, "en", bad)
        with self.assertRaises(SystemExit):
            layout(dict(CONF, target="en"), "en", XML)
