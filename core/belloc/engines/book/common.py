"""Агульнае для extract і apply: дзе арыгінал, з якіх радкоў складаецца кніга, якія ў іх ключы."""
from __future__ import annotations

import difflib
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from ... import tables
from ...config import Loc
from ...install.paths import inside
from . import convert, xhtml
from .container import Container, Gone

NAME = "book"
SECTION = "book"

TOC = "toc"                        # табліца подпісаў зместу, якіх няма сярод загалоўкаў
HEADINGS = ("h1", "h2")            # з іх пачынаецца раздзел


@dataclass
class Row:
    """Радок табліцы: тэкст кавалка, апісанне малюнка (alt) або подпіс зместу (без segment)."""
    text: str
    table: str = ""
    key: str = ""
    segment: xhtml.Segment | None = None
    alt: xhtml.Alt | None = None


@dataclass
class Book:
    box: Container
    pages: dict[str, xhtml.Page]
    labels: dict[str, list[xhtml.Label]]
    rows: list[Row]
    gone: Gone


def original(game_dir: str, s: dict) -> str:
    return inside(game_dir, s["file"], strict=True)


def output(folder: str, s: dict) -> str:
    return os.path.join(folder, os.path.splitext(os.path.basename(s["file"]))[0] + ".be.epub")


def known(loc: Loc) -> list[list[str]]:
    """[табліца, ключ, src_hash] усіх радкоў, калі нешта ўжо перакладзена (гл. assign)."""
    repo = tables.load_repo(loc)
    if not any(r["bel"].strip() for rows in repo.values() for r in rows):
        return []
    order = sorted(repo, key=lambda t: [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t)])
    return [[t, r["key"], r["src_hash"]] for t in order for r in repo[t]]


def assign(rows: list[Row], old: list[list[str]]):
    """Ключы — нумары абзацаў. Калі файл кнігі перазбіраўся і нумары ссунуліся, знаёмы
    абзац (па src_hash) захоўвае свой ключ, а новы атрымлівае `p012+1`: інакш адзін
    устаўлены абзац зрабіў бы састарэлым увесь раздзел."""
    if not old:
        return
    new = [tables.src_hash(r.text) for r in rows]
    used, kept = {(t, k) for t, k, _ in old}, {}
    match = difflib.SequenceMatcher(None, [h for *_, h in old], new, autojunk=False)
    for op, a, a2, b, b2 in match.get_opcodes():
        if op in ("equal", "replace"):         # выпраўлены абзац — той жа ключ: sync захавае стары пераклад у note
            kept.update({b + i: old[a + i][:2] for i in range(min(a2 - a, b2 - b))})
    table, key = old[0][0], "p000"
    for i, r in enumerate(rows):
        if i in kept:
            table, key = kept[i]
            r.table, r.key = table, key
            continue
        n = 1
        while (table, f"{key}+{n}") in used:
            n += 1
        r.table, r.key = table, f"{key}+{n}"
        used.add((r.table, r.key))


def read(game_dir: str, s: dict, old: list[list[str]], *, fresh: bool = False) -> Book:
    """Кніга з радкамі і ключамі. fresh — ператварыць арыгінал у EPUB, калі трэба (extract)."""
    path = convert.epub(original(game_dir, s), fresh)
    box = Container(path)
    drop = frozenset(s.get("drop", []))
    if path != original(game_dir, s):
        drop |= {convert.TITLE_PAGE}
    pages, rows, chapter, number, heading = {}, [], 0, 0, False
    texts: dict[tuple, list[Row]] = defaultdict(list)              # (файл або "", тэкст) → радкі
    for f in box.texts:
        if os.path.basename(f) in drop:
            pages[f] = xhtml.Page(removed=[(0, 0, b"")])
            continue
        page = pages[f] = box.parse(f, lambda raw: xhtml.read(raw, drop, nav=f == box.nav))
        first = True
        for seg in page.segments:
            opens = seg.tag in s.get("split", HEADINGS)
            if first or opens and not (heading and number <= 2):       # «Раздзел I» і назва пад ім
                chapter, number, first = chapter + 1, 0, False
            heading, number = opens, number + 1
            table, key = f"ch{chapter:02}", f"p{number:03}"
            if seg.text:
                rows.append(Row(seg.text, table, key, seg))
                for where in (f, ""):
                    texts[where, xhtml.plain(seg.text)].append(rows[-1])
            rows += [Row(a.text, table, f"{key}.alt{i}", seg, a) for i, a in enumerate(seg.alts, 1)]
    gone = Gone({f for f, p in pages.items() if p.removed and f != box.nav
                 and not (p.segments or p.left or p.has_media)},
                {(f, i) for f, p in pages.items() for i in p.dead})
    labels, toc = {}, {}
    for f in filter(None, (box.nav, box.ncx)):
        dead = box.dead_entries(f, gone)
        labels[f] = [x for x in box.parse(f, xhtml.labels) if not any(a <= x.start < b for a, b, _ in dead)]
        seen: Counter = Counter()
        for x in labels[f]:                                # спачатку загаловак той старонкі, куды вядзе подпіс
            target = box.join(f, x.href)
            same = texts.get((target, x.text)) or texts.get(("", x.text))
            same = same and ([r for r in same if re.fullmatch("h[1-6]", r.segment.tag)] or same)
            if same:
                n = seen[target, x.text]
                x.row = same[min(n, len(same) - 1)] if (target, x.text) in texts else same[0]
                seen[target, x.text] += 1
            elif x.text != box.meta("title"):
                x.row = toc.setdefault(x.text, Row(x.text, TOC, f"t{len(toc) + 1:03}"))
    rows += toc.values()
    assign(rows, old)
    return Book(box, pages, labels, rows, gone)
