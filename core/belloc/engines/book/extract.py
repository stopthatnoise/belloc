"""extract: кніга → local/<кніга>/source/."""
from __future__ import annotations

import json
import os

from ...config import Loc
from . import xhtml
from .common import SECTION, known, read


def _write_json(path: str, data):
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)


def extract(loc: Loc, out: str | None = None):
    out = out or loc.source
    os.makedirs(out, exist_ok=True)
    book = read(loc.game_dir, loc.section(SECTION), known(loc), fresh=True)
    src: dict[str, dict] = {}
    ctx: dict[str, dict] = {}
    for r in book.rows:
        src.setdefault(r.table, {})[r.key] = r.text
        kind = "alt" if r.alt else r.segment.tag if r.segment else "nav"
        if kind != "p":
            ctx.setdefault(r.table, {})[r.key] = kind
    words = sum(len(xhtml.plain(r.text).split()) for r in book.rows)
    _write_json(os.path.join(out, f"{loc.source_lang}.json"), src)
    _write_json(os.path.join(out, "context.json"), ctx)
    _write_json(os.path.join(out, "meta.json"), {"rows": len(book.rows), "words": words,
                                                 "tables": {t: len(v) for t, v in src.items()}})
    print(f"радкоў {len(book.rows)} у {len(src)} табліцах, слоў {words}")
    left = {f: p.left for f, p in book.pages.items() if p.left}
    if left:
        print("застаецца як у арыгінале (малюнкі-надпісы, знакі без літар):")
        for f, parts in left.items():
            print(f"  {f}: {len(parts)} — {' | '.join(dict.fromkeys(parts))[:200]}")
