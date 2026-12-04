"""Адкуль радок табліцы: сыходныя XML гульні → табліца CSV і кантэкст для перакладчыка.

Гульня перакладае дыялогі, тэксты наміі і бартавы журнал па табліцы (ключ —
англійскі тэкст), а самі тэксты ляжаць асобнымі XML-TextAsset у `sharedassets*.assets`:

  DialogueTree      ключы: NameField; Name вузла + Page; NameField + Name + DialogueOption/Text
  NomaiObject       ключ: TextBlock/Text (кантэкст — ID, ParentID)
  AstroObjectEntry  ключы: Entry/Name; Name + ExploreFact|RumorFact/Text (і AltText/Text);
                    RumorName

Па іх радок трапляе ў сваю табліцу (`dialogue/<размова>`, `nomai/<месца>`,
`shiplog/<планета>`), а ў кантэкст — хто гаворыць, вузел, на што адказ. Тое, чаго ў
сыходных XML няма (імёны, надпісы, рэдкія рэплікі), — у `misc`; інтэрфейс — `ui`.
Кантэкст — толькі лакальна (context.json), ён змяшчае тэкст гульні.
"""
from __future__ import annotations

import glob
import os
import re
import xml.etree.ElementTree as ET

import UnityPy

ROOTS = ("DialogueTree", "NomaiObject", "AstroObjectEntry")


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _text(e) -> str:
    """InnerText элемента (з тэкстам дзяцей, як XmlNode.InnerText)."""
    return "".join(e.itertext()) if e is not None else ""


def scan(data_dir: str) -> list[tuple[str, ET.Element]]:
    """[(імя TextAsset, корань XML)] з .assets гульні; паўтор імя — першы."""
    files = [os.path.join(data_dir, "resources.assets"),
             *sorted(glob.glob(os.path.join(data_dir, "sharedassets*.assets")),
                     key=lambda p: int(re.search(r"(\d+)\.assets$", p).group(1)))]
    out, names = [], set()
    for path in files:
        if not os.path.exists(path):
            continue
        for o in UnityPy.load(path).objects:
            if o.type.name != "TextAsset":
                continue
            d = o.read()
            s = d.m_Script
            if not isinstance(s, str) or d.m_Name in names:
                continue
            s = s.lstrip("﻿").strip()
            if not s.startswith("<"):
                continue
            try:
                root = ET.fromstring(s)
            except ET.ParseError:
                continue
            if root.tag in ROOTS:
                names.add(d.m_Name)
                out.append((d.m_Name, root))
    return out


def _nomai_place(name: str) -> str:
    head = name.split("_")[0]
    return head if head.isupper() else "other"


def origins(sources) -> dict[str, list[tuple[str, str, str]]]:
    """{секцыя: [(тэкст, табліца, кантэкст)]} у парадку сыходных файлаў."""
    res: dict[str, list] = {"entry": [], "shipLog": []}
    for name, root in sources:
        if root.tag == "DialogueTree":
            t = f"dialogue/{name}"
            who_raw = _text(root.find("NameField"))
            who = norm(who_raw)
            res["entry"].append((who_raw, t, "імя таго, хто гаворыць (або назва прадмета)"))
            for node in root.iter("DialogueNode"):
                nn_raw = _text(node.find("Name"))
                nn = norm(nn_raw)
                # ключы гульні: DialogueNode — Name + Page, DialogueOption — NameField + Name + Text
                for i, page in enumerate(node.iter("Page"), 1):
                    res["entry"].append((nn_raw + _text(page), t, f"{who} · вузел {nn} · старонка {i}"))
                for opt in node.iter("DialogueOption"):
                    to = norm(_text(opt.find("DialogueTarget")))
                    res["entry"].append((who_raw + nn_raw + _text(opt.find("Text")), t,
                                         f"варыянт адказу гульца ў вузле {nn}" + (f" → {to}" if to else "")))
        elif root.tag == "NomaiObject":
            t = f"nomai/{_nomai_place(name)}"
            for b in root.iter("TextBlock"):
                bid, par = norm(_text(b.find("ID"))), norm(_text(b.find("ParentID")))
                res["entry"].append((_text(b.find("Text")), t,
                                     f"{name} · блок {bid}" + (f", адказ на {par}" if par else "")))
        else:
            t = f"shiplog/{name}"

            def entry(e, path):
                eid = norm(_text(e.find("ID")))
                path = f"{path}/{eid}" if path else eid
                name_raw = _text(e.find("Name"))
                res["shipLog"].append((name_raw, t, f"запіс {path}: назва"))
                # ключ факта — Name запісу + Text (ShipLogFact), назва чуткі — як ёсць
                for kind, label in (("RumorFact", "чутка"), ("ExploreFact", "факт")):
                    for f in e.findall(kind):
                        fid = norm(_text(f.find("ID")))
                        src = norm(_text(f.find("SourceID")))
                        note = f"запіс {path}: {label} {fid}" + (f" (крыніца {src})" if src else "")
                        res["shipLog"].append((name_raw + _text(f.find("Text")), t, note))
                        if f.find("RumorName") is not None:
                            res["shipLog"].append((_text(f.find("RumorName")), t,
                                                   f"запіс {path}: назва чуткі {fid}"))
                        for alt in f.findall("AltText"):
                            res["shipLog"].append((name_raw + _text(alt.find("Text")), t,
                                                   note + ", іншы варыянт"))
                for child in e.findall("Entry"):
                    entry(child, path)
            for e in root.findall("Entry"):
                entry(e, "")
    return res


def classify(table_keys: dict[str, list[str]], sources) -> dict[str, dict[str, tuple[str, str]]]:
    """{секцыя: {ключ гульні: (табліца, кантэкст)}}: першая крыніца, дзе тэкст ёсць;
    паўторы ў іншых крыніцах — у кантэкст. table_keys — {секцыя: [ключы гульні]}."""
    found = origins(sources)
    res: dict[str, dict] = {}
    for section, keys in table_keys.items():
        if section == "ui":
            res[section] = {k: ("ui", "") for k in keys}
            continue
        by_text: dict[str, list[tuple[str, str]]] = {}
        for text, table, ctx in found.get(section, []):
            n = norm(text)
            if n:
                by_text.setdefault(n, []).append((table, ctx))
        rest = "misc" if section == "entry" else "shiplog/other"
        out = {}
        for k in keys:
            hits = by_text.get(norm(k), [])
            if not hits:
                out[k] = (rest, "")
                continue
            table, ctx = hits[0]
            more = sorted({t for t, _ in hits[1:] if t != table})
            if more:
                ctx += "; таксама: " + ", ".join(more)
            out[k] = (table, ctx)
        res[section] = out
    return res
