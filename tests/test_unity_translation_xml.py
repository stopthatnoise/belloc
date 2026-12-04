"""unity-translation-xml: табліца перакладу Mobius (Outer Wilds) на сінтэтычных даных."""
import os
import struct
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))

from belloc.engines.unity_translation_xml import common, sources, table  # noqa: E402

XML = """<?xml version="1.0" encoding="utf-8"?>
<TranslationTable_XML xmlns:xsd="http://www.w3.org/2001/XMLSchema">
  <entry>
    <key>
\t\t\tNode1Alpha &lt;i&gt;beta&lt;/i&gt;</key>
    <value>
\t\t\tAlpha &lt;i&gt;beta&lt;/i&gt;</value>
  </entry>
  <entry>
    <key>Gamma</key>
    <value />
  </entry>
  <entry>
    <key>Dup</key>
    <value>first</value>
  </entry>
  <entry>
    <key>Dup</key>
    <value>second</value>
  </entry>
  <table_shipLog>
    <TranslationTableEntry>
      <key>Place</key>
      <value>Place</value>
    </TranslationTableEntry>
  </table_shipLog>
  <table_ui>
    <TranslationTableEntryUI>
      <key>100</key>
      <value>Menu\\\\nItem</value>
    </TranslationTableEntryUI>
  </table_ui>
</TranslationTable_XML>
"""


class TableTest(unittest.TestCase):
    def test_read(self):
        t = table.read(XML)
        h = table.key_hash("\n\t\t\tNode1Alpha <i>beta</i>")
        self.assertEqual(t["entry"][h][1], "\n\t\t\tAlpha <i>beta</i>")
        self.assertEqual(t["entry"][table.key_hash("Gamma")][1], "")
        self.assertEqual(t["entry"][table.key_hash("Dup")][1], "second")     # апошні, як у гульні
        self.assertIn(table.key_hash("Place"), t["shipLog"])
        self.assertEqual(t["ui"]["100"][1], "Menu\\\\nItem")

    def test_matches_xml_parser(self):
        root = ET.fromstring(XML.split("?>", 1)[1])
        want = [(e.findtext("key"), e.findtext("value") or "") for e in root.iter()
                if e.tag in ("entry", "TranslationTableEntry", "TranslationTableEntryUI")]
        got = [(k, v) for _, k, v, _, _ in table.entries(XML)]
        self.assertEqual(got, want)

    def test_patch(self):
        h = table.key_hash("\n\t\t\tNode1Alpha <i>beta</i>")
        tr = {"entry": {h: "Альфа <i>бэта</i> & І Ў", table.key_hash("Gamma"): "Гама",
                        table.key_hash("Dup"): "Дубль"},
              "shipLog": {table.key_hash("Place"): "Месца"},
              "ui": {"100": "Пункт\\\\nменю"}}
        new, n, seen = table.patch(XML, tr)
        self.assertEqual(n, 6)
        self.assertEqual(len(seen), 5)
        t = table.read(new)
        self.assertEqual(t["entry"][h], ("\n\t\t\tNode1Alpha <i>beta</i>", "\n\t\t\tАльфа <i>бэта</i> & І Ў"))
        self.assertEqual(t["entry"][table.key_hash("Gamma")][1], "Гама")
        self.assertEqual([v for _, k, v, _, _ in table.entries(new) if k == "Dup"], ["Дубль", "Дубль"])
        self.assertEqual(t["ui"]["100"][1], "Пункт\\\\nменю")
        ET.fromstring(new.split("?>", 1)[1])                    # XML застаўся валідным
        # ключы — байт у байт
        self.assertEqual(XML.count("<key>"), new.count("<key>"))
        self.assertIn("<key>\n\t\t\tNode1Alpha &lt;i&gt;beta&lt;/i&gt;</key>", new)

    def test_untranslated_untouched(self):
        new, n, _ = table.patch(XML, {"entry": {}})
        self.assertEqual((new, n), (XML, 0))


DIALOGUE = """<DialogueTree><NameField>Pat</NameField>
<DialogueNode><Name>Hello</Name><Dialogue><Page>Hi there.</Page><Page>Bye.</Page></Dialogue>
<DialogueOptionsList><DialogueOption><Text>Ask</Text><DialogueTarget>More</DialogueTarget></DialogueOption>
</DialogueOptionsList></DialogueNode></DialogueTree>"""
NOMAI = """<NomaiObject><TextBlock><ID>1</ID><Text>Wall one.</Text></TextBlock>
<TextBlock><ID>2</ID><ParentID>1</ParentID><Text>Wall two.</Text></TextBlock></NomaiObject>"""
ASTRO = """<AstroObjectEntry><ID>X</ID><Entry><ID>E1</ID><Name>Crater</Name>
<RumorFact><ID>R1</ID><SourceID>S</SourceID><RumorName>Rumor</RumorName><Text>A rumor.</Text></RumorFact>
<ExploreFact><ID>F1</ID><Text>A fact.</Text></ExploreFact></Entry></AstroObjectEntry>"""


class SourcesTest(unittest.TestCase):
    def test_classify(self):
        srcs = [("Pat_Talk", ET.fromstring(DIALOGUE)), ("BH_Wall", ET.fromstring(NOMAI)),
                ("Moon", ET.fromstring(ASTRO))]
        keys = {"entry": ["Pat", "\n\t\tHelloHi there.", "HelloBye.", "PatHelloAsk", "Wall two.", "Lost"],
                "shipLog": ["Crater", "CraterA rumor.", "Rumor", "CraterA fact."],
                "ui": ["100"]}
        w = sources.classify(keys, srcs)
        self.assertEqual(w["entry"]["Pat"][0], "dialogue/Pat_Talk")
        self.assertIn("вузел Hello · старонка 1", w["entry"]["\n\t\tHelloHi there."][1])
        self.assertIn("→ More", w["entry"]["PatHelloAsk"][1])
        self.assertEqual(w["entry"]["Wall two."], ("nomai/BH", "BH_Wall · блок 2, адказ на 1"))
        self.assertEqual(w["entry"]["Lost"], ("misc", ""))
        self.assertEqual(w["shipLog"]["CraterA rumor."], ("shiplog/Moon", "запіс E1: чутка R1 (крыніца S)"))
        self.assertEqual(w["shipLog"]["Rumor"][0], "shiplog/Moon")
        self.assertEqual(w["ui"]["100"], ("ui", ""))


class FontArraysTest(unittest.TestCase):
    def test_parse(self):
        name = b"Tt"
        raw = struct.pack("<iq", 0, 5) + struct.pack("<i", 1) + struct.pack("<iq", 1, 7)
        raw += struct.pack("<i", len(name)) + name + b"\0\0"
        offs = {}
        for j, field in enumerate(common.FONT_ARRAYS):
            raw += struct.pack("<i", 3)
            offs[field] = len(raw)
            for i in range(3):
                raw += struct.pack("<iq", 2, 100 * j + i)
        raw += struct.pack("<i", 0)
        a = common.font_arrays(raw)
        self.assertEqual(a["m_gameOverFonts"][2], (offs["m_gameOverFonts"] + 24, 2, 302))
        self.assertEqual(a["m_fonts"][0][1:], (2, 0))


if __name__ == "__main__":
    unittest.main()
