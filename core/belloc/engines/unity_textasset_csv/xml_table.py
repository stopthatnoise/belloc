"""Лакалізацыя INSIDE у TextAsset: XML з асобным элементам на кожную мову."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET


def _parse(s: dict, src: str, text: str):
    langs = s["langs"]
    if any(not re.fullmatch(r"[a-z]{2}_[a-z]{2}", tag) for tag in langs.values()):
        raise SystemExit("XML: недапушчальная назва мовы")
    if langs[src] == langs[s["target"]]:
        raise SystemExit("XML: нельга замяніць мову арыгінала")
    if "<!DOCTYPE" in text:
        raise SystemExit("XML: DTD не падтрымліваецца")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise SystemExit(f"Памылка XML: {exc}") from exc
    if root.tag != "Root" or not len(root):
        raise SystemExit("XML: чакалася табліца Root/string")
    seen = set()
    for i, row in enumerate(root, 1):
        key = row.get("value")
        if row.tag != "string" or not key or key in seen:
            raise SystemExit(f"XML: няма ўнікальнага ключа ў запісе {i}")
        seen.add(key)
        if len({x.tag for x in row}) != len(row) or any(len(x) for x in row):
            raise SystemExit(f"XML: паўторная мова або ўкладзеныя тэгі ў запісе {i}")
        if not row.findtext(langs[src]):
            raise SystemExit(f"XML: няма арыгінала ў запісе {i}")
    return root


def layout(s: dict, src: str, text: str):
    root = _parse(s, src, text)
    return [(i, "strings", row.attrib["value"],
             {lang: row.findtext(tag, "") for lang, tag in s["langs"].items()}, "")
            for i, row in enumerate(root, 1)]


def patched_text(s: dict, src: str, text: str, tr: dict, keyf) -> tuple[str, int]:
    root = _parse(s, src, text)
    target = s["langs"][s["target"]]
    translations = tr.get("strings", {})
    count = 0
    for row in root:
        bel = translations.get(keyf(row.attrib["value"]))
        if not bel:
            continue
        node = row.find(target)
        if node is None:
            # У некаторых пунктах меню ёсць толькі арыгінал.
            last = row[-1]
            node = ET.SubElement(row, target)
            node.tail, last.tail = last.tail, row.text
        node.text = bel
        count += 1
    if not count:
        return text, 0
    header = text[:text.index("<Root")]
    body = ET.tostring(root, encoding="unicode")
    if "\r\n" in text:
        body = body.replace("\n", "\r\n")
    return header + body, count
