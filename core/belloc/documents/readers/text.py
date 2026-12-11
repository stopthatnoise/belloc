"""Markdown і звычайны тэкст → блокі.

Блок — кавалак паміж пустымі радкамі. TXT: радкі абзаца злучаюцца ў адзін.
Markdown: блок застаецца як ёсць (спісы, табліцы, код у ``` — цэлым блокам),
азначэнні зносак `[^x]: …` пераносяцца ў блок, дзе на іх спасылаюцца,
YAML-шапка (`---`) дае метаданыя title, author, lang.
"""
from __future__ import annotations

import os
import re

from belloc.documents import NOTE_REF_RE, Block, Note
from belloc.documents.readers import Source, join_lines

NOTE_DEF = re.compile(r"^\[\^([^\]\s]+)\]:[ \t]?(.*)$")


def _chunks(text: str) -> list[tuple[int, str]]:
    """(нумар радка, кавалак); блок кода не рэжацца пустымі радкамі."""
    out, cur, start, fence = [], [], 1, False
    for i, line in enumerate(text.split("\n"), 1):
        if line.startswith(("```", "~~~")):
            fence = not fence
        if not line.strip() and not fence:
            if cur:
                out.append((start, "\n".join(cur)))
            cur = []
            continue
        if not cur:
            start = i
        cur.append(line)
    if cur:
        out.append((start, "\n".join(cur)))
    return out


def front_matter(text: str) -> tuple[dict[str, str], str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        key = {"lang": "language"}.get(k.strip(), k.strip())
        if key in ("title", "author", "language") and v.strip():
            meta[key] = v.strip().strip("\"'")
    return meta, text[m.end():]


def read(path: str, **_) -> Source:
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read().replace("\r\n", "\n").lstrip("﻿")
    name = os.path.basename(path)
    if not path.lower().endswith((".md", ".markdown")):
        return Source([Block("", join_lines(chunk.split("\n")), f"{name}:{line}")
                       for line, chunk in _chunks(text)])
    meta, text = front_matter(text)
    blocks, defs, last = [], {}, None

    def unindent(lines):
        return [r[4:] if r.startswith("    ") else r.lstrip("\t") for r in lines]

    for line, chunk in _chunks(text):
        rows = chunk.split("\n")
        if NOTE_DEF.match(rows[0]):
            # некалькі азначэнняў запар і перанесеныя радкі — у адным кавалку
            for row in rows:
                m = NOTE_DEF.match(row)
                if m:
                    last = m.group(1)
                    defs[last] = m.group(2)
                else:
                    defs[last] += "\n" + unindent([row])[0]
            for label in defs:
                defs[label] = defs[label].strip()
            continue
        if last and chunk.startswith(("    ", "\t")):
            # працяг зноскі пасля пустога радка
            defs[last] += "\n\n" + "\n".join(unindent(chunk.split("\n"))).strip()
            continue
        last = None
        blocks.append(Block("", chunk.strip(), f"{name}:{line}"))
    placed = set()
    for b in blocks:
        for label in NOTE_REF_RE.findall(b.body):
            if label in defs and label not in placed:
                b.notes.append(Note(label, defs[label]))
                placed.add(label)
    for label, note in defs.items():
        if label not in placed:
            blocks.append(Block("", "", name, [Note(label, note)]))
    return Source(blocks, {}, meta)
