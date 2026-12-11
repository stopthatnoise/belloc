"""Праверка пачкі перакладу Моталя: python -X utf8 -I books/tshemerinsky-motele/research/check_batch.py <пачка>

Запускаць з кораня belloc з актываваным .venv (бярэ belloc.documents і belloc.ortho).
"""
import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "core"))
from belloc import ortho  # noqa: E402
from belloc.documents import load  # noqa: E402
from belloc.documents.translation import check  # noqa: E402

L = os.path.join(ROOT, "local", "books", "tshemerinsky-motele", "work")
name = sys.argv[1]
src = load(os.path.join(L, name + ".src.md"))
dst = load(os.path.join(L, name + ".md"))
problems = 0
for f in check(src, dst, book_kinds={"author", "translator"}):
    print(f"{f.block}: {f.message} [{f.level}]" if hasattr(f, "block") else f)
    problems += 1
HEB = re.compile(r"[֐-׿]")
LAT = re.compile(r"[A-Za-z]{3,}")
for b in dst:
    text = b.body + " " + " ".join(n.text for n in b.notes)
    if HEB.search(text):
        print(f"{b.id}: літары іўрыту ў перакладзе")
        problems += 1
    if " - " in text or "--" in text:
        print(f"{b.id}: злучок замест працяжніка «—»")
        problems += 1
    if '"' in text:
        print(f"{b.id}: прамыя двукоссі — трэба «» / „“")
        problems += 1
    if "..." in text:
        print(f"{b.id}: «...» — трэба «…»")
        problems += 1
    for p in ortho.text_problems(text):
        print(f"{b.id}: ortho: {p}")
ratio = sum(len(b.body.split()) for b in dst) / max(1, sum(len(b.body.split()) for b in src))
print(f"блокаў: {len(dst)}; праблем: {problems}; суадносіны слоў пераклад/арыгінал: {ratio:.2f} (звычайна 1,2–1,6)")
for s, t in zip(src, dst):
    sw, tw = len(s.body.split()), len(t.body.split())
    if sw >= 15 and tw < sw * 0.9:
        print(f"{s.id}: пераклад падазрона кароткі ({tw} сл. супраць {sw}) — праверце, ці нічога не прапушчана")
